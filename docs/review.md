# Thermal RGB review

Reviewed 2026-12-04 at `3c7a3c9` (clean tree). Goal: **simplify and cut code**, through five lenses: bugs, hardware
and fan safety, performance, UX, and code quality. Live writes were allowed. Every source file was read in full:
`engine.py`, `Service.qml`, `Panel.qml`, `Curve.js`, `manifest.json`, `i18n/en.json`, plus the docs. The tests were
listed by name, not read line by line.

Each finding says how it was checked: **live** (run against this machine), **offline** (a script against the live
config, `/tmp/trgb_verify.py`), **source** (read only) or **unverified**.

## 1. Decide first: what to cut

Your settings (`shell.json`) are: `caseSource: cpu-temp`, `effect: solid`, `palette: thermal`, `presetPalette: false`,
no `nightDim`/`mediaDim`, `headers: {JRAINBOW1: case}`. Several features are therefore off, or do nothing on this
hardware. Each one you cut also deletes its UI, settings, strings, README rows and tests.

| # | Feature | Used now? | What it costs (≈ lines) | Note |
|---|---|---|---|---|
| C1 | Header routing (`headers`, Setup → HEADERS) | No visible effect | engine ~30, Panel ~45, tests ~20 | Only JRAINBOW1 has LEDs (`engine.py:74-78`, NOTES slot layout). Routing it to `gpu`/`off` is the same as picking the GPU's source or `off` as the case source. |
| C2 | Hold a speed | No | engine ~30, Panel ~40, tests ~25 | Riskiest feature in the plugin (H2). Identify and CoolerControl's own UI cover the same need. |
| C3 | Sources `exhaust-fans`, `max-fans` (maybe `cpu-fans`, `gpu-curve`) | No | engine ~20, Panel ~10 | Exhaust is intake − 15 % over a range shifted by 15, so `exhaust-fans` lights the same as intake once M2 is fixed. 12 sources → 8 shrinks both 12-button grids in Setup. |
| C4 | Effects `breathe`, `wave`, `dual` | No (`solid`) | engine ~25 (`engine.py:1160-1181`) plus the 30 fps animation path, Panel ~15 | `dual` also needs a second frame render when routed. |
| C5 | Palette per preset | Off | Panel ~25 (`Panel.qml:298-315`) | |
| C6 | Off during fullscreen media | Off | engine ~35, Panel ~20 | It also queries Hyprland on every focus change, even when off (L4). |
| C7 | Dim with Night Light | Off | engine ~15, Panel ~40 | |
| C8 | LED preview while dragging a curve or pressure | Niche | engine ~35 (`draft_level`, `cc_preview`), Panel ~15, tests ~12 | |
| C9 | `.github/workflows/tests.yml` | Never runs | 11 | This checkout has no remote (`NOTES.md:132`). |

Cutting C1, C2 and C4–C8 removes about 450 lines before the refactors in section 3.

## 2. Findings, ranked

### High

**H1. One unexpected exception permanently stops all CoolerControl actions.** *Offline.*
`CoolerControl.work_one` catches only `CCError, ValueError, TypeError, KeyError, OSError` (`engine.py:565`). Two kinds
of error get past it and end the worker thread:

- `StopIteration` from the `next(...)` calls in `board()` (`engine.py:626`) and `_preset` (`engine.py:725-726`).
- `http.client.HTTPException` (`BadStatusLine`, `IncompleteRead`), which is not an `OSError`.

Both were reproduced against `work_one`. Once the thread is gone, Apply, Identify, Hold, Release, Restore and token
changes are queued with nothing to run them. `busy` falls back to false, so the buttons stay enabled and do nothing.
The traceback reaches `Service.lastError` (`Service.qml:130`), but the panel shows that only while the engine is down,
so the failure is invisible. A Release queued after the crash never runs.
*Fix:* catch `Exception` in `work_one`, because it is the worker's boundary, and add a test. About 5 minutes.

