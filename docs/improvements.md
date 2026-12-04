# Improvements: plan

Status: approved 2026-12-04, at `3c7a3c9`. Built from the interview on the same day and from
`docs/review.md` (finding ids such as H1, M2, C4, S5 refer to it). Evidence labels: [D] checked directly ·
[I] inferred · [U] unverified.

## Decisions (interview, 2026-12-04)

| Topic | Choice |
| --- | --- |
| Way of working | This plan first, then one phase at a time, each with tests, docs and a commit |
| Bugs fixed | H1, M1, M2, M3, plus L4, L5, L6 and the docs drift (review §4) |
| Hold a speed | Kept and made safe (H2) |
| Cut | C1 header routing · C3 sources `exhaust-fans`, `max-fans` · C4 effects `breathe`, `wave`, `dual` · C6 media off · C7 Night Light dim |
| Kept | C2 Hold · C5 palette per preset · C8 drag preview · C9 CI workflow |
| Paused and screens off | The LEDs go dark (L9) |
| Alerts | Desktop notification, and the LEDs flash red (over paused and dark), on a stall or critical temperature; fixed thresholds |
| New features | Gauge effect · lighting scenes · game mode · longer history · fan control moved to the Fans view (L8) |
| Code health | Split `Panel.qml` into files · build the panel on first open (M4) · S1–S3 · `Colour.js` (S4) · one CoolerControl loader, one list source, a smaller status line (S5, S10, L2) |
| Live writes while verifying | LEDs and CoolerControl both allowed; the state is put back afterwards and `config.toml` compared byte for byte |
| Git | Commit `docs/review.md` and this plan first, then one commit per phase |
| Gauge (plan review) | Fills over LEDs 1–8, so every fan shows the full range; LEDs 9–12 of fans 1–3 stay in the level colour; unlit LEDs off |
| CPU alert (plan review) | 95 °C held for 10 s |
| Hold safety (plan review) | Refuse below the CPU curve's current duty, and release any hold when an alert fires |
| Game mode (plan review) | While any window tagged `game` is open; back 30 s after the last one closes |
| Alert notifications (plan review) | Critical when it starts, low urgency when it clears |
| Scenes (plan review) | Chips on Overview, under the palette |

Not picked, left as they are: L1 (the Overview fan list rebuilt each second), L3 beyond what S5 removes, and L7 (header
meta cut short).

## Facts this plan rests on

