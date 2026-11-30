# Thermal fans + RGB: findings so far

Machine: MSI B650 GAMING PLUS WIFI (MS-7E26), Ryzen 5 7600X, Sapphire RX 7800 XT Nitro+.

## Fans (working)
- Driver: `nct6687d-dkms-git` (AUR); `nct6683` blacklisted in `/etc/modprobe.d/nct6683_blacklist.conf`,
  loaded via `/etc/modules-load.d/nct6687.conf`. Old `/etc/modules-load.d/nct6683.conf.disabled`.
- Headers: fan1 CPU, fan2 Pump (both = air-cooler fans), fan3 System #1 (6 intake on splitter),
  fan4-6 System #2-4 (exhaust).
- CoolerControl 5.1.1 (`coolercontrold`, API 127.0.0.1:11987, login CCAdmin / default password, change it).
  - Function `fn_smooth`: up immediately (2-25 %/step), down after 3 s (1-4 %/step), 2 °C deviance.
  - `p_cpu_cooler` (Tctl): 30% up to 55, 40@65, 55@75, 80@85, 100@90 -> fan1, fan2.
  - `p_case_cpu` (Tctl): 30% up to 60, 40@70, 55@80, 75@88, 100@93.
  - `p_case_gpu` (GPU junction): 30% up to 60, 40@75, 55@85, 80@95, 100@100.
  - `p_intake` = Mix Max(p_case_cpu, p_case_gpu) -> fan3-6.
- Stress test (all-core): Tctl levels off at 87-88 °C, cooler 90 %, case 72 %; back to 30 % ~20 s after.