**H2. A held fan is nearly invisible and has no limit.** *Live (hold exhaust at 60 %, then release).*
While a role is held, the status line gives its fans `profile: ""`, `target: null` and no curves, and
`roles.exhaust.profile` is `""`. So:

- The wide view's card shows no curve and no "held" label.
- The bar icon and tooltip do not change.
- The hold shows in one place only: Setup → FAN TUNING → HOLD, and only while that role is the selected one
  (`Panel.qml:2620-2645`).

Hold sends without asking first, unlike every other CoolerControl write (`Panel.qml:2634-2640`). Nothing checks the
temperature, so the CPU cooler can sit at 20 % under full load (`engine.py:756-768`). It lasts across engine restarts
(README). It probably survives a reboot too, since CoolerControl keeps device settings in `config.toml` (unverified).
*Fix:* cut it (C2, recommended for this review's goal). If you keep it: show "Held at n %" on the card and in the
tooltip, ask before holding, and refuse holds below the curve's current target for `cpu`. About 30 minutes.

### Medium

**M1. Identify, Hold and Release clear CoolerControl's active Mode and never bring it back.** *Live.*
`current_active_mode` in `/etc/coolercontrol/modes.json` went from `Thermal RGB · CPU Silent · Case Silent` to `null`
after an Identify, after a Hold, and again after the Release. The fans returned to the right curves (`config.toml` was
byte-identical afterwards), but then:

- FAN PRESETS reads "NO MODE".
- Palette per preset stops following.
- The next Apply no longer saves into the Mode, because `change()` saves only into a Mode that is active
  (`engine.py:661`, end of `change`).

Only `change()` handles the Mode. `_identify`/`_recover` (`engine.py:811-836`) and `_hold`/`_release`
(`engine.py:756-781`) skip it.
*Fix:* read `GET /modes-active` before the write, and send `POST /modes-active/{uid}` after recovering or releasing;
for Hold, keep the uid in `hold.json`. About 20 minutes with tests.

**M2. The `fans` and `gpu-curve` sources can't reach the top of the palette under Silent.** *Offline, against the live
config.* These two sources map duty from the intake floor to 100 % (`level()`, `engine.py:919`; used at `:195`, `:206`).
The Silent intake curve tops out at 70 %, so the highest level is (70 − 20) / 80 = 0.625. You don't set `gpuSource`,
so your GPU LED runs on the default `gpu-curve` with `thermal`: the hottest colour it can show is `#b5e900`
(yellow-green), never red. `cpu-fans` and `exhaust-fans` already span their own curve's range (`chain_range`,
`engine.py:198-203`), so the code has two rules for the same idea.
*Fix (a simplification too):* map every fan source over its role's `chain_range`. That deletes `level()`, the
separate `floor`, and `DEFAULT_FLOOR`/`DEFAULT_GPU_CURVE` (S5). Update the `composer.note.duty` string and the
GLOSSARY "Range" entry to match. About 45 minutes with tests.