- [D] The amdgpu hwmon reports its own limits: junction `temp2_crit` 110 °C, `temp2_emergency` 115 °C, edge
  `temp1_crit` 100 °C. k10temp reports no limit. AMD lists 95 °C as the 7600X's Tjmax
  ([amd.com, Ryzen 5 7600X](https://www.amd.com/en/products/processors/desktops/ryzen/7000-series/amd-ryzen-5-7600x.html)),
  and Zen 4 boosts until it reaches it [I], so 95 °C under a long all-core
  load is the cooler at its limit, not a fault.
- [D] Omarchy tags every game window `game` (`$OMARCHY_PATH/default/hypr/apps/games.lua`: content type `game`,
  class `steam_app_<id>`, `steam_proton`). `hyprctl activewindow -j` lists tags with a `*` suffix (`"firefox-based-browser*"`).
  Hyprland 0.57.2 also has `contentType`, which games rarely set (hyprwm/Hyprland discussion #10548).
- [D] `/etc/coolercontrol/modes.json` is world-readable and lists every Mode (`modes`: name, uid) and
  `current_active_mode`. Two Thermal RGB Modes exist now.
- [D] A plugin can ship several QML files: `omarchy.elsewhen` has 12, used as types by file name.
  `omarchy plugin validate` refuses symlinks only.
- [D] `KeyboardPanel.content` takes a `Component` built on first open; root code reaches it through `loadedContent`
  (`$OMARCHY_PATH/shell/Ui/KeyboardPanel.qml`, "Lazy content").
- [D] `Commons.ShellIpc` functions take string arguments (`function set(path: string)` in the shell's own plugins).
- [D] `omarchy-notification-send [-u critical] [-g glyph] <headline> [description]` is installed.
- [D] `parse_config` ignores keys it doesn't know and replaces an invalid value with the default plus a warning
  (`engine.py:1038`). So a leftover `headers` key goes quiet after C1, and a saved `effect: wave` falls back to `solid`
  with a warning. Your `shell.json` has `headers: {JRAINBOW1: case}` and `effect: solid`, so nothing of yours warns.
- [D] Baseline: 93 Python tests and 9 Node tests pass; `omarchy plugin validate` exits 0; `omarchy agent look plugin`
  logs one QML error (L6).

## Phases

Ordered by risk: fixes, then cuts (less code to move), then the structure work, then features on the new structure.
Times are for the agent doing the work, verification included.

### 1. CoolerControl robustness (about 1 h) — done

1. H1: `work_one` catches `Exception` at the worker boundary and reports it in `cc.error`.
   → verify: a test raises `StopIteration` and `http.client.IncompleteRead` from a job; the next job still runs.
2. M1: Identify, Hold and Release keep the active Mode. `identify.json` and `hold.json` store the Mode uid read before
   the write; recovery and Release send `POST /modes-active/{uid}` when that Mode still exists.
   → verify: fake-server tests record the request order; live: Identify on fan4, then `current_active_mode` in
   `modes.json` is unchanged.
3. L5: while `identify.json` exists, the 60 s CoolerControl timer submits `recover` again.
   → verify: a test where the first PUT fails and the retry succeeds.

### 2. One CoolerControl loader and full-range fan colours (about 1.5 h) — done

1. S5: one function parses `config.toml` once per mtime and returns chains, roles and role ranges. Delete
   `load_curves`, `load_chains`, `load_roles`, `refresh_curves`.
2. M2: every fan source maps over its own curve's range: `fans` over the intake chain, `cpu-fans` over the CPU chain,
   `gpu-curve` over the GPU-sourced graph in the intake Mix. Delete `level()`, `floor`, `DEFAULT_FLOOR`,
   `DEFAULT_GPU_CURVE`. An unreadable config reports `curves: missing`, which now counts as unhealthy, and the LEDs
   hold their last colour.
3. Update the `composer.note.duty` string, the GLOSSARY "Range" entry and the README source list.
   → verify: a test with the Silent curves gives level 1.0 at 70 % intake duty; live, the `gpu-curve` level reads
   1.0 when the junction temperature is at the curve's top point (by test input, not by heating the card).

### 3. Cuts and the pause rule (about 1.5 h) — done

1. C1: delete `HEADERS` routing (`route_headers`, the second render, Setup → HEADERS, the `headers` setting).
   JRAINBOW1 keeps the case colour.
2. C3: drop `exhaust-fans` and `max-fans` from `SOURCES`, the panel's grids and the manifest.
3. C4: drop `breathe`, `wave`, `dual` and the 30 fps animation branch. `solid` stays; phase 9 adds `gauge`.
4. C6, C7: drop `mediaDim`, `nightDim`, `nightBrightness`, `MEDIA_CLASSES`, the `activewindow` query (L4 goes with it)
   and the hyprsunset check. `HyprDpms` keeps only the DPMS events; phase 11 adds the window events game mode needs.
5. L9: paused with the screens off goes dark: `resting = not dark and (paused or saver_on)`.
6. Docs drift: manifest enums match `SOURCES` and `EFFECTS`; README Tests uses `/usr/lib/qt6/bin/qmllint`; the README
   settings table gains `presetPalette`, `presetPalettes`, `expanded` and loses the cut keys.
   → verify: tests for each removed value falling back; a new test asserts the manifest enums equal the engine's
   tuples, so they can't drift again; live, pause and turn the screens off (`hyprctl dispatch dpms off`): LEDs dark.

### 4. Hold made safe, Restore made clear (about 1.5 h) — done

1. H2: a held role shows "Held at n %" on its cards, in the bar tooltip and as a small mark on the bar glyph.
2. Hold asks first, through the same confirm dialog as Apply.
3. The CPU cooler can't be held below what its curve asks for now; the engine releases any hold by itself when the
   CPU or GPU temperature reaches its alert threshold (phase 8's numbers).
4. M3: the Restore dialog names the snapshot's date and counts what goes: profiles, functions, sensors, Modes,
   including the active one. Built: the file's mtime changes with every thing created, so new snapshots store a
   `taken` time; the one made before this change has none, and its dialog leaves the date out.
5. L6: `hold: {}` in the panel's fallback `cc` object.
   → verify: tests for the floor and the auto-release; live: hold exhaust at 60 %, see the card and tooltip, release,
   `config.toml` byte-identical; `omarchy agent look plugin` logs no error.

### 5. Panel structure (about 4–5 h) — done

1. S1–S3: a `PlainText.qml` component (plain text, family, colour, size); Night Light and media rows are gone with
   phase 3, so S2 is mostly done; one `HsvSlider` component for the three rows.
2. S4: the colour maths moves to `Colour.js` (`.pragma library`). A Node test feeds the same inputs to `Colour.js`
   and to `engine.py` (one `python3 -B` call that prints JSON) and requires equal hex colours. S8 (`hue` as a plain
   stop palette) lands here, so the panel and the LEDs draw `hue` the same way.
3. Split `Panel.qml` into `FanCard.qml`, `CurveChart.qml`, `OverviewTab.qml`, `ComposeTab.qml`, `SetupTab.qml`,
   `FansView.qml`, and the shared rows (`SectionHeader`, `StepRow`, `ToggleRow`, `ChoiceGrid`). `Panel.qml` keeps
   state, IPC, the bar button and the dialogs.
4. M4: the panel's tree moves into `content: Component { … }`; root code goes through `panel.loadedContent`.
   → verify: Python and Node tests; qmllint over every file through the `/tmp/qs-import` shim, with a mistake planted
   at the end of each file reported; `omarchy-restart-shell`, `qs log` clean; a capture of every tab and the Fans view
   before and after, compared by eye.
   Built: `HsvSlider` stays inside `ComposeTab.qml`, its one user. The tabs reach the widget through a required
   `widget` property (`widget.tr` for the strings); root code reaches the tree through `ui` (`panel.loadedContent`).

### 6. A smaller status line and longer history (about 2 h) — done

1. L2: palettes, roles and each fan's curves are sent only when they change, in the same line, and `Service.qml` keeps
   the last copy. The 16 KB line check in `readStatus` goes. `history` leaves the status line.
2. S10: the engine sends its lists once per start (sources, effects, built-in palettes, resting looks, the palette
   limit); the panel's copies go.
3. History: `Service.qml` keeps CPU and GPU temperatures in three rings of 60 points: 1 min (1 s), 10 min (10 s
   averages), 1 h (1 min averages), each point with its min and max. The TEMPERATURE sparkline gets a 1m · 10m · 1h
   choice and shows the window's min and max. Memory only, as now.
   → verify: status line size before and after (`wc -c` on one line); a Node test for the ring maths; live capture.
   Built: 5327 bytes a line before (a full minute of history, one custom palette), 1630 after; the first line of a
   start carries everything once (4924). Measured on lines from `engine.run()` with the LEDs stubbed out. The panel's
   frame grew 30 px for the window row, so Overview still fits without scrolling.

### 7. Fan control in the Fans view (about 1.5 h) — done

1. FAN PRESETS, FAN TUNING, HOLD A SPEED and COOLERCONTROL (token) move from Setup to the Fans view, under the cards.
   Setup keeps lighting only: sources, GPU palette, effect, resting looks.
2. The `?` sheet and README key list follow.
   → verify: every control still sends the same command (unchanged engine tests); live capture of both views.
   Built: two columns under the cards, presets and the token on the left, tuning and hold on the right. The token's
   hint, error and Restore were already the line above the cards, so COOLERCONTROL keeps only its state and the
   field. Fixed on the way: Connect called a `refocus()` the phase 5 split never added, and the hold dialog's button
   said Apply.

### 8. Alerts (about 2 h) — done

1. The engine reports `alert`: the stalled fans (existing 3 s rule), CPU at 95 °C or more for 10 s, GPU junction at
   its hwmon `temp2_crit` (110 °C here) or more. Thresholds are constants; the GPU one comes from the card.
2. While an alert is on, both LEDs flash red at 1 Hz, over palette, pause, screensaver, dark and Lights off. When it
   clears, the LEDs go back to what they were doing.
3. `Service.qml` sends one `omarchy-notification-send -u critical` per alert that starts, naming the fan or the
   temperature, and one low-urgency notification when it clears.
   → verify: tests feed stalled and hot sensor readings; live: a test-only stdin command (`{"cmd":"alert_test"}`,
   kept for checking by eye) flashes the LEDs for 5 s and sends the notification.
   Built: checked on the wire (`dumpcap -i usbmon6`): after `alert_test`, 0x53 frames alternate full red and black
   every 0.5 s for 5 s, then the palette colour returns; one critical notification at the start, one low at the end.

### 9. Gauge effect (about 1 h) — done

1. New effect `gauge`: LEDs 1–8 of each fan ring light up to the level in the level's colour, the last one partly
   (smooth fill), the rest of 1–8 off. LEDs 9–12 (only fans 1–3 have them) stay in the level colour. Slot math in
   the existing JRAINBOW1 range (slots 2–41).
   → verify: tests on the slot array at levels 0, 0.5 and 1; by eye on the fans, with a sweep.
   Built: a sweep (Compose → Sweep test) draws the gauge at the sweep's level; a single colour preview still lights
   every LED. Checked on the wire: slots 2–9 fill and empty with the sweep, 10–13 stay in the colour. Not yet checked
   by eye on the fans.

### 10. Lighting scenes (about 2 h) — done

1. A scene saves case source, GPU source, case palette, GPU palette, effect and brightness under a name, in the
   `scenes` setting (at most 8).
2. A SCENES row on Overview: one chip per scene (the matching one highlighted), Save current, and delete.
3. IPC: `scene <name>` and `nextScene`.
   → verify: tests for the setting's parsing; `omarchy-shell caio.thermal-rgb scene <name>` changes the LEDs.
   Built: the field under the chips names the scene to save (over one of that name) or delete; a chip fills it in.
   Checked on the wire: `scene cool` then `scene work` moved slot 2 from the thermal teal to ice-fire's violet and
   back. The panel's frame is 830 px now, so Overview with a row of scenes fits without scrolling.

### 11. Game mode (about 2.5 h) — done

1. A Game mode setting in the Fans view names a CoolerControl Mode (from `modes.json`), or none.
2. `HyprDpms` also listens to `openwindow>>` and `closewindow>>`, and asks `j/clients` once per event whether any
   window carries the `game` tag.
3. A game opens: the engine saves the active Mode's uid to `game.json` and activates the chosen Mode. The last game
   closes: after 30 s it activates the saved Mode again and deletes `game.json`. An engine start with `game.json` and
   no game window does the same, so a crash can't leave the fans on the game Mode.
4. A Mode change the user makes during a game wins: the engine doesn't switch back.
   → verify: tests with fake Hyprland events and a fake CoolerControl; live: open a window, tag it with
   `hyprctl dispatch tagwindow +game`, check the Mode switches, close it, check it returns after 30 s.
   Built: Hyprland sends no event when a tag changes, so a window tagged by hand counts from the next open or close.
   Checked live with a window Omarchy's rules tag at once (`foot --app-id steam_proton`): the Mode switched to
   "CPU Silent · Case Performance" while it was open and came back 32 s after it closed; config.toml unchanged,
   modes.json only records the switch in `previous_active_mode`.

## Phases after review 2

Approved 2026-12-04 at `41470e5`, from `docs/review-2.md` (ids B1–B5, D1–D3, S6–S12, L1 refer to it). Same
way of working: one phase at a time, each with its tests, docs and a commit. Live checks: shell restarts and panel
captures allowed; no CoolerControl writes needed. Test assertions may change for S7, S11 and S12. B3: docs only.

### 12. A pending Identify hand-back comes first (about 20 min) — done

1. B1: before any job that writes to CoolerControl, the worker runs a pending `recover`. If that fails, the job
   fails with the same error and the record stays for the 60 s retry.
   → verify: fake-server tests where fan4's hand-back is pending and fan5 is identified, then a game Mode is
   switched to: fan4 gets its curve back first both times.
   Built: the check runs only while `identify.json` exists, so a job never calls `_recover` for nothing (an existing
   test stubs `_recover` to raise, and its next job must still run). Both new tests fail on the old engine.
   A hand-back whose curve was deleted in CoolerControl meanwhile would now hold up every write, Restore too, so
   `_recover` drops that record and says the fan stays flat out (test: the next write runs).

### 13. Deleting a palette cleans up after it (about 15 min) — done

1. B2: `deletePalette` also points scenes using it at `hue` / `""`, and drops the `presetPalettes` entries
   naming it.
   → verify: `parse_config` on the settings the panel writes reports no error; live: save a palette, a scene on
   it, delete the palette, and check the scene chip stays with no warning.
   Built: the edit moved to `Settings.js` (`deletePalette`), so `tests/js/settings.test.js` runs it under Node and
   hands the settings it leaves to `parse_config`: every scene kept, no error. The panel can't be clicked from here,
   so phase 14's scratch-shell check also calls the real `Panel.qml`'s `deletePalette` and reads what it saves.

### 14. Composer sliders keep their values (about 20 min) — done

1. B4: the selected stop's H, S and V live in the panel's state. Picking a stop, the hex field and the swatches
   set them from the colour; the sliders set the colour from them.
   → verify: live, a `#000000` stop: raise H and S, then V, and get the picked hue.
   Built: checked by loading `Panel.qml` in a scratch quickshell (as `omarchy agent look plugin` does, with a stub
   bar) and moving the stops as the sliders do, each passing the other two values: before, black came out
   `#ffffff` and grey `#800000`; after, `#00ffff` and `#400080`. The same run deletes a palette through the real
   `deletePalette` and reads the saved entry (B2). The script stays outside the repo (`/tmp/trgb_qmltest`).

### 15. Docs and strings (about 15 min) — done

1. D1 and B3: README states what stopping the engine does on SIGTERM, on EOF and on a plugin disable or
   reload; Remove runs `pause` first. NOTES records Quickshell's `QProcess::kill()`.
2. D2: the five stale comments. D3: the README diagram's stdin list. B5: `composer.too_many` takes `%1`.
   Built: the settings form's `restBoard` description and `setup.rest_note` still say "after the engine stops"; that
   holds for SIGTERM and EOF, and the README now says what a disable does, so they stay.

### 16. Engine simplifications (about 45 min) — done

1. S6, S9: `plan_reaches` inline; one Hyprland socket helper.
2. S7: `outputs()` becomes the GPU LED's colour alone. S11: delete `frame()` and `MysticLight.show()` with their
   tests. S12: one read of `modes.json` gives the active Mode and the list.
   → verify: tests, ruff (no new findings), the engine's status line unchanged in shape.
   Built: `outputs()` is `gpu_output()`; `frame()`'s test now checks `frame_slots`, the one the engine sends, and the
   1-step test drives `show_slots`; `gpu_output` drops `brightness`, which `dark` already covers. `cc_modes()`
   replaces `mode_list` and `active_mode`. engine.py is 27 lines shorter. Checked with `engine.run()` and both LEDs
   stubbed (`/tmp/trgb_status.py`), old and new side by side: the same keys on the first and later status lines,
   the same Modes and active Mode.

### 17. Overview fan rows kept (about 10 min) — done

1. L1: the rows repeat over the fans' labels, as the cards do, so they live across status lines and their
   width animates.
   → verify: live capture; `qs log` clean.
   Built: counted with a temporary `console.log` in each row's `Component.onCompleted`, the panel open for about 7 s:
   48 rows built before, 7 after (the rows reuse Panel's `cardKeys` and hide the GPU fan's). Captures of Overview,
   Compose, Setup and the wide view after a shell restart, and `qs log` had no Thermal RGB warning. Seen on the way,
   not changed: Compose's "Use" button (seen range) is cut off at the right edge, and the header meta still ends in
   "GPU …" (L7).

## Checks for every phase

- `python3 -B -I -m unittest discover -s tests` and `node tests/js/curve.test.js` (and the new Node tests).
- `omarchy plugin validate "$PWD"`; `/usr/lib/qt6/bin/qmllint -I /tmp/qs-import` on every QML file.
- `omarchy-restart-shell`, `qs log` free of Thermal RGB errors, `omarchy agent look plugin "$PWD"` with no error.
- README, NOTES, GLOSSARY and `i18n/en.json` updated in the same commit.
- After any live CoolerControl write: `config.toml` and `modes.json` compared with copies taken before.