## RGB hardware
- GPU: OpenRGB "Sapphire Nitro Glow V3" over i2c (`i2c-dev` loaded at boot). Static colour works.
- Board: Mystic Light USB 0db0:0076, 185-byte protocol, `/dev/hidraw*` (user-writable via OpenRGB udev rule).
- The 6 intake fans are **addressable (ARGB) fans on a splitter**: every fan gets the same LED stream.
  The first 3 have more LEDs than the last 3 (bisection: the first 3 showed colours from slots >8, the last 3 didn't).
  They're two LED types, so the same colour looks slightly different (the "purple-ish blue").
  On a splitter you can't correct one model separately. User says JRGB2 is broken.
- Exhaust fans and the cooler have no lighting.

## Working method: per-LED "sync" Direct mode (smooth, no flicker, verified by eye at 30 fps)
1. Enable: send report 0x52 built from scratch the way OpenRGB's `enable_per_led_msg` is
   (MSIMotherboard185Controller.cpp ~L505-561): every zone effect 0x01, j_rgb_1 sb 0x08/cf 0x80, pipes 0x2A/0x80,
   j_rainbow_1/2 sb 0x29 cf 0x80 count 0x28 (40), j_corsair fan_flags 0x29 pad[2] 0x82 is_individual 0x78,
   outerll120 0x28/0x80, **on_board_led effect 0x25, sb 0x29|0x80, cf 0xBF** (board stores 0x87),
   on_board_led_1..9 0x28/0x80, j_rgb_2 0x2A/0x80, save 0.
2. Stream: report 0x53 = `53 25 06 00 00` + 240 × RGB (725 bytes). **RGB order** (no swap in this mode).
   For one uniform colour, fill all 240 slots.
- ioctl: HIDIOCSFEATURE = _IOC(RW,'H',0x06,len), HIDIOCGFEATURE = _IOC(RW,'H',0x07,len).

### USB evidence (usb-rea, usbmon on bus 6)
- Captures in `docs/usb/`: `mystic2.pcapng` (one write per colour, labelled) and `mystic-stream.pcapng` (20 fps stream).
  `usb-rea diff_actions` on `mystic2` infers exactly two commands: `enable direct` = SET_REPORT 0x52 (setup
  `21 09 52 03 00 00 b9 00`, 185 B, all bytes constant) and `color` = SET_REPORT 0x53 (setup `21 09 53 03 00 00 d5 02`,
  725 B, slot bytes = colour × 1.0, confidence 100%). No handshake and no replies are needed.
- usb-rea artefacts to ignore: it calls every 6th byte an `xor8` checksum, which is a coincidence of uniform fills
  (R = XOR of the 239 identical triples that follow). It also files a repeated identical frame as
  "background polling", so stream captures need one write per action.
- HID descriptor (`/sys/class/hidraw/hidraw0/device/report_descriptor`): Input/Output 0x01, 0x02, 0xD0, 0xFA, 0xFC
  (64 B); Feature 0x52 (185), 0x53 (725), 0x80-0x82 (242), 0xA0-0xA2 (761). OpenRGB uses only 0x52/0x53 (and 0x01 for
  firmware queries). GET 0x80-0x82 returns a 16-byte pattern repeated 15× (`ff ff ff ff 1a ff 00 00 2a 00 ff 00 80 00 1e 00`),
  meaning unknown. GET 0x53 and 0xA0-0xA2 return the previous reply's buffer: **readback is not trustworthy**.
- Board **keeps the last frame** when the stream stops (verified ≥30 s). No keepalive needed.
- usb-rea issues: MCP `hid_descriptor` fails for descriptors >127 B (`Path(hex).exists()` → ENAMETOOLONG; the CLI
  with the sysfs path works). `capture_start` needs `dumpcap` (group `wireshark`, user not in it) → captured with
  `sudo dumpcap -i usbmon6` instead.

## Pitfalls seen
- The controller **wedged** after heavy experimental traffic: it stopped redrawing even valid writes.
  `sudo usbreset 0db0:0076` recovered it. The daemon needs a health/recovery story.
- Static mode (0x52 only): the board stores colours but redraws inconsistently, and forced redraws blink. Don't use it.
- OpenRGB: per-board table for 0x7E26 assumes 0 onboard/2 JRGB layout; its Direct mode didn't work reliably here
  and its CLI static path sometimes sends no set report at all (seen with Frida hooks on hidapi).
- Readback of 0x52 can lag a write by one.

## Open questions
- Does sending the enable message engage Direct mode reliably from a cold boot / static state, or does it need a
  USB reset first? (After the reset it worked; before it, attempts were inconsistent.)
- What the fans show on shutdown/sleep, and whether the hidraw node survives resume.
- Slot map per fan model. The bisection answers suggest the two models see different slot ranges, which would
  allow per-model tint correction on the slots only one model shows. Only a mapping session can confirm it.
- GPU LED at 20-30 Hz: smooth? (OpenRGB static path worked; streaming never confirmed by eye.)
- User can USB-reset the controller without root: ACLs from OpenRGB's udev rules give `caio` rw on
  `/dev/hidraw0`, `/dev/i2c-7` and `/dev/bus/usb/006/003` (checked with getfacl). Keep `openrgb` installed for them.

## State
- `rgb-temp.service` and `openrgb-server.service` (user units) are **disabled and stopped**.
  `~/.local/bin/rgb-temp` is the old OpenRGB-SDK version. Replace it with direct hidraw (no OpenRGB needed for the board).

---

# Plugin requirements analysis

Goal: one Omarchy shell plugin that makes the case and GPU lighting show thermal load as a smooth blue → green →
yellow → red curve, in step with the fan curves, and shows temps, fans and lighting health in the bar.
Scope is this PC, but devices are found by name, not by number.

## Functional
| # | Requirement | Source |
|---|---|---|
| F1 | Intake fan LEDs (Mystic Light, 240-slot stream) show load as a continuous hue curve 240° → 0° with smoothstep easing. | user |
| F2 | GPU LED (Nitro Glow) shows GPU load on the same palette, following the GPU curve. | user |
| F3 | Changes are smooth: colour eased with an EMA (τ ≈ 1 s), frames at ≤ 30 fps while it moves, no blink. | user, verified on the board |
| F4 | Responsive: a load spike shows within ~1-2 s. Cooling fades back as slowly as the fans do. | user |
| F5 | Bar widget: an icon tinted with the live case colour, plus a tooltip with CPU/GPU temps and fan duty. | design |
| F6 | Popup: CPU Tctl, GPU junction, RPM and duty for cooler/intake/exhaust, the colour scale with a marker, LED status, and a "Fan curves" button that opens CoolerControl. | design |
| F7 | Health: each failure shows as a warning tint plus a one-line fix: no `nct6687` hwmon (DKMS broke after a kernel update), `coolercontrold` down, LED controller missing or no permission, GPU LED missing, engine crashed. | design |
| F8 | Recovery: re-initialise after resume or re-enumeration, and offer a "Reset LED controller" action (USBDEVFS_RESET as the user, no root). | findings (wedge) |
| F9 | Settings in Omarchy's plugin settings (manifest schema): LEDs on/off, the curve inputs (see D1), bar label. | design |
| F10 | Follows the Omarchy theme, motion and language (`Commons.Color`, `Style`, `i18n/en.json`, PlainText). | platform rules |

## Non-functional
| # | Requirement |
|---|---|
| N1 | Idle cost ≈ 0: sensors read at 4 Hz, and a frame is sent when the 8-bit colour changes, plus one refresh per second (see the dropped-frame finding below). Target < 1 % of one core. |
| N2 | No new runtime dependencies: python3 stdlib only (hidraw/i2c via `fcntl.ioctl`). No OpenRGB server, no pip packages. The `openrgb` package stays installed for its udev ACLs. |
| N3 | Devices are found by name every time: hwmon by `name`, hidraw by `0DB0:00000076`, i2c by "AMDGPU DM i2c OEM bus". |
| N4 | Never set the save byte (184 = 0), so nothing is written to the board's flash and the BIOS effect returns after a power cut. |
| N5 | Fail safe: if the engine dies, the LEDs freeze on the last colour (verified) and the fans are unaffected (CoolerControl is separate). |
| N6 | Survives shell restarts and plugin hot-reloads. A restart re-initialises without a visible blink where possible. |
| N7 | One writer to the LEDs: OpenRGB/SignalRGB must not drive the board at the same time. Document it, no detection. |
| N8 | No credentials and no network. Data from files and processes is rendered as PlainText. |

## Facts the design must respect
- Protocol: 0x52 enable once, then 0x53 frames (RGB order, all 240 slots). Readback is stale, so a wedged controller
  cannot be detected; the only remedy is a USB reset (allowed for the user).
- Platform: kinds `service` + `bar-widget`. The service runs while the widget is on the bar. The widget gets it
  with `bar.shell.serviceFor(moduleName)` and must hand it `settings` (the service gets no bar settings). The service
  finds bundled scripts through `manifest.__sourceDir`. `keepLoaded: true` keeps the service across plugin
  hot-reloads (code changes then need a shell restart). Child processes: Quickshell `Process` +
  `SplitParser` stdout + `stdinEnabled`/`write()` (patterns in agents/Panel.qml, local-models/Models.qml).
- Fan state needs no API: `nct6687` pwm1-6 (0-255) and fan1-6_input are world-readable. CoolerControl's REST API
  (auth, default password) is not needed for a read-only plugin.

## Out of scope (named, not built)
Fan curve editor (CoolerControl's UI does it), fan-mode switching, other boards and GPUs, effects or animations,
RAM/other RGB, GPU fan control, OpenRGB integration, a CoolerControl password check.

## Risks to settle while building
1. Cold boot: does the enable engage without a USB reset? Test after a reboot. If not, the engine resets at start.
2. Suspend/resume: LED state and the hidraw node after resume.
3. GPU i2c streaming: smooth, no side effects. Confirm by eye.
4. Hold time beyond 30 s (expected: indefinite). Check after 10 minutes.

## Decisions (user, 2026-11-29)
| | Choice |
|---|---|
| Colour source | The intake fans' actual duty (`nct6687` pwm3), 30 % floor = blue, 100 % = red. GPU LED: the GPU curve's duty at the current junction temp. |
| Engine | Inside the plugin: the service runs it as a child process. No systemd units. |
| Bar label | Tinted icon + hottest temperature (max of Tctl and GPU junction). |
| Tint | None: raw HSV output (calibration found no correction worth having, 2026-11-30). |
| Sleep/shutdown | Left to the board/BIOS. No code. |
| Location | Git repo `~/Projects/omarchy-thermal-rgb`, symlinked to `~/.config/omarchy/plugins/caio.thermal-rgb`. |

These decisions remove F9's settings entirely: nothing is left to configure, so the manifest has no `schema`.

---

# Design

## Layout
```
~/Projects/omarchy-thermal-rgb/          ← symlink target of ~/.config/omarchy/plugins/caio.thermal-rgb
├── manifest.json      id caio.thermal-rgb, kinds [service, bar-widget], keepLoaded, defaultSection right
├── Service.qml        runs engine.py, parses its status lines, exposes properties, restarts it
├── BarWidget.qml      WidgetButton (tinted icon + hottest °C) and a PopupCard with details
├── engine.py          stdlib-only: sensors → curve → colour → hidraw / i2c; JSON lines out, commands in
├── i18n/en.json
├── tests/test_engine.py   unittest, run with `python3 -m unittest`
├── NOTES.md, docs/usb/    findings and capture evidence
```

## Data flow
```
hwmon k10temp temp1 ─┐                     ┌─ 0x53 frame → /dev/hidraw* (Mystic Light, 240 slots) → intake fans
hwmon amdgpu temp2 ──┼─ engine.py (4 Hz) ──┤
hwmon nct6687 pwm/fan┘   EMA τ 1 s, ≤ 30 fps└─ SMBus 0x28 regs 0x1A-0x1C → /dev/i2c-N (Nitro Glow) → GPU LED
/etc/coolercontrol/config.toml (curves, read on mtime change)
        │ stdout: one JSON status line per second (and on health change)
        ▼
Service.qml (Process + SplitParser) ── properties ──▶ BarWidget.qml (bar + popup)
        ▲ stdin: {"cmd":"reset"}
```

## engine.py
- **One loop, no threads.** `select()` on stdin with a timeout set to the next deadline: the sensor read every
  250 ms, the next frame while the colour is still moving (≤ 30 fps), and the health check every 30 s.
  Closing stdin (the service stopping) ends the engine.
- **Sensors.** hwmon found by `name` (k10temp `temp1_input` = Tctl, amdgpu `temp2_input` = junction, nct6687
  `pwm1-6`, `fan1-6_input` with labels). On ENOENT, look the devices up again.
- **Curves.** `tomllib` reads `/etc/coolercontrol/config.toml` (world-readable) at start and again when its mtime changes:
  `p_case_gpu.speed_profile` gives the GPU LED curve, and the lowest duty in the case profiles gives the floor.
  If the file can't be read or parsed, the engine uses today's points built in and reports `curves: defaults`.
- **Targets.** case x = (pwm3/255·100 − floor)/(100 − floor). GPU x = (interp(p_case_gpu, Tj) − floor)/(100 − floor).
  Both clamped to 0..1.
- **Colour.** EMA x += (target − x)·(1 − e^(−dt/τ)), τ = 1 s. Hue = 240°·(1 − smoothstep(x)), then HSV(h, 1, 1) → RGB.
  Output goes to the LEDs as-is: the tint calibration session found no correction worth having (see below).
- **MysticLight.** Finds hidraw by `HID_ID … 0DB0:00000076`. `open()` sends the 0x52 enable once, then waits 100 ms
  (`SETTLE`). `show(rgb)` sends `53 25 06 00 00` + rgb×240 when the colour changes, and again every 1 s (`REFRESH`).
  Never sets the save byte. On OSError it closes the device and retries every 2 s.
  `reset()` sends USBDEVFS_RESET (`_IO('U', 20)`) on `/dev/bus/usb/BBB/DDD` (busnum/devnum from the hidraw's USB
  parent in sysfs; the user has an ACL on it), waits ≤ 5 s for the device to come back, then calls `open()`.
- **NitroGlow.** Finds `/dev/i2c-N` whose `name` is "AMDGPU DM i2c OEM bus", `I2C_SLAVE` 0x28, writes mode reg 0x10 = 0x06
  (custom) once, then writes only the channel registers 0x1A/0x1B/0x1C that changed (one 2-byte write each).
- **Resume.** If CLOCK_BOOTTIME advanced more than 2 s beyond CLOCK_MONOTONIC between ticks, the machine slept:
  re-open both devices and force a frame.
- **Health** (in every status line): `fans` (nct6687 present), `coolercontrol` (`systemctl is-active` every 30 s),
  `board` and `gpu_led` (`ok | missing | denied | error`), `curves` (`ok | defaults`).
- **Status line**: `{"cpu":62.1,"gpu":55.0,"hot":62.1,"fans":[{"label":"CPU Fan","rpm":657,"duty":30},…],
  "case":"#1a40ff","gpu_led":"#0000ff","x":0.12,"health":{…}}`. Colours go to both LEDs unchanged, so the bar
  shows exactly what the hardware was told.

## Service.qml
- `property var manifest` (injected). The script path is `manifest.__sourceDir + "/engine.py"`.
- `Process { command: ["python3", "-u", script]; stdinEnabled: true; stdout: SplitParser {…} }`.
  Lines over 8 KB or with invalid JSON are dropped. The last stderr line is kept (bounded) for the popup.
- On exit it restarts with backoff (2 s doubling to 60 s, reset after 5 min up) and sets `engineRunning = false`.
- Exposes `cpu`, `gpu`, `hot`, `fans`, `caseColor`, `gpuColor`, `x`, `health`, `engineRunning`, `lastError`,
  and `resetLeds()` (writes `{"cmd":"reset"}`).
- `keepLoaded: true`: other plugins' hot-reloads don't restart the engine. Code changes take effect on
  `omarchy-restart-shell`.

## BarWidget.qml
- `service: bar.shell.serviceFor(moduleName)` (the pattern io.github.simoz.outbound uses).
- `WidgetButton`: text is the md-fan glyph plus ` 62°` (icon only on a vertical bar). `foreground` is the case
  colour tinted toward the bar foreground for contrast. If any health item is not ok, the warning glyph shows and
  `active` gives the urgent colour.
- Tooltip: `CPU 62 °C · GPU 55 °C · Intake 45 %`.
- PopupCard (left click):
  - CPU and GPU temps.
  - A fan table: Cooler (fan1/2), Intake (fan3), Exhaust (fan4-6), each with RPM and duty.
  - The palette as a gradient bar with a marker at x, plus case and GPU swatches.
  - Health lines with a fix hint each.
  - Buttons "Fan curves" (`xdg-open http://127.0.0.1:11987`) and "Reset LEDs".
- All text `Text.PlainText`. Strings from `i18n/en.json`. Numbers through `Commons.I18n.formatNumber`.

## Testing
- `tests/test_engine.py`:
  - curve interpolation and the duty → x mapping, including clamps;
  - x = 0 → (0,0,255) and x = 1 → (255,0,0);
  - the enable packet equals the payload captured in `docs/usb/mystic2.pcapng` (golden bytes);
  - frame layout;
  - hwmon/hidraw/i2c discovery against a fake sysfs tree in a tmpdir;
  - resume detection.
- `omarchy plugin validate` and `omarchy agent look plugin` (with QML errors).
- By eye, each one confirmed by you:
  - idle blue;
  - `stress-ng` CPU load moves the intake LEDs as the intake duty rises, and they fade back;
  - GPU load moves the GPU LED;
  - Reset LEDs works;
  - after a shell restart, a reboot (the cold-boot risk) and suspend/resume;
  - still holding after 10 minutes.
- Cost: engine CPU over 60 s idle and 60 s under load (`ps -o %cpu`).

## Build order
1. `engine.py` with MysticLight + tests, run by hand. Confirm the LEDs follow the intake duty.
2. NitroGlow over i2c. Confirm it's smooth.
3. manifest + Service.qml + BarWidget.qml, symlink, validate, look, `omarchy plugin enable`, `omarchy bar put`.
4. ~~Tint calibration~~: done — no correction (raw output). The intake fans read white/red/green correctly and
   only show purple in the blue on the last 3 models (a splitter limitation); the GPU bar is pink at white but the
   trial red-gain reduction was rejected as not worth it. `TINT` in `engine.py` does not exist by design.
5. Robustness: shell restart, reboot, suspend. Then decide whether a USB reset at start is needed.
6. Clean-up, with your OK: remove `~/.local/bin/rgb-temp` and the two old user units. Run `git init` and commit when you ask.

---

# Progress log

## Session 2026-11-29: build step 1 done (engine + board driver)
Files written:
- `engine.py`: about 250 lines, stdlib only. It reads sensors, computes the colour from intake duty, drives the board,
  prints JSON status lines and takes the `reset` command.
- `tests/test_engine.py`: 9 unittest tests. They cover level clamping, the colour endpoints, the enable packet
  matching frame 31 of `docs/usb/mystic2.pcapng`, the frame layout, the CoolerControl floor parsing, and discovery
  against a fake sysfs tree (hwmon, hidraw, USB parent node).
  - Run: `cd ~/Projects/omarchy-thermal-rgb && python3 -m unittest discover -s tests` → `OK`.

Verified on the hardware (each confirmed by the user's eyes):
- **The board drops a frame sent right after the enable report.** The first run left the fans off at idle, because
  only one frame went out and it came straight after the enable. Two follow-up tests:
  - one more frame on its own → blue;
  - enable, 50 ms pause, frame → red, no visible blink.
  - Fix in `engine.py`: `SETTLE` = 100 ms after the enable, and `REFRESH` resends the current frame every 1 s, so a
    lost frame can't leave the LEDs dark.
- **Idle:** plain blue (duty 30 % = floor).
- **`stress-ng --cpu 0 --timeout 90s`:** the user saw a smooth fade blue → green/yellow under load and back to blue
  afterwards. Engine log during the run (Tctl °C, intake duty %, x, colour):

  | Phase | Tctl °C | Intake duty | x | Colour |
  |---|---|---|---|---|
  | Idle | 49 | 30 % | 0.00 | `#0000ff` |
  | Ramp | 86.5 | 69 % | 0.54 | `#40ff00` |
  | Plateau | 87.6 | 74 % | 0.63 | `#c3ff00` (yellow-green) |
  | Cooling | 72.5 | 70 % | 0.60 | `#92ff00` |
  | Cooling | 64 | 58 % | 0.46 | `#00ff43` |
  | Cooling | 59 | 46 % | 0.31 | `#00e8ff` |
  | Cooling | 55 | 34 % | 0.15 | `#003cff` |

  The colour follows CoolerControl's fast-up/slow-down duty, as designed. All-core load tops out at about 74 % duty,
  so it reaches yellow-green and never red. Red needs the curve's 100 % point (Tctl 93 °C or GPU junction 100 °C).
- **Health in the status lines:** fans ok, coolercontrol ok, board ok, curves ok (floor 30 read from `config.toml`).
- **Cost:** `ps` showed 0.5 % CPU averaged over the first 108 s, which included the load ramp, and under 1 s of total
  CPU time. A clean 60 s idle measurement was started and aborted, so it's still to do.

## State left behind
- No engine running. The board shows the last frame (blue). The test engine and its `/tmp` dir were removed.
- `usbmon` module is loaded (from the captures). It goes away at reboot.
- Old pieces still on disk, disabled: `~/.local/bin/rgb-temp`, `~/.config/systemd/user/{rgb-temp,openrgb-server}.service`.
  Delete them in build step 6, with the user's OK.
- The project dir is not a git repo yet. Run `git init` and commit only when asked.
- CoolerControl still uses the default password. The user should change it; the plugin doesn't need it.

## How to run the engine by hand (for testing)
The engine exits when stdin closes, so hold a FIFO open:
```
D=$(mktemp -d) && mkfifo $D/in
setsid sh -c "exec sleep 3600 > $D/in" </dev/null >/dev/null 2>&1 &
setsid sh -c "exec python3 -u ~/Projects/omarchy-thermal-rgb/engine.py < $D/in > $D/out.log 2> $D/err.log" </dev/null &
echo '{"cmd":"reset"}' > $D/in     # USB-reset the controller
tail -1 $D/out.log | jq .           # status
```
Stop it by killing the exact PIDs (`ps -eo pid,args`). Don't use `pkill -f`: it matches the calling shell.

## Next session: continue at build step 2
1. **NitroGlow (GPU LED)** in `engine.py`:
   - find `/dev/i2c-N` named "AMDGPU DM i2c OEM bus", `I2C_SLAVE` 0x28;
   - set mode reg 0x10 = 0x06 (custom), then write regs 0x1A/0x1B/0x1C;
   - GPU x = (interp(`p_case_gpu` curve, junction) − floor)/(100 − floor). Extend `load_floor` to return the curve.
   - Add `gpu_led` to the health and status, and tests for interp and the i2c bus discovery.
   - Confirm by eye that it's smooth (GPU load: a game, or `vkcube`).
2. Then steps 3-6 of the build order above:
   - plugin QML (`manifest.json`, `Service.qml`, `BarWidget.qml`, `i18n/en.json`), symlinked to
     `~/.config/omarchy/plugins/caio.thermal-rgb`;
   - tint calibration;
   - robustness checks (reboot/cold boot, suspend, shell restart, 10-min hold, Reset button);
   - clean-up.
3. Still to measure: engine CPU over 60 s at idle (`/proc/<pid>/stat` fields 14+15).

## Session 2026-11-30: build step 2 done (GPU LED), tint settled, clean-up
- **NitroGlow in `engine.py`**: `i2c_bus()` finds `/sys/class/i2c-dev/i2c-*` by the name "AMDGPU DM i2c OEM bus"
  (here `/dev/i2c-7`), class `NitroGlow` sets mode 0x10 = 0x06 at open and writes only the R/G/B registers that
  changed (one 2-byte write each; the controller keeps the colour when the stream stops). No refresh needed.
- **Curves**: `load_floor` became `load_curves` → `(floor, p_case_gpu curve)`; new `interp()` clamps at both ends;
  `DEFAULT_GPU_CURVE` mirrors today's points. Status line gained `gpu_led` (colour before any correction) and
  `health.gpu_led`; both devices are re-opened after a sleep (CLOCK_BOOTTIME check).
- **Tests**: 12, `python3 -m unittest discover -s tests` → OK. New: interp clamping, `load_curves` floor + GPU
  curve, i2c bus discovery by name, and `NitroGlow.show` writing only the changed channels.
- **On the hardware**: real config → both LEDs blue, all health ok. GPU path proved with a temporary steeper curve
  (`[[0,30],[40,100]]` via a patched `load_curves` default): at junction 46 °C the bar eased blue → green → yellow
  → red over ~2 s, no i2c errors, and stayed red. **Not yet seen under real GPU load** — see below.
- **Tint calibration (done, no correction)**: fans at #ffffff white, #ff0000 pure red, #00ff00 pure green; blue
  #0000ff is deep blue on the first 3 fan models and purple on the last 3 (the splitter limitation NOTES predicted).
  The GPU bar reads pink at white; a 20 % red-gain reduction was tried and rejected as not worth it. Decision:
  raw HSV output, no `TINT` constants.
- **Heavy GPU load is still unverified.** Unigine Superposition is unusable here: `/usr/bin/unigine-superposition`
  sets `QT_QPA_PLATFORM=wayland;xcb` and aborts, and from a writable copy with `QT_QPA_PLATFORM=xcb` the engine
  loads shaders then SIGABRTs in its script interpreter (black window). `superposition_cli -xml` prints its usage
  and does nothing — XML/CLI automation is Pro-edition only. `vkcube --c 0` leaves the junction at 47 °C, and no
  model is on disk for `llama-cli` (Vulkan) load. The real check needs a game: junction must pass 60 °C for the
  bar to leave the floor.
- **Clean-up done** (with the user's OK): removed `~/.local/bin/rgb-temp` and the user units `rgb-temp.service` +
  `openrgb-server.service` (`systemctl --user daemon-reload` run). `git init` + first commit `8e3ede9`
  ("Thermal RGB engine: Mystic Light board + Nitro Glow GPU LED").
- Board and GPU LED were left holding #0000ff; no engine running.

## Session 2026-11-30: build step 3 done (plugin on the bar)
Files: `manifest.json` (kinds service + bar-widget, `keepLoaded`, no schema), `Service.qml`, `BarWidget.qml`,
`i18n/en.json`; symlinked to `~/.config/omarchy/plugins/caio.thermal-rgb`, enabled and put in the right section.
- `Service.qml`: `Process` (`python3 -u <manifest.__sourceDir>/engine.py`, `stdinEnabled`, `SplitParser` stdout/stderr),
  JSON lines over 8 KB or unparseable are dropped, status properties (`cpu`, `gpu`, `hot`, `fans`, `caseColor`,
  `gpuColor`, `progress`, `health`, `healthy`, `engineRunning`, `lastError`), `resetLeds()` writes `{"cmd":"reset"}`,
  restart with backoff 2 s → 60 s, reset after a run of five minutes.
- `BarWidget.qml`: `WidgetButton` (fan glyph + hottest °C, tinted with the case colour, `md-fan_alert` in the urgent
  colour when unhealthy), tooltip, `PopupCard` with CPU/GPU temps, the hue palette as 40 swatches with a marker at x,
  case/GPU swatches, the six fan headers (label · rpm · duty), one line per health problem from `i18n/en.json`,
  and the "Fan curves" (`xdg-open http://127.0.0.1:11987`) and "Reset LEDs" buttons.

Gotchas found on the way:
- `omarchy plugin validate` **refuses a plugin folder that is itself a symlink** ("symlinks are not allowed inside a
  plugin folder"); validate the repo path instead. The shell still discovers and runs the symlinked plugin, but always
  logs `qmlscanner: Module path ... is outside of the config folder`, and **saving a file in the symlinked repo does
  not hot-reload it** — `omarchy-restart-shell` is needed after edits.
- A plugin enabled while the shell runs is not mounted on the bar until the shell restarts (`omarchy bar put` alone is
  not enough).
- QML gotcha: `service.caseColor` is a **string**, so `c.r` is `undefined` and `Qt.rgba(NaN, …)` gives black — the
  widget drew an invisible black label. Fixed with a `readonly property color caseColour` (typed) before the mix.
- One `WidgetButton` foreground serves both glyph and label, so the temperature is tinted with the case colour too,
  not left in the bar's text colour.

Verified: `omarchy plugin validate` OK (repo path), `omarchy agent look plugin` renders it with no QML errors,
engine running as the plugin's child (`python3 -u .../caio.thermal-rgb/engine.py`), bar shows the blue fan glyph and
`56°`, popup shows the temps, scale, fan table and both buttons. Still unverified: the popup's health lines (nothing is
broken right now), cold boot, suspend/resume, shell restart with the widget mounted, and the 10-minute hold.

## Next session
1. Robustness: cold boot (does the 0x52 enable engage without a USB reset?), suspend/resume, shell restart with the
   widget mounted, 10-minute hold, and the Reset LEDs button.
2. Health lines: force a failure to see them (stop `coolercontrold`, or remove read access to the hidraw node).
3. Heavy GPU load: a game, until the junction passes 60 °C and the GPU bar leaves blue.
4. Measure the engine's CPU over 60 s idle (`/proc/<pid>/stat` fields 14+15).


