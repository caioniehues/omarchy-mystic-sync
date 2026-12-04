# Fan curve overhaul: plan

Status: plan only; nothing is built yet. The decisions were made with Caio on 2026-12-04 (two question rounds).
Evidence labels: [D] checked directly · [I] inferred · [U] unverified.

## Decisions

| Topic | Choice |
| --- | --- |
| Scope | All three phases: Show, Edit, Presets |
| Stale-curve bug | Fixed as part of phase 1, not in a separate commit |
| Where | A wide fan-card view (fork style), opened with an Expand button in the hero or `e`. It replaces the tabs; Collapse returns to the last tab; the choice is remembered across restarts |
| Unit of editing | One fan. A shared profile is copied with its structure kept: Graph → Graph; intake Mix → Mix plus both member curves; exhaust Overlay → its own offset, still following intake |
| Auth | Write-access token, typed into a masked field in the panel. The engine writes `~/.config/caio.thermal-rgb/coolercontrol-token` with mode 600 and refuses symlinks |
| Approved hardware writes | Apply edits after a confirm dialog · restore the snapshot taken before the first edit · Identify (one fan at 100 % for 4 s) |
| Presets | Silent and Balanced come from CoolerControl's `POST /profiles/generate`. Switching is from the panel only; Modes are not mapped to power profiles |
| Extras | `?` key sheet · `Curve.js` tested with Node · GPU fan shown read-only · bars and dots fill from 0 when the panel opens |

## Facts this plan rests on

