# Hardware and protocol notes

Evidence behind `engine.py`. Device numbers (`hidraw*`, `i2c-*`, USB bus/dev) change between boots;
the engine finds every device by name, so read any number below as an example.

Machine: MSI B650 GAMING PLUS WIFI (MS-7E26), Ryzen 5 7600X, Sapphire RX 7800 XT Nitro+.

## Fans (working)
- Driver: `nct6687d-dkms-git` (AUR); `nct6683` blacklisted in `/etc/modprobe.d/nct6683_blacklist.conf`,
  loaded via `/etc/modules-load.d/nct6687.conf`. Old `/etc/modules-load.d/nct6683.conf.disabled`.
- Headers: fan1 CPU, fan2 Pump (both = air-cooler fans), fan3 System #1 (6 intake on splitter),
  fan4-6 System #2-4 (exhaust).
- CoolerControl 5.1.1 (`coolercontrold`, API 127.0.0.1:11987, login CCAdmin / default password, change it).
  The panel writes through the API with a write-access token (`~/.config/caio.thermal-rgb/coolercontrol-token`).
  - Base setup (what Restore returns to): CoolerControl's generated **Performance** set. fan1, fan2 → "CPU Cooler
    (Performance)", Tctl `[30,40] [50,70] [65,100]`; fan3 → "Case Airflow (Performance)", Mix Max of a Tctl and a
    GPU-junction part, both `[40,40] [60,80] [72,100]`; fan4-6 → "Case Exhaust (Performance)", that minus 15 %.
    Function "Auto Fan (Performance)": deviance 1 °C, response 1 s, only downward.
  - Generated presets come from `resources/auto_profiles.toml` in the daemon (tag 5.1.1); Silent smooths the CPU
    cooler through an `Auto EMA temp1 8s` custom sensor.
  - Older profiles `p_cpu_cooler`, `p_case_cpu`, `p_case_gpu`, `p_intake` and function `fn_smooth` still exist but
    drive no header.
- Stress test (all-core, on the older `p_*` curves): Tctl levels off at 87-88 °C, cooler 90 %, case 72 %.

### State left at the end of the 2026-12-04 session
- Active Mode **Thermal RGB · CPU Silent · Case Silent** (chosen in the panel). Also kept: Mode "CPU Silent · Case
  Performance".
- CPU smoothing was set to 4 s by mistake, then back to the preset's 8 s; the unused `Auto EMA temp1 4s` sensor
  remains.
- `~/.local/state/caio.thermal-rgb/cc-snapshot.json` exists: Restore (`r` in the wide view) returns to the
  Performance base and deletes the 5 profiles, 1 function, 3 sensors and 2 Modes made since.

## RGB hardware
- GPU: Sapphire Nitro Glow V3 chip over i2c (`i2c-dev` loaded at boot); register map in `docs/nitro-glow.md`.
- Board: Mystic Light USB 0db0:0076, 185-byte protocol, `/dev/hidraw*` (user-writable through `99-thermal-rgb.rules` or OpenRGB's udev rules).
- The 6 intake fans are **addressable (ARGB) fans on a splitter**: every fan gets the same LED stream.
  Fans 1–3 have 10–12 LEDs, fans 4–6 have 8–9: LEDs 1–7 green / 8+ blue split every fan, 2026-12-04 (the old
  bisection, "the last 3 didn't show slots >8", was wrong).
  They're two LED types, so the same colour looks slightly different (the "purple-ish blue").
  On a splitter you can't correct one model separately. One of the board's second headers is dead
  (logged here as "JRGB2" and in mystic-sync as "JRAINBOW2"; probably the same header, not re-checked).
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
- The controller **wedged** after heavy experimental traffic: it stopped redrawing even valid writes.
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
  runs `rm -rf` on a folder with `.git`, and this checkout has no remote.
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
echo '{"cmd":"reset"}' > $D/in     # USB-reset the controller
tail -1 $D/out.log | jq .           # status
```
Stop it by its exact PID (`ps -eo pid,args`). Don't use `pkill -f`: it matches the calling shell.
Don't run it next to the plugin's engine: both would drive the LEDs.
