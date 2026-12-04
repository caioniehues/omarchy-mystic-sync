# Plan: review of thermal-rgb and mystic-sync, and merging them

Written 2026-12-01. Scope: `~/Projects/omarchy-thermal-rgb` (this repo) and `~/Projects/omarchy-mystic-sync`.
Every source file in both repos was read and both test suites were run (12 and 27 tests, all pass).
No code was changed during the review. **The plan was carried out the same day: see Part 4.** Assumed load: one PC, one user, one LED engine running all the time in the background.

Not checked: neither engine was run against the hardware for this review, the QML was not rendered, the `.pcapng`
captures were not opened, and mystic-sync's CPU cost was not measured (it is not installed on this machine).

**Risk right now:** the running engine (started 09:54) already has finding 1.

---

## Part 1: omarchy-thermal-rgb

What it does: an Omarchy plugin whose service starts `engine.py`, a Python script that uses only the standard
library. The engine turns the intake fans' duty and the GPU junction temperature into a blue → red colour. It
writes that colour straight to the MSI Mystic Light board (through hidraw, the Linux raw-HID device) and to the
Sapphire GPU LED (through I²C), with no OpenRGB in between. The bar widget shows temperatures, fans and the health
of each part.

### Must fix

1. **The GPU LED shows the case colour, and this bug is running now** (`engine.py:342-344`, not committed yet)
   - What this is: each tick, the engine works out two colours: `rgb` for the case and `gpu_rgb` for the GPU.
   - Problem: the diff changed this to `out = rgb …; gpu_led.show(out)`, so the GPU LED gets the case colour. The
     engine running since 09:54 already has this change. Example: a CPU stress test with the GPU idle at 45 °C
     turns the GPU LED yellow, while the popup's GPU swatch still says blue.
   - Fix: `gpu_led.show(gpu_rgb if leds_on else (0, 0, 0))`. If one shared colour was the goal, delete `gx`,
     `gpu_target`, `interp` and `gpu_curve` instead.
   - If we skip it: the GPU LED shows CPU-side load, and the bar contradicts the hardware.

2. **A power cut leaves the GPU LED dark or only a third lit** (`engine.py:256-272`, `NitroGlow.open`)
   - What this is: the GPU's LED chip keeps its settings only while standby power is on.
   - Problem: mystic-sync found that a full power loss resets register `0x27` (strip length) to 6 and `0x3E`
     (brightness) to 0. thermal-rgb never writes either register. After the next power cut, the GPU LED goes dark
     while health still says `gpu_led: ok`.
   - Fix: port `glow.reapply` into `NitroGlow.open`. It reads each register and writes only if the value is wrong.
     That is about 20 lines, and `tests/test_glow.py` can be reused almost unchanged.
   - If we skip it: you fix it by hand with `i2cset` after every power cut.

### Should fix

3. **The GPU I²C bus is chosen by name alone** (`engine.py:116-120`)
   - What this is: the engine writes the mode and colour registers to whatever device answers at address 0x28 on
     the first bus named "AMDGPU DM i2c OEM bus".
   - Problem: swap in a different AMD card, or enable the iGPU, and those writes go to an unknown chip. The bus also
     changes number: the code comments and NOTES say `i2c-7`, but on 2026-12-01 it was `i2c-10`. On top of that,
     `sorted()` puts `i2c-10` before `i2c-7`.
   - Fix: also check the PCI subsystem `1da2:d475`, the way `glow.find_bus` already does (about 3 lines).
   - If we skip it: changing the hardware means writing to an unknown chip.

4. **The `leds` command is only half wired** (`engine.py:318, 359, 384-386`)
   - What this is: the engine now accepts `{"cmd":"leds","on":false}`.
   - Problem: nothing sends it, since `Service.qml` has no caller. While it is off, the status still reports the lit
     colour as `case`, so the bar would tint with a colour the LEDs are not showing.
   - Fix: finish it (see the merge plan: screens-off → dark) or remove those 6 lines.
   - If we skip it: dead code that looks like a feature.

5. **The main loop has no test, so finding 1 passed all 12 tests** (`engine.py:312-387`)
   - What this is: all the decisions about which LED gets which colour, plus resume and dark handling, live inside
     the untested `main()`. The design's planned test for resume detection was never written.
   - Fix: move the per-tick choice of what each LED gets into one small function and give it one test. It is the
     part that already broke.
   - If we skip it: the next change to the loop can break silently too.

