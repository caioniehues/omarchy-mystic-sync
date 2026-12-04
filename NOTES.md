# Hardware and protocol notes

Evidence behind `engine.py`. Device numbers (`hidraw*`, `i2c-*`, USB bus/dev) change between boots;
the engine finds every device by name, so read any number below as an example.

Machine: MSI B650 GAMING PLUS WIFI (MS-7E26), Ryzen 5 7600X, Sapphire RX 7800 XT Nitro+.

## Fans (working)
- Driver: `nct6687d-dkms-git` (AUR); `nct6683` blacklisted in `/etc/modprobe.d/nct6683_blacklist.conf`,
  loaded via `/etc/modules-load.d/nct6687.conf`. Old `/etc/modules-load.d/nct6683.conf.disabled`.
- Headers (since 2026-12-04, afternoon): fan1 CPU and fan2 Pump drive the air cooler push-pull (2 Nox Hummer H-Fan
  Pro); fan3 System #1, the 3 side intake fans from an MSI MAG CoreLiquid M360 kit (one rpm); fan4 System #2 is empty
  (CoolerControl "Unmanaged", so the firmware drives it, `pwm4_enable` 2; in no engine role, so no fan and no stall);
  fan5 System #3, the 3 bottom intake Nox Hummer Easy Link Lite (3-pin, one rpm), header in **DC** mode; fan6
  System #4, the third H-Fan Pro, exhaust, in line behind the cooler (push-pull-push), so it runs the cooler's curve
  (engine role `cpu` with fan1 and fan2). Before: the cooler's own fans on fan1/fan2, the 3 H-Fan Pro as exhaust on
  fan4-6, and the Easy Link Lite fans on the GPU's fan header, following the card, not CoolerControl.
- CoolerControl 5.1.1 (`coolercontrold`, API 127.0.0.1:11987, login CCAdmin / default password, change it).
  The panel writes through the API with a write-access token (`~/.config/caio.thermal-rgb/coolercontrol-token`).
  - Base setup (what Restore returns to): CoolerControl's generated **Performance** set. fan1, fan2 → "CPU Cooler
    (Performance)", Tctl `[30,40] [50,70] [65,100]`; fan3 → "Case Airflow (Performance)", Mix Max of a Tctl and a
    GPU-junction part, both `[40,40] [60,80] [72,100]`; fan4-6 → "Case Exhaust (Performance)", that minus 15 %.
    Function "Auto Fan (Performance)": deviance 1 °C, response 1 s, only downward. After the layout change the
    snapshot was edited to match: fan5 → "Case Airflow (Performance)", fan4 → "Unmanaged", and (push-pull-push)
    fan6 → "CPU Cooler (Performance)".
  - Generated presets come from `resources/auto_profiles.toml` in the daemon (tag 5.1.1); Silent smooths the CPU
    cooler through an `Auto EMA temp1 8s` custom sensor.
  - Older profiles `p_cpu_cooler`, `p_case_cpu`, `p_case_gpu`, `p_intake` and function `fn_smooth` still exist but
    drive no header.
- Stress test (all-core, on the older `p_*` curves): Tctl levels off at 87-88 °C, cooler 90 %, case 72 %.

### Calibration and true duty (CoolerControl 5.x, 2026-12-04)
- fan1, fan2, fan3, fan5 and fan6 were calibrated again after the layout change (2026-12-04, 14:53-15:14); the same run
  found no fan on fan4 (empty now), fan7 and fan8 (`Stepped`, top speed 0 rpm, start duty 100 %), and the engine reads
  those three on the chip's scale (`/etc/coolercontrol/calibrations.json`, world-readable). A calibrated header's
  curves, fixed speeds and shown duty are **true duty**: 1 % is the fan's lowest steady speed, 0 % is "off" (chip duty
  0). hwmon's `pwmN` keeps the chip duty, so the engine converts it (`true_duty`, a port of `device_to_true_duty` in
  `calibration/curve.rs`, tag 5.1.1). Steady readings matched CoolerControl's `/status` within 1 point (it shows the
  duty it commanded, which can sit 1 above the inverse). The installed `/usr/bin/coolercontrold` 5.1.1-2 has the same
  function at `0x1319f50` (rizin through REA: its asserts carry curve.rs lines 317 and 342, as in the tag, and its
  branches match), with the floor lookup at `0x131a510`. After the recalibration the running engine reloaded it, and
  its duty for each header matched `/status` (47, 47, 39, 39, 24 %).
