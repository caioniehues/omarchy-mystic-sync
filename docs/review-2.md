# Thermal RGB review 2

Reviewed 2026-12-04 at `41470e5` (clean tree), after the 11 phases of `docs/improvements.md`. Every source file was
read in full: `engine.py`, the 13 QML files, `Colour.js`, `Curve.js`, `History.js`, `manifest.json`, `i18n/en.json`,
the README and the CI workflow. The tests were listed by name, and the CoolerControl ones were read.
Ids continue from `docs/review.md`: B for bugs, D for doc drift, S and L as before.

How each finding was checked: **repro** (a script that shows the failure, `/tmp/trgb_repro.py`), **source** (read
only), **live** (against this machine) or **upstream** (another project's source).

## 1. Bugs

**B1. An Identify can strand a fan at 100 %.** *Repro.*
`_identify` (`engine.py:870`) writes `identify.json` without checking for one already there. That file is how a
failed hand-back is retried: `_recover` keeps it when the PUT fails, and the engine resubmits `recover` every 60 s.
If you identify a second fan inside that minute, its record replaces the first one. The first fan stays on manual
100 % with nothing left to retry it. In the repro, fan4's record is pending and fan5 is identified: fan4 stays at
`manual 100` and `identify.json` is gone.
A preset switch or an Apply in the same window has a second problem: the later retry PUTs the old profile back and
activates the old Mode, so it undoes the switch.
*Fix:* the worker finishes any pending hand-back before every job that writes. If that fails, the job fails too and
says why.

**B2. Deleting a palette leaves scenes and presets naming it.** *Repro (engine side), source (panel).*
`deletePalette` (`Panel.qml:542`) moves `palette` and `gpuPalette` off the deleted name but leaves `scenes` and
`presetPalettes` alone:

- `parse_config` drops a scene whose palette is unknown, with the warning `scene 'work' ignored`. The engine's
  scene list feeds the chips, so the chip disappears and the Delete button never shows. The warning stays in
  Overview until `shell.json` is edited by hand.
- With "Palette per preset" on, switching to a Mode that remembered the palette saves `palette: <deleted>`, and
  `unknown palette` shows from then on.

*Fix:* in the same edit, a scene's `palette` becomes `hue` and its `gpuPalette` becomes `""`, and
`presetPalettes` entries naming the palette go. That is the same rule `deletePalette` already uses for the two
settings.

**B3. Disabling or reloading the plugin freezes the LEDs on their last colour.** *Upstream, live (NOTES).*
Quickshell's `Process::~Process()` calls `QProcess::kill()`, which sends SIGKILL
([process.cpp](https://raw.githubusercontent.com/quickshell-mirror/quickshell/master/src/io/process.cpp)). Only
`running = false` sends SIGTERM. A plugin disable, a plugin reload or an orderly shell exit destroys the service's
`Process`, so `main()`'s `finally` (the resting look) never runs. `NOTES.md:76` saw this: no resting report on a
shell restart. The cleanup does run on SIGTERM and on stdin EOF (Quickshell dying without destructors).
*Decision (2026-12-04):* docs only. The README stops saying stopping always hands back, and Remove runs `pause`
first, so the board is already on its own effect when the kill comes. A code fix (an EOF wrapper plus a start lock)
would flash the resting look for 1–2 s on every reload and restart.

**B4. The composer's H and S sliders snap back on black and grey stops.** *Source.*
`cHsv` (`Panel.qml:443`) is re-derived from the stop's hex after every move. At V = 0 every H and S gives `#000000`,
which reads back as H 0, S 0, so both sliders jump back. At S = 0 the hue is lost the same way. Small moves at low S
or V also jitter, because each one is rounded to 8-bit RGB first.
*Fix:* keep the sliders' own H, S and V for the selected stop. Re-derive them only when the colour changes another
way: picking a stop, the hex field or a swatch.

**B5. "At most 12 custom palettes" is hardcoded.** *Source.* `composer.too_many` (`i18n/en.json:220`) states the
number, while the check uses the engine's `lists.max_palettes`. Its scenes twin already takes `%1`.

## 2. Docs that disagree with the code

- **D1.** `README.md:23` says stopping the engine leaves the resting look, and Remove (`README.md:177`) says the
  same. That holds for SIGTERM and EOF only (B3).
- **D2.** Stale comments: `SetupTab.qml:9` gives Setup fan control (it moved in phase 7); `OverviewTab.qml:11` says
  "the last minute" (1 min, 10 min and 1 h since phase 6); `Panel.qml:257` heads the fan state "Setup's FANS";
  `Panel.qml:454` lists `exhaust-fans` (cut in phase 3); `engine.py:59` heads `STALL_DUTY` with "Fallbacks … (the
  points of 2026-11-29)", which went with `DEFAULT_FLOOR` in phase 2.
- **D3.** The README diagram's stdin list (`README.md:104`) stops at `alert_test`. It leaves out the eleven `cc_*`
  commands the panel sends.

## 3. Simplifications that keep behaviour

| # | Change | Where | Tests |
|---|---|---|---|
| S6 | `plan_reaches` is `bool(_reach(profiles, uid) & wanted)` (from review 1, not picked then) | `engine.py:943` | none touch it |
| S9 | One helper for the Hyprland socket paths, written twice (from review 1) | `engine.py:1277`, `:1351` | unchanged |
| S7 | `outputs()` computes a case colour `run()` throws away (`_, glow_rgb`, `engine.py:1831`); keep the GPU half (from review 1) | `engine.py:1243` | `Outputs` asserts change |
| S11 | `frame()` and `MysticLight.show()` have no caller in the engine, only in tests | `engine.py:1451`, `:1565` | their tests go |
| S12 | `modes.json` is parsed twice a second, by `active_mode` (`:1798`) and `mode_list` (`:1886`): one read gives both | `engine.py:396`, `:414` | two tests merge |

S7, S11 and S12 change existing test assertions. The user approved that on 2026-12-04.

## 4. Low

- **L1 (from review 1, not picked then).** The Overview fan rows repeat over `service.fans`, a new array every
  second (`OverviewTab.qml:370`). All six rows are rebuilt each second, so their `Behavior on width` never runs.
  The wide view's cards already repeat over labels (`cardKeys`).
- **L7 (from review 1, still open).** The header meta is cut off before the GPU numbers, and the pause switch has
  no label.
- **L10. Stalls are judged from the curve's lowest duty, 5 % for the exhaust under Silent.** A fan that stops below
  some PWM would flash the LEDs red and send a critical notification. These fans run at 731 rpm at 5 %
  (`omarchy-shell caio.thermal-rgb status`, live), so it doesn't fire here. Left as it is.
- **L11. Forced status lines count as seconds.** `config`, `theme`, `cc_plan`, `reset` and `alert_test` each send an
  extra status line, and every line counts as one second toward a stall (3), a CPU alert (10) and a history point.
  It would take several setting changes during a real 0-rpm reading to matter. Left as it is.
- **L12. A game Mode deleted by Restore.** `gameMode` keeps the uid: no GAME MODE button is selected, and the next
  game reports "the game mode's Mode is gone". Left as it is; the error says what to do.

## 5. What holds up

- Every text goes through `PlainText` or an Omarchy component that sets `Text.PlainText` (`Button`, `ConfirmDialog`,
  `PanelHero`, `PanelToolTip`, checked in `$OMARCHY_PATH/shell/Ui`), so Mode, profile and palette names can't
  render markup.
- Processes run from argv lists (`execArgv`, `Process.command`), never through a shell string. The token file is
  opened with `O_NOFOLLOW` and mode 600, and a symlinked folder is refused.
- Inputs are bounded: stdin lines at 16 KB, Hyprland events at 4 KB, histories at 60 points, palettes at 12,
  scenes at 8. `parse_config` replaces every bad value with its default and reports it.
- On a second monitor, `Commons.ShellIpc` gives one bar copy the IPC target.
- The CoolerControl worker catches everything at its boundary (H1, fixed in phase 1).

## 6. What was checked

| Check | Result |
|---|---|
| `python3 -B -I -m unittest discover -s tests` | 112 tests, OK |
| `node tests/js/{curve,colour,history}.test.js` | 9, 9, 7 passed |
| `omarchy plugin validate "$PWD"` | exit 0 |
| `/usr/lib/qt6/bin/qmllint -I /tmp/qs-import *.qml` | only "not found on type QObject" warnings |
| `omarchy agent look plugin "$PWD"` | no QML errors |
| `ruff check` | 17 findings, all present before this review |
| `/tmp/trgb_repro.py` | B1: fan4 left at `manual 100`, `identify.json` gone; B2: `scene 'work' ignored` |

Not verified: the gauge by eye on the fans (still open from phase 9); multi-monitor; the shell's CPU cost
attributable to the plugin. No test exercises the `run()` loop as a whole: the stdin commands, the automatic
release of holds and the game-mode wiring.