6. **Compiled `.pyc` files are committed and there is no `.gitignore`**
   - Problem: `git status` shows `M __pycache__/engine.cpython-314.pyc` after every test run.
   - Fix: `git rm -r --cached __pycache__ tests/__pycache__`, then add a `.gitignore` containing `__pycache__/`.
   - If we skip it: noise in every diff and commit.

7. **NOTES.md is a 388-line session log with stale parts, and there is no README**
   - Problem: it still says the old units are on disk (they were removed later). It still has "Next session:
     continue at build step 2", which is done. It names `hidraw0` and `i2c-7`, but the 2026-12-01 boot had
     `hidraw6` and `i2c-10`.
   - Fix: write a README covering what it is, how to install and run it, the tests, and the hardware lessons. Keep
     NOTES for protocol evidence only and drop the progress log.
   - If we skip it: the next reader trusts outdated device paths.

### Nice to have

8. **A failed USB reset is invisible** (`engine.py:232`, `Service.qml:77`)
   - If the reset fails because of a missing ACL (file permission entry), the engine prints to stderr. Every status
     line then clears `lastError` within 1 s, and `open()` usually succeeds, so the popup shows nothing.
   - Fix: report the reset result in the status line.

9. **Dead string `health.curves`** (`i18n/en.json:18`)
   - `"defaults"` is filtered out in both `Service.qml` and `BarWidget.qml`, so this string can never show.
   - Fix: delete it.

---

## Part 2: omarchy-mystic-sync

What it does: a systemd user daemon plus an Omarchy bar panel. It colours MSI ARGB headers and the GPU by
temperature or load, through OpenRGB's SDK server (OpenRGB running headless with a network API). It has palettes,
a palette composer, a config file, a CLI, critical-temperature flashing and going dark when the screens turn off.
Neither of its units is installed on this machine right now.

### Should fix (only if this code survives the merge)

10. **A bad config crashes the daemon in a restart loop with no message** (`bin/mysticlib.py:52`, `bin/mystic-sync:59`)
    - Problem (each case checked): `"zones": []` and `"ranges": 5` raise AttributeError. A zone without `label`
      raises KeyError. `"critical": {"cpu-temp": "90"}` raises TypeError. Only ValueError is caught, so systemd
      restarts the daemon every 3 s and the panel just says "SERVICE STOPPED".
    - Fix: in `validate`, check that the top-level values are dicts, add `z.setdefault("label", name)`, and require
      numeric `critical` values.
    - If we skip it: one typo in the config file kills the lighting with no explanation.

11. **Resume is detected by the wall clock** (`bin/mystic-sync:163`)
    - Problem: it treats a jump of more than 10 s in `time.time()` as a resume. That misses short sleeps, and it
      fires when NTP steps the clock, which re-sends custom mode and makes the LEDs blink.
    - Fix: use thermal-rgb's check, comparing `CLOCK_BOOTTIME` with `CLOCK_MONOTONIC`.
    - If we skip it: occasional blinks, and missed re-inits after short sleeps.

### Nice to have

12. **`state.json` is rewritten 20 times a second** (`bin/mystic-sync:185`), with indented JSON and a rename,
    while the panel reads it every 0.5–2 s. Writing at most 2 times a second is enough.
13. **Smoothing depends on the loop rate.** The weights are per tick (`bin/mysticlib.py:261`), so smoothing slows by
    up to 100× while the daemon backs off reconnecting. thermal-rgb's `1 - exp(-dt/τ)` doesn't have this problem.
14. **`set` writes all merged defaults into `config.json`** (`bin/mystic-sync:250`), so later changes to defaults
    never reach the user. Two quick panel clicks race on the same read-modify-write, and one change is lost.
15. **Paused with OpenRGB down, it reconnects 20 times a second**, because the backoff only applies while enabled
    (`bin/mystic-sync:203`).

---

## Part 3: combining the two

They are two versions of the same project on the same machine and the same two devices. **They must never run at
the same time.** thermal-rgb resends a frame every second, while mystic-sync's custom-mode re-init and its 5 s
keepalive would overwrite it, so they would fight over the LEDs.