- Only the bottom intake (fan5, DC) stops: 0 rpm to chip 18 %, 341 rpm at 20 % (CoolerControl's start duty), so true
  1 % is chip 20 %. The others hold a floor up to a knee: CPU, Pump and exhaust (H-Fan Pro) ~770 rpm to 24 %, the side
  intake (fan3) ~535 rpm to 12 %; true 1 % is chip 4, 4, 2 and 1 %, and true 0 % and 1 % spin the same. Top speeds:
  2371, 2343, 1948, 1197 and 2352 rpm (fan1, 2, 3, 5, 6). The driver passes 0 through untouched (Ghidra on the
  loaded `nct6687.ko`: `nct6687_write_hwmon`, `nct6687_write_target`).
- Profiles made before calibration are read on the new scale: auto-create (the panel's presets) marks converted ones
  `(…, Calibrated)`. The preset Modes were regenerated after calibration for that reason.

### BIOS and EC (7E26 BIOS 1.O4, 2026-12-04)
- The live HII database (address and length in the `HiiDB` EFI variable, a `Reserved` range readable through
  `/dev/mem`) holds the Setup forms; IFRExtractor-RS form package 8 with string package 16 gives Hardware Monitor.
  Copies and decoders: `~/.local/share/caio.thermal-rgb/bios-2026-12-04/` (`decode.py`, `ecdump.py`, `after-dc.sh`).
- `Setup` variable (`ec87d643-…`) offsets: fan type select CPU `0x37C` (Auto Detect), Pump `0x394` (PWM), SYS Fan1-4
  `0x3AC 0x3C7 0x3E2 0x3FD` (0 PWM, 1 DC, 2 Auto). SYS Fan1, 2 and 4 are set to **PWM**, SYS Fan3 to **DC** (`0x3E2` = 1,
  read from efivarfs after the layout change, for the 3-pin Easy Link Lite fans); the factory default (`StdDefaults`)
  is DC. Smart Fan is enabled on all; SYS Fan2-4 curves are 0/25/58/75 % at 0/45/70/85 °C.
- EC port 1 (`0xA24` page, `0xA25` index, `0xA26` data). With the driver unloaded the firmware drives everything:
  `0xA00` (manual bits) 0, chip duty out (`0x160+`) 38/38/31/12/12/12 % with the exhaust still at its floor,
  `0xA08-0xA0F` 0x40 each, FANOUT_CFG `0x1D0+` a0 a2 aa ac ae b0 b2 a4 (bit 7 enabled; the rest undocumented).
  Never read it with the driver loaded: an interleaved access can send one of the driver's writes to the wrong register.
- On Windows the intake and exhaust fans stopped at 0 % and the cooler did not. Fan Control (LibreHardwareMonitor)
  writes the same registers as the driver on a B650 (`Nct677X.cs` plain NCT6687D path: `0xA00` bit, `0xA28+`,
  `0xA01` handshake; `LpcIO.cs` keeps NCT6687DR for B840/B850/B860/X870/Z890), so the difference is most likely the
  header mode (inferred, not seen in the BIOS then): SYS Fan1-4 were still at the DC default, set to PWM by hand later;
  the cooler's headers were PWM/Auto all
  along. No fan model here lists a 0 rpm mode on PWM: Nox H-Fan Pro 600-2200 rpm, start voltage 7 V
  (nox-xtreme.com/en/cooling/h-fan-pro); M360 fans up to 2000 rpm at 21.6-78.7 CFM, so a ~550 rpm minimum, which
  matches fan3's 530 rpm floor (msi.com MAG-CORELIQUID-M360/Specification). On the GPU's header, the Easy Link Lite
  fans stopped with the GPU's zero rpm (amdgpu `gpu_od/fan_ctrl/fan_zero_rpm_enable` 1, stop temperature 55 °C).
- Manual (B650 GAMING PLUS WIFI, p. 41): SYS_FAN1~4 default to DC mode, 2 A / 24 W each; CPU_FAN1 Auto and
  PUMP_FAN1 PWM, 3 A / 36 W. In DC mode pin 2 carries the control voltage and pin 4 is not connected, so a 4-pin fan
  sees its PWM input open (full speed) and only the voltage sets its speed.
- DC Mode tried on SYS Fan1-4 (2026-12-04 10:16-10:46) and put back to PWM. With DC every SYS fan stops: below
  chip duty 18 % (intake) and 28-35 % (exhaust), but once running the exhaust can't go below ~750-1000 rpm (Nox
  start voltage 7 V) vs ~660-740 rpm on PWM; the intake's floor drops to 357 rpm. With the driver unloaded the
  firmware's 29 % stopped fan4 and fan5. The EC pages 0x01, 0x0A, 0x0C, 0x0E show no mode bit (FANOUT_CFG `0x1D0+`
  unchanged); only readings differ. Both calibrations and the scripts (`after-dc.sh`, `after-pwm.sh`, which restores
  `calibrations-pwm.json`) are in the folder above.