- [D] CoolerControl 5.1.1 serves its API at `127.0.0.1:11987`. Every route except `/handshake` answers 401 without auth.
  Writes need a write-access Bearer token ([REST](https://docs.coolercontrol.org/development/rest),
  [Access Protection](https://docs.coolercontrol.org/daemon/access-protection)). After five failed attempts the
  daemon answers 429 and says how many seconds to wait.
- [D] What drives each fan (`/etc/coolercontrol/config.toml`, world-readable):

  | Channel | Profile | Shape |
  | --- | --- | --- |
  | nct6687 fan1 CPU Fan, fan2 Pump Fan | CPU Cooler (Performance) | Graph, Tctl, `[30,40] [50,70] [65,100]` |
  | fan3 System Fan #1 (intake) | Case Airflow (Performance) | Mix: Max of a Tctl part and a GPU-junction part, both `[40,40] [60,80] [72,100]` |
  | fan4–6 System Fan #2–4 (exhaust) | Case Exhaust (Performance) | Overlay of Case Airflow, static offset `[[50,-15]]` |
  | amdgpu fan1 | `0` Unmanaged | firmware auto (`pwm1_enable` 2); `gpu_od/fan_ctrl/fan_curve` exists |

  All three curves use the function "Auto Fan (Performance)": downward-only, 1 s delay, 1 °C deviance.
  Live check: the intake fan read 54 % at Tctl 47.5 °C, where the Performance curve gives 55 %.
- [D] **Bug:** `engine.py:209` `load_curves()` reads `p_case_cpu` and `p_case_gpu`, which no channel uses. So the
  `gpu-curve` LED source and the 30 % floor come from curves that drive nothing. `NOTES.md` ("red needs Tctl 93 °C or
  GPU junction 100 °C") describes the old curves.
- [D] `/etc/coolercontrol/modes.json` holds no Modes. Under `POST /modes` the daemon makes a Mode from the current
  settings and also activates it (`modes.rs` `create_mode`). `POST /modes-active/{uid}` activates a Mode. A Mode stores
  only which profile each fan uses, never the profiles themselves ([Modes](https://docs.coolercontrol.org/cooling/modes)).
- [D] Each channel has a `/manual` route (`speed_fixed`) and a `/profile` route (`profile_uid`). `/profiles`
  supports GET, POST (create), PUT (update by uid) and DELETE. `POST /profiles/generate` only proposes profiles and
  needs read access.
- [D] The engine already reads JSON commands on stdin (`engine.py:1139`) and prints one status line.
  `refresh_curves` reloads `config.toml` whenever its mtime changes.
- [D] The fork writes PWM to sysfs through pkexec. Here CoolerControl owns all 6 headers (`pwm*_enable` = 1), so only
  the fork's **UI and safety ideas** are used, never its write path.

## Architecture: "the interface only draws" (battle-station)

- **engine.py does the work.** It reads `config.toml` and works out each fan's profile chain, the duty that chain
  implies at the current temperatures, and whether the fan keeps up with it. It makes every CoolerControl call through
  `urllib` with the token, one call at a time, as the fork queues its writes. Errors appear in the status line
  word for word (omadocker).
- **Reads stay tokenless.** CoolerControl rewrites `config.toml` after every change, and the existing mtime watch picks
  the change up. Writes go through the API.
- **`Curve.js`** (`.pragma library`) holds the curve logic the panel needs while a point is being dragged: the ordering
  rule, the push rule, steps and clamps. It is tested under Node with omadocker's `vm` harness.
- **Panel.qml draws only:** cards, charts, dialogs.

## Phase 1: Show (read-only, no token), about 5 h

1. **Chains and the bug.** Add `resolve_chains(config)`, which maps each channel to its graphs (points and temp
   source), the mix function and the overlay offset. Rewrite `load_curves` to read the intake chain: its GPU-sourced
   graph, with the floor taken as the lowest duty in that chain.
   → verify: a unittest on a copy of the real config's structure; the live `gpu-curve` level matches
   Case GPU (Performance) at the junction temperature.
2. **Target against actual.** For each fan, the status line carries `target` (the duty the chain implies) and `lagging`
   (more than 10 points apart for more than 10 s; the downward-only function makes short gaps normal). Each fan also
   gets `shared_with`, a list of the fans that use the same profile.
   → verify: unittest.
3. **GPU fan, read-only.** RPM, PWM and junction temperature, labelled "firmware curve". Whether `fan_curve` is
   readable without root is [U]; check `ls -l` first.
4. **Wide view.** An Expand button in the hero and the `e` key open a fixed **760 × 680** card with 3 fan cards per
   row; 7 cards make 3 rows, which scroll. Each card follows the fork's FanCard:
   - name, duty, RPM and a one-line status;
   - an RPM sparkline (90 samples, the fork's `historyCeiling`);
   - a read-only CurveGraph with the current temperature as a dashed line plus a dot, and the readout
     `47 °C → 55 %` in the bottom corner;
   - on the intake card, both member curves: CPU in the text colour, GPU in the warning colour, matching the
     TEMPERATURE legend;
   - on the exhaust cards, the intake curve with a `−15 %` label;
   - a "Shared with Pump Fan" badge.

   → verify: live capture shows the same card box in every state; Collapse returns to the last tab; a restart
   remembers the view.
5. **Fill on open.** The duty bars and chart dots animate from 0 each time the panel opens, timed with
   `Style.duration()` (battle-station).
6. **`?` key sheet.** Built from one list that the README quotes too (omadocker `ShortcutSheet`). The footer hint
   gains `? keys`.

## Phase 2: Edit (token), about 1.5 days

1. **Token.** A CoolerControl section in Setup holds a masked field and a Connect button.
   - The engine writes the token with `os.open(O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW, 0o600)` and refuses a symlinked
     directory (fork hardening).
   - Connect tests the token with `GET /profiles`.
   - The status line reports `cc.auth`: `none`, `ok`, `invalid`, or `throttled` with the seconds left.
2. **`Curve.js` and its Node tests.** Temperatures strictly increase and duties never fall. Dragging past a
   neighbour pushes it along (the fork's `normalizeThresholds`, extended to N points). Steps are ±1 and ±5;
   values clamp to 0–100 °C and 0–100 %.
3. **Editing on a card.**
   - Drag a point on both axes, or use the keys: ←→ pick a point, ↑↓ change its duty (Shift steps by 5).
     Moving a point's temperature by key needs a free key; read `PanelKeyCatcher`'s modifier support first [U].
   - A draft stays local and the card shows an "edited" badge with Apply and Discard. The intake card edits its CPU
     and GPU parts; the exhaust cards edit their offset.
4. **Apply.**
   - The host `ConfirmDialog` names the profile and every fan it drives. On a shared profile it says, for example,
     "creates CPU Fan (Thermal RGB); Pump Fan keeps CPU Cooler (Performance)".
   - Before the **first** write, the engine saves every profile and channel assignment it may touch to
     `~/.local/state/caio.thermal-rgb/cc-snapshot.json` (battle-station's `units.json` pattern).
   - Copies are made by structure: `POST /profiles` (Mix members first), then `PUT …/settings/{channel}/profile`.
     An unshared profile gets `PUT /profiles`.

   → verify: a unittest against a fake `http.server` that records every request; live, one apply on System Fan #4's
   offset (the least risky fan), then check that `config.toml` changed and the duty follows.
5. **Restore.** A confirm dialog lists what goes back. The engine PUTs the original profiles, reassigns the channels,
   DELETEs the copies and removes the snapshot.
   → verify: fake-server test, then live after step 4.
6. **Identify.** `PUT …/manual {"speed_fixed": 100}`, wait 4 s, then `PUT …/profile` with the uid from before.
   - Only one fan at a time.
   - If the engine dies mid-pulse, it restores the saved assignment when it next starts (fork lesson: "never leave a
     fan in manual mode").

   → verify: live on System Fan #4: RPM rises in the status line, then returns.

## Phase 3: Presets, about 1 day

1. **Pin down the generator.** Send one read-only `POST /profiles/generate` to the daemon and record its request and
   response in NOTES [U → D]. Choose the pump's role from the roles it offers; today the pump shares the CPU cooler
   profile.
2. **Create presets** (confirm dialog first):
   - save the current assignments as Mode "Performance" with `POST /modes` (this also activates it);
   - for Silent and then Balanced: generate the profiles, `POST` them, assign them to the channels, then
     `POST /modes` with that name;
   - activate Performance again.
3. **Switch.** A Silent / Balanced / Performance `ButtonGroup` sits in the wide-view header and in the Overview FANS
   header, and switches with `POST /modes-active/{uid}`. The active Mode is read from `modes.json` (world-readable)
   with an mtime watch.
4. **Edits under a Mode.** An edit changes the profile the active Mode points at. Whether copying a profile inside a
   Mode needs that Mode updated afterwards is [U]; check against the daemon before step 2 ships.

## Where each idea comes from

| Idea | From | Used in |
| --- | --- | --- |
| Draggable curve points, dashed current-temperature line and dot, corner readout, hover tip | fork `CurveGraph` | 1.4, 2.3 |
| Push neighbours instead of refusing an out-of-order point | fork `normalizeThresholds` | 2.2 |
| Fan cards with sparkline, status line and Expand/Collapse remembered | fork `FanCard`, `expanded` | 1.4 |
| Hardware against the switch, in red, with a redo button | fork `zoneWarning` | 1.2, 2.4 |
| One write at a time; never leave a fan in manual mode | fork Service queue, 1.2.1 fix | 2.4, 2.6 |
| Absolute paths, positional arguments, symlink refusal | fork Hardening | 2.1 |
| Engine computes, interface draws; one JSON status line | battle-station `EngineHub` | Architecture |
| Snapshot of what was taken over, restored exactly | battle-station `units.json` | 2.4, 2.5 |
| Fill from zero on open | battle-station rings | 1.5 |
| Pure logic file tested with Node | omadocker `Model.js` + `tests/harness.js` | 2.2 |
| `?` sheet from one key list | omadocker `ShortcutSheet` | 1.6 |
| Confirm dialog naming exactly what changes; daemon errors shown word for word | omadocker prune/remove | 2.4, 2.5 |

## Unknowns to settle before the step that needs them

- `/profiles/generate` request body (phase 3.1).
- Whether copying a profile inside an active Mode needs the Mode updated (phase 3.4).
- Whether activating a Mode rewrites `config.toml` device-settings, which the read path relies on (phase 3.3).
- Shift and other modifiers in `PanelKeyCatcher` (phase 2.3).
- Whether `gpu_od/fan_ctrl/fan_curve` is readable without root (phase 1.3).

## Checks for every commit

- `python3 -B -I -m unittest discover -s tests`, plus `node tests/run.js` from phase 2.
- `omarchy plugin validate "$PWD"`; qmllint through the `/tmp/qs-import` shim (only the QObject-typing warnings).
- `omarchy-restart-shell`, then `qs log` free of Thermal RGB errors, then a live capture of the touched views.
- `check.py` (antialgorithm), README, NOTES and i18n updated in the same commit.