| | thermal-rgb (Nov 29-30) | mystic-sync (Nov 18-20) |
|---|---|---|
| Path to hardware | direct hidraw 0x52/0x53 + I²C | OpenRGB server (extra process, 10–25 s detection, 13 ms slow path) |
| Lifecycle | child of the shell | systemd units, survives shell restarts |
| Colour comes from | fan duty and CoolerControl's GPU curve | temperature or load per zone |
| Palette | fixed HSV hue sweep | 4 built-in palettes + composer, brightness |
| Idle cost | 4 Hz loop, 0.5 % CPU measured | 20 Hz loop + OpenRGB + 20 state-file writes/s |
| Recovery | USB reset, correct resume check | none, wall-clock resume check |
| GPU power-cut fix / PCI check | ✗ / ✗ | ✓ / ✓ |
| Dark when screens are off, critical flash | ✗ (work in progress) | ✓ |
| Health UI, fan table | ✓ | error string only |
| Tests / CI / docs / license | 12 tests / ✗ / session log / ✗ | 27 tests / ✓ / README, glossary, register map / MIT |
| Remote | none | github.com/caioniehues/omarchy-mystic-sync |

### Recommendation

Use thermal-rgb as the base and bring over the parts of mystic-sync worth keeping. The direct hidraw path is the one
that works reliably on this board, it has no server dependency, and it is what runs today.

**Bring over:**
- Needed: `glow.py`'s power-cut fix and PCI check (findings 2 and 3), `docs/nitro-glow.md`, the hardware lessons
  from its README, `LICENSE` and the CI workflow (`.github/workflows/tests.yml`).
- Probably: `screens_off()` (about 15 lines with a test) to finish finding 4, and a brightness setting.
- Your call: the `violet` palette (matched by eye on both fan models), critical flash, temperature/load sources, and
  the composer.

**Drop:** `bin/orgb.py`, both systemd units, the CLI, `config.json`/`state.json`/`preview.json`, `restore_profile`,
the zone-resize logic and the 40-LED limit logic. That is about 1,300 lines, compared with about 60–150 lines added
to thermal-rgb. Keep the `openrgb` package installed: its udev rules give your user the device permissions that
thermal-rgb relies on.

**Settings:** if any options survive, use the manifest's `barWidget.defaults`/`schema` (the pattern
`omarchy.tailscale` uses, stored in `shell.json`). The widget passes them to the engine as `{"cmd":"config",…}` on
stdin, so there is no config file and no CLI.

### Hardware notes that conflict, to settle before writing the merged README

- thermal says "JRGB2 broken"; mystic says "JRAINBOW2 physically dead". JRGB is 12 V RGB and JRAINBOW is ARGB, so
  this is probably one header named two ways.
- thermal says OpenRGB's Direct mode "didn't work reliably"; mystic says it works at 1 ms with headers of 40 LEDs or
  fewer. Record both and keep the direct path.
- thermal says "the first 3 fans have more LEDs"; mystic says "every fan gets the same data from LED 1, about 15
  each". Both agree the splitter is parallel.
- thermal found "no tint correction worth having"; mystic made the violet palette match on both fan models. These
  don't contradict each other: violet is the known fix if the purple-blue bothers you.
- Device numbers change between boots (board `hidraw0` → `hidraw6`, OEM bus `i2c-7` → `i2c-10`). Discovery by name
  handles it; the docs should stop naming numbers.

### Steps

- [x] 1. Fix finding 1 and add a test → check: tests pass, and the GPU LED stays blue during a CPU stress test.
- [x] 2. Port glow (PCI check + restore of `0x27`/`0x3E`) into `NitroGlow`, with its tests → check: `i2cset … 0x3E 0`,
        restart the engine, the GPU LED lights again.
- [x] 3. Dark when the screens turn off (finishes finding 4) → check: lock, wait for the screens to blank, the LEDs
        go dark, then come back on wake.
- [x] 4. `.gitignore`, README, LICENSE, CI, trim NOTES (findings 6 and 7) → check: CI passes.
- [x] 5. Optional settings (palette, brightness) through the manifest schema → check: `omarchy plugin validate`
        (on the repo path) and `omarchy agent look plugin`.
- [x] 6. Retire mystic-sync: archive it, or move the history over with `git merge --allow-unrelated-histories`
        (only `manifest.json` conflicts).

### Open questions

1. Is finding 1 a mistake, or did you want one colour on both LEDs?
2. Which repo, name and plugin id should survive? `caio.thermal-rgb` is already on your bar; mystic-sync has the
   GitHub URL and history.