### Live state, and how it got there (2026-12-04)
`./engine.py --cc-state` prints CoolerControl's state now, read-only from its files: each header's profile and curves,
the FAN PRESETS rows, each role's tuning, every Mode with its headers and which one is active, the calibrations, and
what Restore (`r` in the wide view) and Release put back. Read it there, not here. How it got there:
- The first per-row preset made **Thermal RGB · CPU Balanced · Intake Balanced** (evening) and moved fan6 onto "CPU
  Cooler (Balanced, Calibrated)" (a dry `POST /profiles/generate` first: it reused every profile and made nothing new).
  The Mode before it, **Thermal RGB · CPU Balanced · Case Balanced** (regenerated after calibration, with fan5 and fan4
  moved after the layout change), held fan6 on "Case Exhaust", so it was deleted, as were the four older Thermal RGB
  Modes.
- CPU smoothing was set to 4 s by mistake, then back to the preset's 8 s; the unused `Auto EMA temp1 4s` sensor
  remains.
- Restore returns to the Performance base and deletes the profiles, functions, sensors and Modes made since the
  snapshot (`~/.local/state/caio.thermal-rgb/cc-snapshot.json`); Modes already gone are skipped.

## RGB hardware
- GPU: Sapphire Nitro Glow V3 chip over i2c (`i2c-dev` loaded at boot); register map in `docs/nitro-glow.md`.
- Board: Mystic Light USB 0db0:0076, 185-byte protocol, `/dev/hidraw*` (user-writable through `99-thermal-rgb.rules` or OpenRGB's udev rules).
- The 6 intake fans are **addressable (ARGB) fans on a splitter**: every fan gets the same LED stream.
  Fans 1–3 have 10–12 LEDs, fans 4–6 have 8–9: LEDs 1–7 green / 8+ blue split every fan, 2026-12-04 (the old
  bisection, "the last 3 didn't show slots >8", was wrong).
  They're two LED types, so the same colour looks slightly different (the "purple-ish blue").
  On a splitter you can't correct one model separately. One of the board's second headers is dead
  (logged here as "JRGB2" and in mystic-sync as "JRAINBOW2"; probably the same header, not re-checked).
- The exhaust fan and the cooler's fans have no lighting.

## Working method: per-LED "sync" Direct mode (smooth, no flicker, verified by eye at 30 fps)
1. Enable: send report 0x52 built from scratch the way OpenRGB's `enable_per_led_msg` is
   (MSIMotherboard185Controller.cpp ~L505-561): every zone effect 0x01, j_rgb_1 sb 0x08/cf 0x80, pipes 0x2A/0x80,
   j_rainbow_1/2 sb 0x29 cf 0x80 count 0x28 (40), j_corsair fan_flags 0x29 pad[2] 0x82 is_individual 0x78,
   outerll120 0x28/0x80, **on_board_led effect 0x25, sb 0x29|0x80, cf 0xBF** (board stores 0x87),
   on_board_led_1..9 0x28/0x80, j_rgb_2 0x2A/0x80, save 0.
2. Stream: report 0x53 = `53 25 06 00 00` + 240 × RGB (725 bytes). **RGB order** (no swap in this mode).
   For one uniform colour, fill all 240 slots.
- ioctl: HIDIOCSFEATURE = _IOC(RW,'H',0x06,len), HIDIOCGFEATURE = _IOC(RW,'H',0x07,len).

### Slot layout (OpenRGB 1.1 source and rizin on `/usr/bin/openrgb` 1.1-1, checked by eye 2026-12-04)
- Board table entry for 0x7E26 (`MSIMotherboard185Controller.cpp`; in the binary at vaddr `0x8a4e80`): 0 on-board,
  0 JPIPE, 2 JRGB, zone set JRGB1, JRGB2, JRAINBOW1, JRAINBOW2, per-LED Direct.
- The 240 slots of report 0x53 are: 0 JRGB1, 1 JRGB2, 2–41 JRAINBOW1 (40), 42–81 JRAINBOW2 (40), 82–201 JCORSAIR.
  Slots 2–41 red lit every fan; slots 2–41 black with the rest white left them dark. Slot 2 is LED 1 of every fan
  (`render_case_slots` in `engine.py`; the `HEADERS` routing table was cut).

### Firmware and the other reports
- Output report `01 B0` + `CC`×62, then read 64 B: byte 2 is the APROM version as two nibbles; `01 B6` gives LDROM
  (OpenRGB `ReadFwVersion`). This board: `01 5a 03 …` (APROM 0.3), `01 5a 15 …` (LDROM 1.5). Common-PID boards put
  their board id in the serial: `HID_UNIQ=7E2623032403` → MS-7E26. Shown on the panel's Setup tab.
- GET 0x52 stores on_board colour flags as 0x87.

### Resting effect (the board's own animation, 2026-12-04)
- `resting_packet()`: the enable report with every zone effect 0x1A (Rainbow wave), colour flag bit 7 cleared (rainbow
  instead of the zone colour), JCORSAIR effect 0x1A, save byte 0. Sent twice 50 ms apart it gives a smooth hardware
  rainbow; the next enable report brings per-LED mode back. Frame 6471 of `docs/usb/mystic-layout-resting.pcapng` is
  the exact report (the test fixture). The engine sends it when paused, while the screensaver runs, and on SIGTERM /
  stdin EOF.
- Other looks, checked by eye: effect 0x16 (colour shift, rainbow colours) shifts all fans together; 0x02 (breathing)
  and 0x01 (static) with the colour bytes set and colour flag bit 7 kept show that colour. A look change reopens the
  board: enable report, then the resting report twice (`docs/usb/rest-looks.pcapng`, byte 184 always 0, 0 failed
  transfers). A shell restart does not run the engine's exit cleanup: no resting report was sent on 2026-12-04.
  Quickshell's `Process::~Process()` calls `QProcess::kill()` (SIGKILL) when the service goes (plugin disable or
  reload, an orderly shell exit); only `running = false` sends SIGTERM, and stdin EOF reaches the engine only when
  the shell dies without its destructors (quickshell `src/io/process.cpp`).