**M3. Restore goes back to the first edit ever, and the dialog doesn't say so.** *Source and NOTES.*
The snapshot is written once and never replaced (`engine.py:745-755`). Restore today returns to the Performance base and
deletes 5 profiles, 1 function, 3 sensors and **both Thermal RGB Modes, including the active one** (`NOTES.md:30-31`).
The dialog says only "Put every curve and fan back as they were before the first edit…" (`i18n/en.json:52`).
*Fix:* give the date (the snapshot file's mtime) and the counts in the dialog. Add "Keep current" (delete the snapshot)
only if you want it. About 20 minutes.

**M4. The whole panel is built at shell start and updates every second while closed.** *Source; cost not measured.*
The content is declared as direct children of `KeyboardPanel` (`Panel.qml:1243-1255`), so all three tabs, seven fan
cards with their canvases, and the swatch grids are built eagerly. Their bindings then re-run on every status line.
Omarchy's own panels pass `content: PanelKeyCatcher { … }` instead, which builds the tree on first open
(`$OMARCHY_PATH/shell/Ui/KeyboardPanel.qml:100-112`).
*Fix:* move to `content:`. The root code that reaches `scrollArea`, `keyCatcher`, `sparkline`, `nameField`, `hexField`
and `confirmDialog` has to go through `panel.loadedContent`. 1–2 hours.

### Low

- **L1. The Overview fan list rebuilds every second.** Its Repeater runs over `service.fans`, which is a new array each
  second (`Panel.qml:1725`), so its six rows are destroyed and rebuilt, and their `Behavior on width` never animates.
  Repeat over labels, as the cards already do (`cardKeys`). *Source.*
- **L2. Data that rarely changes is sent every second.** Palettes, roles, each fan's curves and the 60 s history all go
  out on every status line (about 5.3 KB per second now; about 7.4 KB with 12 custom palettes). `readStatus`
  re-stringifies the palettes each second just to detect a change. The 16 KB drop (`Service.qml:153`) protects
  nothing, because SplitParser has already buffered the line, and if it ever fires the panel freezes silently.
  Delete the check. *Offline estimate.*
- **L3. Repeated I/O in the engine loop.** CoolerControl's `config.toml` is parsed three times per change
  (`load_curves:895`, `load_chains:383`, `load_roles:363`, and `role_settings` runs `resolve_chains` once more).
  `modes.json` is parsed every second (`:1730`), hwmon is re-globbed 4 times a second (`sensors`, `hwmons:146`), and
  every `/proc/*/comm` is read every 5 s (`:1719`). Measured: the engine uses 1.1 % of one core over 10 s (cpu-temp,
  solid). That is cheap, so treat this as cleanup (S5), not a performance fix. *Live.*
- **L4. Hyprland is queried on every focus change, even with media dim off.** Each `activewindow>>` event triggers a
  blocking `j/activewindow` request (timeout up to 0.5 s) on the LED loop (`engine.py:1310-1311`). Gate it on
  `mediaDim`, or cut C6. The `MEDIA_CLASSES` substring match (`:91`) also catches any class containing "zen".
  *Source.*
- **L5. A failed Identify recovery has no retry.** If the PUT in `_recover` fails (for example, CoolerControl is
  restarting), the fan runs flat out until the next engine start. Re-submit `recover` on the 60 s CoolerControl timer
  while `identify.json` exists. *Source. Recovery after a SIGTERM mid-Identify was checked live and works.*
- **L6. A QML warning on every load.** `visible: root.cc.hold && …` (`Panel.qml:2642`) assigns `undefined` to a bool
  when `cc` is the fallback object without `hold` (`Panel.qml:120`). `omarchy agent look plugin` reports it. It goes
  away with C2; otherwise add `hold: {}` to the fallback. *Live.*
- **L7. Header problems in the panel.** The hero meta is cut to "CPU 49° 5 % · GPU …", so the GPU numbers never show,
  and TEMPERATURE repeats both temperatures anyway. The pause switch beside "Fans" has no label. Drop the loads from
  the meta, or drop the meta. *Live capture.*
- **L8. Setup mixes lighting and fan control.** It has about 13 sections in one scroll. Fan control (presets, tuning,
  hold, token) sits in Setup, but curve editing sits in the Fans view. Moving FAN PRESETS, FAN TUNING and
  COOLERCONTROL to the Fans view would leave Setup for lighting only. *Source.*
- **L9. Pause beats screens-off. Is that intended?** While paused, turning the screens off leaves the board running
  its rainbow (`resting = paused or …`, `engine.py:1753`). The screensaver hand-off does respect dark. *Source.*

## 3. Simplifications that keep behaviour

| # | Change | ≈ Lines saved | Where |
|---|---|---|---|
| S1 | A local `PlainText` component that sets `textFormat`, font family, colour and size: 52 `Text` blocks repeat those four lines. The Omarchy plugin skill recommends this. | 150–200 | `Panel.qml` throughout |
| S2 | Use the existing `ToggleRow` for Night Light and media dim | 40 | `Panel.qml:2422-2479`, `ToggleRow` at `:727` |
| S3 | One inline component for the three H/S/V slider rows | 50 | `Panel.qml:2023-2103` |
| S4 | Move the colour maths to `Colour.js` with a Node test checking it against `engine.py`, like `Curve.js`. It moves rather than cuts code, but ends the silent drift risk. | (82 moved) | `Panel.qml:362-444` |
| S5 | One CoolerControl loader: parse `config.toml` once, derive chains, roles and the intake curve from it. Delete `load_curves`, `load_chains`, `load_roles` and `refresh_curves`. With M2, also delete `DEFAULT_FLOOR`/`DEFAULT_GPU_CURVE` (`:61-62`): it is the 2026-11-29 curve no profile uses, and "defaults" counts as healthy (`Service.qml:66`), so an unreadable config makes the LEDs follow an invented curve without warning. | 40 | `engine.py` |
| S6 | `plan_reaches` is `bool(_reach(profiles, uid) & wanted)` | 6 | `engine.py:860`, `:524` |
| S7 | `outputs()` returns a case colour that is thrown away (`_, glow_rgb = …`); keep only the GPU half | 8 | `engine.py:1147`, `:1775` |
| S8 | Make `hue` a plain stop palette. Today the LEDs use smoothstep HSV (`colour()`), while the panel draws it from 7 linear stops, so the preview is slightly off. | 8 | `engine.py:924`, `:1011`, `:1127` |
| S9 | One helper for the Hyprland socket path (written twice) | 5 | `engine.py:1196`, `:1275` |
| S10 | Lists kept in sync by hand across four files (sources, palettes, resting looks, max 12 palettes, defaults). The manifest has already drifted (see section 4). Have the engine publish them once, or delete the copies that cutting makes unused. | 20+ | `Panel.qml:78-86`, `Service.qml`, `manifest.json` |

## 4. Docs that disagree with the code

1. `README.md:28` says stopping the engine leaves the resting look. `NOTES.md:75` says a shell restart does not run
   the engine's exit cleanup. The LEDs could not be observed in this review, so it is unverified which one holds today.
2. `manifest.json:35-36` lists 9 sources for `caseSource`/`gpuSource`; the engine accepts 12 (`cpu-fans`,
   `exhaust-fans` and `max-fans` are missing), so the settings form can't show values the panel saves.
3. README → Tests runs `qmllint`. On this machine it is only at `/usr/lib/qt6/bin/qmllint`, so the command as written
   fails with "command not found".
4. The README settings table leaves out `presetPalette`, `presetPalettes` and `expanded`, which the panel writes to
   `shell.json`.

## 5. What was checked

| Check | Result |
|---|---|
| `python3 -B -I -m unittest discover -s tests` | 93 tests, OK |
| `node tests/js/curve.test.js` | 9 passed |
| `omarchy plugin validate "$PWD"` | exit 0 |
| `/usr/lib/qt6/bin/qmllint -I /tmp/qs-import Panel.qml Service.qml` | 133 warnings, all QObject member typing, as the README says |
| `omarchy agent look plugin "$PWD"` | 1 QML error (L6) |
| Live Identify on fan4 | 100 % for 4 s, curve restored, Mode cleared (M1) |
| Live Identify on fan4, SIGTERM 1.5 s in | Service restarted the engine, `recover` restored the curve |
| Live Hold exhaust 60 %, then Release | Worked; card data blank while held (H2); Mode cleared (M1) |
| Engine CPU, 10 s sample | 1.1 % of one core |

Not verified: the LEDs' look after a SIGTERM or a shell restart (not observable from here); the Compose, Setup and Fans
views as rendered (no IPC to switch tabs; only Overview was captured); multi-monitor; the shell's CPU cost attributable
to the plugin.

### Side effects of the live checks

During the checks, fan4 ran at 100 % twice for about 4 s and the exhaust fans were held at 60 % for about 4 s. The Mode
`Thermal RGB · CPU Silent · Case Silent` was re-activated afterwards. `config.toml` is byte-identical to before.
`modes.json` differs only in CoolerControl's own `previous_active_mode` (now `null`). The snapshot was not touched,
and Restore was not run.