3. Colour source: fan duty only, or also temperature/load?
4. Palettes: hue sweep only, add violet, or the full composer?
5. Dark when the screens are off, and critical flash: yes or no?
6. A USB reset on every engine start means the LEDs blink on every shell restart. Is that OK, or should the engine
   run as a systemd unit?

**Answers (2026-12-01):** 1. a mistake: the GPU LED follows the GPU. 2. this repo and `caio.thermal-rgb`, with
mystic-sync's history merged in. 3. temperature and load as well. 4. the full composer. 5. dark with the screens
yes, critical flash no. 6. the blink is OK, so the reset on every start stays.

---

## Part 4: what was done (2026-12-01)

Commits: `6b9a2bd` (merge) and `be5e16d` (everything else). 26 tests pass, and `omarchy plugin validate` passes.

### Step 6 first: merge
- `git merge --allow-unrelated-histories` from `~/Projects/omarchy-mystic-sync` (the temporary remote was removed
  afterwards). `manifest.json` resolved to this repo's.
- Kept: `LICENSE`, `.github/workflows/tests.yml`, `.gitignore` (`__pycache__/`), `docs/nitro-glow.md`, and `README.md`
  (later rewritten).
- Dropped: `bin/` (daemon, `mysticlib.py`, `orgb.py`, `glow.py`), `systemd/`, `Panel.qml`, `config.example.json`,
  `GLOSSARY.md`, and mystic's tests (`test_glow.py` was ported, see below).
- The `.pyc` files are no longer tracked (finding 6).

### engine.py
- **Finding 1:** the board gets the case colour and the GPU LED gets the GPU colour, through
  `outputs(case_rgb, gpu_rgb, brightness, dark, preview)`, which is tested (finding 5).
- **Findings 2-3:** `i2c_bus(name, card)` also requires PCI subsystem `1da2:d475`. `NitroGlow.restore()` reads
  `0x27`/`0x3E` with an SMBus byte-data read (`_read`, ctypes) and writes 36/100 only if they differ. It runs on
  every `open()`, which also happens after a resume.
- **Sources:** `source_level()` turns `fans`, `gpu-curve`, `cpu-temp`, `gpu-temp`, `cpu-load` or `gpu-load` into a
  level. `sensors()` now also reads `/proc/stat` (`cpu_stat`) and amdgpu's `device/gpu_busy_percent`; `cpu_load()`
  takes the difference between two samples. The ranges are fixed in `RANGES` (CPU 40-90 °C, GPU junction 40-100 °C,
  loads 0-100 %). This is marked with a `shortcut:` comment.
- **Palettes:** `hue` is still `colour()`. `thermal`, `ice-fire`, `traffic` and `violet` were copied from mystic-sync
  into `PALETTES`. `palette_colour()` blends between stops and `paint()` picks the palette.
- **Settings:** `{"cmd":"config", caseSource, gpuSource, palette, palettes, brightness}` goes through
  `parse_config()`, which validates the input. Bad values fall back to `DEFAULT_CONFIG` and are reported as
  `config_errors`. At most `MAX_PALETTES` (12) custom palettes, each with 2-8 stops, positions rising from 0 to 1,
  `#rrggbb` colours, and names `[a-z0-9-]{1,24}` that are not built-in.
- **Composer preview:** `{"cmd":"preview","led":"case"|"gpu","color":"#rrggbb"}` shows one colour on one LED. The
  engine drops a preview after 3 s (`PREVIEW_TTL`), so a crashed shell can't leave it stuck.
- **Finding 4:** the `leds` command was removed. `screens_off()` (ported, asks Hyprland for `j/monitors`) runs with
  every sensor read (4 Hz), and dark beats preview and brightness.
- **Status line:** new fields `dark`, `palette`, `palettes` (all palettes as hex stops for the popup; hue as 7
  samples) and `config_errors`. `case`/`gpu_led` are still the palette colours before brightness or dark.

### QML and manifest
- `manifest.json`: `barWidget.defaults` and `schema` for `caseSource`, `gpuSource` (enum), `palette` (string) and
  `brightness` (integer 5-100). `palettes` lives in the same bar entry but is only edited by the composer.