- The screensaver is `/usr/lib/omarchy-screensaver/omarchy-screensaver`, a layer-shell client; the engine finds it
  by its `comm`, `omarchy-screens` (cut to 15 characters), every 5 s.

### USB evidence (usb-rea, usbmon on bus 6)
- Captures in `docs/usb/`: `mystic2.pcapng` (one write per colour, labelled) and `mystic-stream.pcapng` (20 fps stream).
  `usb-rea diff_actions` on `mystic2` infers exactly two commands: `enable direct` = SET_REPORT 0x52 (setup
  `21 09 52 03 00 00 b9 00`, 185 B, all bytes constant) and `color` = SET_REPORT 0x53 (setup `21 09 53 03 00 00 d5 02`,
  725 B, slot bytes = colour × 1.0, confidence 100%). No handshake and no replies are needed.
- usb-rea artefacts to ignore: it calls every 6th byte an `xor8` checksum, which is a coincidence of uniform fills
  (R = XOR of the 239 identical triples that follow). It also files a repeated identical frame as
  "background polling", so stream captures need one write per action.
- HID descriptor (`/sys/class/hidraw/hidraw*/device/report_descriptor`): Input/Output 0x01, 0x02, 0xD0, 0xFA, 0xFC
  (64 B); Feature 0x52 (185), 0x53 (725), 0x80-0x82 (242), 0xA0-0xA2 (761). OpenRGB uses only 0x52/0x53 (and 0x01 for
  firmware queries). GET 0x80-0x82 returns a 16-byte pattern repeated 15× (`ff ff ff ff 1a ff 00 00 2a 00 ff 00 80 00 1e 00`),
  meaning unknown. GET 0x53 and 0xA0-0xA2 return the previous reply's buffer: **readback is not trustworthy**.