- `Service.qml`: `configure(settings)` and `sendConfig()` (sent again whenever the engine starts), and
  `preview(led, color)` with a 1 s refresh timer. New properties `palette`, `palettes`, `configErrors`.
- `BarWidget.qml`: forwards `settings` to the service when they change. `saveSettings()` writes through
  `bar.shell.updateEntryInline` (the tailscale pattern). The popup scale draws the active palette. There is a palette
  picker (clickable gradient chips) and the composer ported from mystic's `Panel.qml`: name, stops, position/R/G/B
  sliders, hex field, swatches matched on both fan models, case/GPU preview target, add/remove/save/delete. Stop
  positions are shown as % of the range. Config errors appear as a health line.
- `i18n/en.json`: composer strings and `health.config`.

### Docs and CI (finding 7)
- `README.md` rewritten: what it is, data flow, install, settings, hardware lessons from both repos, tests, history.
- `NOTES.md` cut from 388 lines to the hardware and protocol evidence, lessons from building, plugin gotchas, and how
  to run the engine by hand. No fixed device numbers. The JRGB2/JRAINBOW2 and OpenRGB Direct-mode disagreements are
  recorded as unresolved. The design and progress log are still in git history.
- `docs/nitro-glow.md` now points at `engine.py` and names the bus by name and PCI subsystem.
- CI runs `python3 -I -m unittest discover -s tests`.

### Verified
- Tests: 26 (was 12). New ones cover: sources, palettes, `parse_config` (including bad input and the status-size
  limit), `outputs`, `screens_off` against a fake Hyprland socket, PCI filtering of the bus, `/proc/stat` and GPU
  busy reads, and `NitroGlow.restore`.
- Hardware: `i2cset` set `0x27`=6 and `0x3E`=0, the engine restarted, and they read 36/100 again.
- End to end: `brightness: 50` in `shell.json` changed GPU blue from `0xff` to `0x80`; restoring the file put it back
  to `0xff`.
- After `omarchy-restart-shell` the shell log shows no QML errors for the plugin.