- Board **keeps the last frame** when the stream stops (verified ≥30 s). No keepalive needed.
- usb-rea 0.7.14 issues: `hid_descriptor` fails for hex descriptors >127 B in MCP and CLI (`Path(hex).exists()` →
  ENAMETOOLONG); the CLI with the sysfs path works. `wireshark_dissector` output for this board does not load
  ("too many local variables (limit is 200)") and checks the false `xor8`, so `docs/usb/mystic-light.lua` is
  hand-written instead. `capture_start` works without sudo: the user is in group `wireshark`.
- usbmon gives every URB submit the status `-115` (`-EINPROGRESS`); only the completion carries the result. Filter
  real failures with `usb.urb_type == 'C' && usb.urb_status != 0`. A 67 s capture (2026-12-03) had 287/287 frames OK.

## Pitfalls seen
- The board **wedged** after heavy experimental traffic: it stopped redrawing even valid writes.
  `sudo usbreset 0db0:0076` recovered it. The engine resets it once per boot and from the popup's Reset LEDs button.
- Static mode (0x52 only): the board stores colours but redraws inconsistently, and forced redraws blink. Don't use it.
- OpenRGB: per-board table for 0x7E26 assumes 0 onboard/2 JRGB layout; its Direct mode didn't work reliably here
  and its CLI static path sometimes sends no set report at all (seen with Frida hooks on hidapi). mystic-sync later
  ran OpenRGB's Direct mode at ~1 ms per update with every ARGB header at 40 LEDs or fewer (README). Both are true
  of different setups; the engine keeps the direct hidraw path.
- Readback of 0x52 can lag a write by one.

## Lessons from building the engine
- **The board drops a frame sent right after the enable report.** Enable, 50 ms pause, frame works; the engine waits
  100 ms (`SETTLE`) and resends the current frame every second (`REFRESH`) so one lost frame can't leave it dark.
- **Cold boot:** the enable did not always engage without a USB reset, so the engine resets the board once per
  boot (`boot_reset`: the boot_id goes to `$XDG_RUNTIME_DIR/thermal-rgb-board-reset`). It used to reset on every
  start, and each reset is a kernel `reset full-speed USB device` line that the usb-health bar widget counts.
- **1-step changes are invisible.** A slow temperature drift changed the colour by 1/255 per frame, 32 times out
  of 277 back and forth. The board only gets a change of 2 or more (`MIN_STEP`); `REFRESH` sends the exact frame.