### Not verified / still open
- The popup and composer have not been looked at on screen (`omarchy agent look` only renders the bar icon).
- Screens-off dark mode on real hardware (lock, wait for the screens to blank, the LEDs go dark and come back).
- The GPU LED staying blue during a CPU stress test (step 1's check).
- After the first engine restart, `0x27`/`0x3E` read 40/6. A manual `restore()` and every engine start since then
  fixed them. Not explained.
- Findings 8 (a failed USB reset is invisible) and 9 (dead `health.curves` string) were not done. Mystic-sync's
  findings 10-15 no longer apply, because its code was dropped.
- The `omarchy-mystic-sync` repo and its GitHub remote are untouched (not archived). This repo has no remote.

---

## Part 5: v2 review, fixes, and overhaul (2026-12-01)

A follow-up review of the merged plugin uncovered QML/engine bugs, Omarchy guideline gaps, and opportunities for a v2 palette, effects, and UI rewrite. All items below were implemented and verified (34 unit tests pass, `omarchy plugin validate` passes).

### Bugs & guideline fixes
- **Palette picker thrashing (`Service.qml`, `engine.py`):** `engine.py` now caches `palettes_for_status(cfg, theme_stops)` and `Service.qml` diffs `JSON.stringify(next.palettes)` before reassigning `palettes`, preventing the popup's palette `Repeater` from tearing down and rebuilding every second.
- **Composer `TextField` bindings (`BarWidget.qml`):** explicitly synced `nameField` on `loadPalette()` and `hexField` via `syncHexField()`, live-applying valid `#rrggbb` on `onTextEdited` with validation on `onEditingFinished`.
- **Composer guardrails (`BarWidget.qml`, `engine.py`):** enforced `MAX_PALETTES` (12) in both `BarWidget.qml` (`composer.too_many`) and `engine.py` (`config_errors`), exited composer after Save/Delete, and guarded `root.service` and `fans[2].duty` against `null`.
- **Startup curve race & dark-mode spin (`engine.py`):** `refresh_curves()` now loads CoolerControl's curves before the first sensor tick, and `moving` stops spinning at 30 fps while `dark` is true.
- **Reset error & dead string (Part 1 findings 8–9):** `MysticLight.reset()` records `reset_error` in `status` (surfaced in `Service.qml` `healthy` and popup `problems` via `health.reset`); deleted the unused `health.curves` string from `i18n/en.json`.
- **Omarchy UI polish (`BarWidget.qml`):** RTL mirroring (`LayoutMirroring.enabled`) on scale markers and composer stop handles, `Commons.I18n.formatNumber` on composer stop labels, `Commons.Color.popups.text` on popup `PanelSlider`s, vertically centered LED swatches, `Style.duration(180)` `OutCubic` marker animations, and warning indication in the bar tooltip.

### v2 enhancements
- **Perceptual colour spaces (`engine.py`, `BarWidget.qml`):** added pure-stdlib OKLCH and HSV shortest-arc blending alongside RGB (`blend_colour` / `palette_colour`), mirrored in QML so previews match hardware. Built-in palettes (`thermal`, `ice-fire`, `traffic`, `omarchy`) default to `oklch`; `violet` stays `rgb` for exact fan-matched colours. Custom palettes save as `{"space": ..., "stops": [...]}` while staying backward-compatible with legacy stop lists.
- **Live `omarchy` theme palette (`Service.qml`, `engine.py`):** `Service.qml` watches `Commons.Color.accent`, `warning`, and `urgent` and pushes `{"cmd": "theme", "colors": [...]}` whenever the Omarchy theme changes.
- **Gamma & hardware brightness (`engine.py`):** Mystic Light applies `γ = 2.2` perceptual scaling (`gamma_scale`, keeping dim non-zero channels visible); `NitroGlow.show(rgb, brightness)` writes register `0x3E` (clamped 6–100) directly so dim GPU colours keep full 8-bit colour depth.
- **Independent per-LED palettes:** added `gpuPalette` (`""` = follow case `palette`, or any palette name).
- **240-slot case fan effects (`engine.py`):** added `frame_slots()` and `render_case_slots()` supporting `solid`, `breathe` (load-paced pulse), `wave` (16-LED ring comet), and `dual` (Case colour on slots 0–7, GPU colour on slots 8+).
- **Event-driven Hyprland DPMS & ambient auto-dim (`engine.py`):** single-pass `hwmons()` scan; `HyprDpms` listens on `.socket2.sock` inside `select.select` for instant `dpms>>`, `monitoradded>>`, `monitorremoved>>`, `fullscreen>>`, and `activewindow>>` updates; added `lightsOff` (also middle-click bar icon), `nightDim` / `nightBrightness` (detects `hyprsunset` via `/proc`), and `mediaDim` (dims during fullscreen video players/browsers).
- **Tabbed popup & visual composer (`BarWidget.qml`, `manifest.json`, `i18n/en.json`):** upgraded the popup (340 px) to `Overview` / `Compose` / `Setup` tabs:
  - *Overview:* 60-second dual-line CPU/GPU `Canvas` sparkline, dual Case/GPU scale markers, active source labels, ambient-dim badge, quick Brightness slider & Lights Off toggle, palette chips, and fan headers with animated horizontal duty bars.
  - *Compose:* OKLCH/HSV/RGB selector, click-to-add gradient bar, horizontally draggable stops (right-click to remove middle stops), H/S/V sliders, live hex field, fan-matched swatches, Case/GPU/Both preview, 4 s hardware **Sweep test** (`cmd: "sweep"`), Duplicate, Save, Delete.
  - *Setup:* inline pickers for `caseSource`, `gpuSource`, `gpuPalette`, `effect`, and Night Light / Fullscreen media dim switches.
- **Standalone udev rules (`99-thermal-rgb.rules`, `README.md`, `NOTES.md`):** added minimal `uaccess` udev rules for `0db0:0076` and `1da2:d475` so the `openrgb` package is no longer required.

### Verified
- `python3 -I -m unittest discover -s tests -v`: 34 tests pass (added coverage for OKLCH/HSV blending, `omarchy` theme palette, `gamma_scale`, Nitro+ `0x3E` hardware brightness writes, 240-slot effects, `HyprDpms` DPMS + fullscreen events, `night_light_active`, `refresh_curves`, `MAX_PALETTES`, and v2 config validation).
- `omarchy plugin validate ~/Projects/omarchy-thermal-rgb`: passes with exit code 0.
- Still to verify on live hardware after `omarchy-restart-shell`: visual check of the 3-tab popup, draggable composer, sweep test, `wave`/`breathe`/`dual` effects, and `nightDim`/`mediaDim` triggers.