- **The GPU chip keeps its colour** when writes stop; only changed R/G/B registers and hardware brightness (`0x3E`, 6–100) are written. Mystic Light uses perceptual `γ = 2.2` software brightness scaling (`gamma_scale`).
- **Colour follows CoolerControl's duty**, so it is as fast-up/slow-down as the fans. Each fan source spans its own
  curve's lowest to highest duty (`fan_span`), found through the header's profile chain (`resolve_chains`): `fans` the
  intake header (fan3), `gpu-curve` the GPU-sourced curve in that Mix. Under Performance (2026-12-04) red needs Tctl or
  GPU junction at 72 °C; under Silent, 78 °C (its intake tops out at 70 %, which used to stop the colour at yellow-green). The stress run below used the old
  `p_case_*` curves, when all-core `stress-ng` topped out at about 74 % intake duty (yellow-green).
  Stress run, Tctl °C / intake duty / colour: idle 49 / 30 % / `#0000ff`; plateau 87.6 / 74 % / `#c3ff00`;
  cooling 59 / 46 % / `#00e8ff`.
- **Tint:** no correction is worth having. Blue is purple on the second fan model (splitter limit); the GPU bar is
  pink at white. The `violet` palette uses only colours that match on both fan models.
- **Users' ACLs:** Either install the standalone `99-thermal-rgb.rules` in `/etc/udev/rules.d/` (grants `uaccess` on `0db0:0076` hidraw/USB and the `1da2:d475` OEM I²C bus) or keep the `openrgb` package installed for its udev rules.
- **Cost:** about 0.5 % of one core (`ps`, first 108 s including a load ramp).

## Omarchy plugin gotchas
- The repo is the plugin folder itself (`~/.config/omarchy/plugins/caio.thermal-rgb`; `~/Projects/mine/omarchy-thermal-rgb`
  links to it), because `omarchy plugin validate` and the plugin rules refuse symlinks. `omarchy plugin remove`
  runs `rm -rf` on a folder with `.git`, and commits not pushed to `origin` go with it.
- Saving `i18n/en.json` reloads its strings live, but an edited `Panel.qml` was still the old one in the open panel:
  run `omarchy-restart-shell` after editing QML. The service is `keepLoaded`, so `Service.qml` changes always need
  the restart. Editing `engine.py` only needs the engine restarted (kill its PID; the service restarts it).
- `qmllint -I "$OMARCHY_PATH/shell"` cannot import `qs.Commons`/`qs.Ui` (it looks for `qs/Ui`), so every type from them
  is unresolved and `Panel.qml` even shows as inheriting from itself. Link `$OMARCHY_PATH/shell` as `/tmp/qs-import/qs`
  and lint with `-I /tmp/qs-import` (README, Tests).
- A third-party widget gets `underFullscreen` only if it also declares `acceptsUnderFullscreen: true` (Bar.qml
  `injectProps`). This widget animates nothing in the bar, so it declares neither.
- `service.caseColor` is a string, so its `.r` is undefined; convert through a `color` property before mixing.
- Importing `engine.py` from the plugin folder writes `__pycache__`, which reloads the plugin and restarts the engine:
  run tests and one-off imports with `python3 -B`.
- A service property named `enabled` would shadow `Item.enabled`; the service exposes `paused` instead.

## Running the engine by hand
The engine exits when stdin closes, so hold a FIFO open:
```
D=$(mktemp -d) && mkfifo $D/in
setsid sh -c "exec sleep 3600 > $D/in" </dev/null >/dev/null 2>&1 &
setsid sh -c "exec python3 -u ~/.config/omarchy/plugins/caio.thermal-rgb/engine.py < $D/in > $D/out.log 2> $D/err.log" </dev/null &
echo '{"cmd":"reset"}' > $D/in     # USB-reset the board
tail -1 $D/out.log | jq .           # status
```
Stop it by its exact PID (`ps -eo pid,args`). Don't use `pkill -f`: it matches the calling shell.
Don't run it next to the plugin's engine: both would drive the LEDs.
