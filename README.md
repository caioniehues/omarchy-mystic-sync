# Thermal RGB

An Omarchy bar widget that colours the case fans and the graphics card by how
hard the machine is working, and shows the temperatures, fan speeds and
lighting health in the bar. It talks to the hardware directly (USB HID and
I²C) from one stdlib-only Python script; no OpenRGB server.

- Each LED follows a source: `fans` (the intake fans' duty from CoolerControl, read on System Fan #1),
  `cpu-fans` (the CPU cooler's duty), `gpu-curve` (the duty the intake's GPU curve
  asks for at the junction temperature); each spans its own curve's lowest to highest
  duty, so the palette's top colour stays reachable after any edit or preset change;
  `cpu-temp`, `gpu-temp`, `cpu-load`, `gpu-load`, `hottest` / `busiest`
  (whichever of CPU and GPU is further into its range) or `off` (that LED dark).
  Temperatures and loads map through editable ranges.
- The level runs through an OKLCH, HSV, or RGB palette (`hue`, `omarchy` synced
  live to your active Omarchy theme, `thermal`, `ice-fire`, `traffic`, `violet`,
  or your own), with optional independent palettes for Case and GPU, gamma-corrected
  brightness (and hardware brightness `0x3E` on the Nitro+), and 30 fps easing that
  shows heat at once (τ 0.07 s) and lets cooling drift (τ 1 s).
- Pause (the panel's switch, `enabled: false`, or `omarchy-shell caio.thermal-rgb pause`)
  hands both devices back one of their own effects: the board's rainbow wave, colour
  shift, or breathing/static in the theme accent, and the GPU's rainbow, runway,
  colour cycle or off. Omarchy's screensaver gets the same hand-off, and so does an
  engine stopped with SIGTERM or cut off from its stdin. Disabling or reloading the
  plugin kills the engine outright (Quickshell's `Process` sends SIGKILL when it goes),
  so the LEDs keep their last colour until the next engine starts; pause first to leave
  them on their own effect.
- Goes dark when Hyprland turns every screen off (via `.socket2.sock`), and with
  Lights off; both win over a pause and over the screensaver's hand-off.
- A fan that reads 0 rpm for 3 s while CoolerControl drives it (CPU fan, pump, exhaust, or
  an intake header, whose three fans report one rpm) turns the bar icon into
  a warning and is badged "NOT SPINNING" in the panel's fan list. The empty
  System #2 header is no fan: the fan list and the fan view leave it out.
- A wide fan view (`Fans` in the panel header, or `e`): one card per fan with its duty,
  rpm over the last minute, the CoolerControl profile driving it and the duty that
  profile's curves ask for, the fans sharing it, and the curves themselves with a dot
  where each sensor reads now. A fan more than 10 points off its curve for 10 s is
  marked. The GPU fan follows the card's own firmware curve and is shown read-only.
- With a CoolerControl access token that has Write Access (fan view → COOLERCONTROL;
  stored in `~/.config/caio.thermal-rgb/coolercontrol-token`, mode 600), the wide view
  edits curves: drag a point, or pick one with Left/Right and move it with Up/Down and
  `[`/`]`; `-`/`+` change the offset of a fan on an Overlay. Apply says what it will write first:
  a curve other fans share is copied for the edited fan (a Mix with its changed parts,
  an Overlay keeping its source), so the others keep theirs. The first edit saves every
  profile and fan assignment to `~/.local/state/caio.thermal-rgb/cc-snapshot.json`, and
  Restore (`r`) puts them back exactly and deletes the copies. Identify (`i`) runs one
  fan flat out for 4 s, then gives it back its curve and the active Mode, also after an
  engine restart (a failed hand-back is retried every minute, and before anything else
  is written to CoolerControl, so a second Identify can't strand the first fan; a curve
  deleted meanwhile is reported instead of retried).
  While a curve is dragged, a LED that reads its header previews the colour it would
  light at the current temperatures (System Fan #1 for `fans` and `gpu-curve`, the CPU
  fan for `cpu-fans`; the case LED first when both read it).
- The fan view's FAN PRESETS, under the cards, switches CoolerControl's own Silent / Balanced / Performance
  profiles, one row each for the CPU cooler line (CPU fan, pump and System Fan #4, one
  push-pull-push line on the cooler's curve) and for each intake header. CoolerControl's
  generator takes one preset per kind and run, so each preset in use is a run of its own.
  The set is generated once and kept as a Mode named `Thermal RGB · CPU … · Intake …`
  (`Intake Silent / Performance` when the two intake headers differ); a row whose fans
  run no preset (a tuned copy) shows none and takes the one picked on another row.
  "Palette per preset" makes each Mode remember the case palette. FAN TUNING sets one
  role's response delay, hysteresis (and whether only when slowing), max step up and
  down, always reaching 0/100 %, and temperature smoothing (an `Auto EMA` custom
  sensor). A setting other
  fans share is copied for the role. HOLD A SPEED pins a role at 20–100 % until
  Release, after a dialog, kept across engine restarts; the last Release makes the Mode
  active again that the hold cleared. The CPU cooler is never held below what its curve
  asks for at that moment, and every hold is released by itself when the CPU stays at
  95 °C for 10 s or the GPU junction reaches its critical temperature (110 °C on this
  card). A held fan's card reads "HELD AT n %" over the curve it goes back to, and the
  bar shows a pin (󰐃) and names the hold in its tooltip. Restore undoes all of it:
  profiles, functions, sensors, assignments and Modes; its dialog says when the snapshot
  was taken and how many of each it deletes, and whether the active Mode is one of them.
- Game mode: the fan view's GAME MODE names a CoolerControl Mode for games. While a
  window Omarchy tags `game` is open (its `games.lua` rules: Steam and Proton games,
  Minecraft, RetroArch), that Mode runs; 30 s after the last one closes, the Mode from
  before comes back (with none active before, each header's profile from before), unless
  another Mode was picked in the meantime. What to come back to is kept in
  `~/.local/state/caio.thermal-rgb/game.json`, so an engine that stops
  mid-game puts it back 30 s after it starts again. A window tagged later
  (`hyprctl dispatch tagwindow +game`) counts from the next window that opens or
  closes: Hyprland sends no event for tags.
- Scenes: SCENES on Overview saves the case and GPU sources, both palettes, the effect
  and the brightness under a name (up to 8); a chip per scene applies it, outlined while
  it is the lighting now. `omarchy-shell caio.thermal-rgb scene <name>` and `nextScene`
  do the same from a keybind.
- Alerts: a fan stopped while driven (0 rpm for 3 s), the CPU at 95 °C or more for
  10 s, or the GPU junction at its critical temperature (hwmon `temp2_crit`, 110 °C on
  this card) flash both LEDs red at 1 Hz, over the palette, pause, the screensaver,
  dark screens and Lights off, until it clears. Each alert sends a critical
  notification as it starts and a low one as it clears. To check by eye, send the
  engine `{"cmd":"alert_test"}`: 5 s of the flash and both notifications.
- The keyboard panel (`omarchy-shell caio.thermal-rgb toggle`) opens on a header
  with the live CPU/GPU temperatures and loads and the pause switch, over three tabs
  (`Overview` / `Compose` / `Setup`): a CPU/GPU thermal sparkline over the last
  1 min, 10 min or 1 h with the lowest and highest reading in it, a
  dual-marker palette scale, quick brightness & lights toggle, fan headers with
  duty bars, inline source and paused-look controls, and a
  draggable-stop palette composer whose stops read in the source's units (°C,
  % load, % duty), with Low/High range fields, the range seen since the engine
  started (one click to use it), and live hardware sweep testing.
- On a vertical bar the temperature stacks under the glyph.

Built for an MSI B650 GAMING PLUS WIFI (MS-7E26, a 185-byte Mystic Light board)
with a Sapphire Radeon RX 7800 XT Nitro+. Other boards and cards are not
supported: the GPU LED is only written on that card's PCI subsystem
(`1da2:d475`).

## How it works

```
/sys hwmon (k10temp, amdgpu, nct6687) ─┐                      ┌─ 0x53 frames (240 slots), 0x52 rest → /dev/hidraw* → Mystic Light → fans
/proc/stat, gpu_busy_percent ──────────┼─ engine.py (4 Hz) ───┤
/etc/coolercontrol/config.toml ────────┤   ≤ 30 fps easing    └─ regs 0x1A-0x1C, 0x3E → /dev/i2c-N → Nitro Glow → GPU LED
/etc/coolercontrol/calibrations.json ──┤
Hyprland .socket2.sock, /proc ────────┘
          stdout: one JSON status line per second   ▲ stdin: config, theme, preview, sweep, reset, alert_test, cc_* (CoolerControl)
                        ▼                            │
                 Service.qml ◄──── settings ──── Panel.qml
```

`Panel.qml` keeps the panel's state, the IPC, the bar button and the dialogs. Each tab
and the wide fan view is its own file (`OverviewTab`, `ComposeTab`, `SetupTab`,
`FansView` with a `FanCard` and its `CurveChart` per fan), built the first time the
panel opens; the rows they share are `SectionHeader`, `StepRow`, `ToggleRow`,
`ChoiceGrid` and `PlainText`. `Colour.js`, `Curve.js` and `History.js` hold the
colour, curve and history maths, and `Settings.js` the settings edits that must stay
valid for the engine (deleting a palette moves the scenes and Modes off it), all
tested under Node.

The status line carries the readings every second; palettes, fan roles, each
fan's curves and the engine's lists (sources, built-in palettes, resting looks,
fan roles, presets, the custom palette limit) come only when they change, and `Service.qml` keeps the
last of each. `Service.qml` also keeps the temperature history, in memory: 1 min of
1 s readings, 10 min of 10 s averages and 1 h of 1 min averages, each point with
its minimum and maximum.

The plugin's service runs `engine.py` as a child process and restarts it if it
dies. On its first start after boot the engine USB-resets the board (it does not
always take the per-LED mode otherwise), so the LEDs blink once per boot.

## Install

Dependencies:

- Omarchy 4.6 (`omarchy-shell`; tested on 4.6.0-rc3), and `python3` (the engine uses the standard library only)
- `nct6687d-dkms-git` for the fan sensors, with `nct6683` blacklisted (NOTES.md)
- CoolerControl (`coolercontrold`) for the fan curves
- udev access to the board's hidraw/USB nodes and the GPU's I²C bus: the included
  [99-thermal-rgb.rules](99-thermal-rgb.rules), or the `openrgb` package's rules

The repository is not published, so install it by cloning a copy into the plugins
folder. The folder must be a real directory: `omarchy plugin validate` and the
Omarchy plugin rules refuse symlinks.

```sh
git clone <this repo> ~/.config/omarchy/plugins/caio.thermal-rgb
sudo cp ~/.config/omarchy/plugins/caio.thermal-rgb/99-thermal-rgb.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger

omarchy-shell shell rescanPlugins
omarchy plugin enable caio.thermal-rgb
omarchy bar put caio.thermal-rgb --section right
```

Run nothing else that drives these LEDs (OpenRGB, SignalRGB, the old
mystic-sync units) at the same time: they would fight over the colours.

## Usage

- Left click: open the panel. Middle click: lights off/on.
- In the panel: `1`, `2`, `3` or Left/Right (`h`/`l`) switch tabs, Up/Down (`j`/`k`) scroll, `e` opens and
  closes the wide fan view (curves, then presets, tuning, holds and the CoolerControl token under the cards; Setup
  keeps the lighting), `?` lists these keys, Esc closes. In the wide view, Left/Right pick a curve
  point, Up/Down (Shift: by 5) and `[`/`]` (`{`/`}`: by 5) move it, Enter applies, `i` identifies the fan,
  `r` restores, Esc drops the point.
- IPC, for keybinds and scripts (`omarchy-shell caio.thermal-rgb <method>`):
  `open`, `close`, `toggle`, `pause`, `resume`, `togglePause`, `lightsOff`
  (toggles), `scene <name>`, `nextScene` (the one after the scene that is on), and `status` (JSON: the engine's
  last status line, the fan roles, presets, curves, lists, palettes, scenes, Modes and settings; not the history).
  For example, in `~/.config/hypr/bindings.lua` (pick a free chord; `omarchy menu keybindings --print` lists the taken ones):
  `o.bind("SUPER + CTRL + L", "Pause Thermal RGB", "omarchy-shell caio.thermal-rgb togglePause")`

## Remove

```sh
omarchy-shell caio.thermal-rgb pause   # hands both devices their own effect first
omarchy plugin remove caio.thermal-rgb
sudo rm /etc/udev/rules.d/99-thermal-rgb.rules && sudo udevadm control --reload-rules
```

`omarchy plugin remove` deletes a plugin folder that is a git checkout
(`rm -rf`), so push or copy any local changes first. Removing the plugin kills
the engine without a hand-back, so pause first: both devices then keep their
paused look. Nothing is saved to the board's flash, so its firmware default
returns after a power cut.

## Settings

In the widget's settings (stored in `shell.json` with the bar entry):

| Key | Meaning | Default |
|---|---|---|
| `enabled` | off pauses: board and GPU run their resting looks, `restBoard` and `restGpu` (the panel's switch) | `true` |
| `caseSource` | what the case fans follow | `fans` |
| `gpuSource` | what the GPU LED follows | `gpu-curve` |
| `palette` | case palette name (`hue`, `omarchy`, `thermal`, `ice-fire`, `traffic`, `violet`, or custom) | `hue` |
| `gpuPalette` | independent GPU palette name, or `""` to follow `palette` | `""` |
| `effect` | case fan effect: `solid` (every LED), `gauge` (LEDs 1–8 of each fan fill up with the level) | `solid` |
| `brightness` | 0–100 % (gamma-corrected on case, hardware `0x3E` on GPU) | `100` |
| `lightsOff` | keep LEDs dark even while screens are on (also middle-click bar icon) | `false` |
| `restBoard` | the fans while paused, during the screensaver and after the engine stops: `rainbow-wave`, `color-shift`, `breathing`, `static` (the last two in the theme accent) | `rainbow-wave` |
| `restGpu` | the GPU LED then: `rainbow`, `runway`, `color-cycle`, `off` | `rainbow` |
| `palettes` | custom palettes from the composer: name → `{"space": "oklch"\|"hsv"\|"rgb", "stops": [...]}` | `{}` |
| `ranges` | low/high per reading, from the composer's Low/High fields: `cpu-temp`, `gpu-temp` (0–125 °C), `cpu-load`, `gpu-load` (0–100 %) | 40–90, 40–100, 0–100, 0–100 |
| `gameMode` | the uid of the CoolerControl Mode for games, or `""` for none (fan view → GAME MODE) | `""` |
| `scenes` | saved lighting: `{name: {caseSource, gpuSource, palette, gpuPalette, effect, brightness}}`, up to 8, names of up to 24 lowercase letters, digits and `-` (Overview → SCENES) | `{}` |
| `presetPalette` | each Thermal RGB Mode remembers the case palette (fan view → FAN PRESETS, "Palette per preset") | `false` |
| `presetPalettes` | the palette each Mode remembers: Mode name → palette name | `{}` |
| `expanded` | the panel opens on the wide fan view (`e`) | `false` |

`palettes`, `ranges`, `scenes`, `gameMode`, `presetPalette`, `presetPalettes` and `expanded` are set from the panel, not the settings form.
Keys this plugin no longer reads (`headers`, `nightDim`, `nightBrightness`, `mediaDim`) are ignored.
Terms are defined in [GLOSSARY.md](GLOSSARY.md).
Invalid settings fall back to the defaults and show as a warning in the popup.

## Things learned the hard way

- **A power loss resets the Nitro+ LED chip.** A shutdown keeps standby
  power, but cutting power entirely resets the strip length (register `0x27`)
  to 6 LEDs, lighting a third of the bar, and the brightness (`0x3E`) to 0.
  The engine reads both whenever it opens the chip and restores 36 and 100.
  By hand: `i2cset -y <bus> 0x28 0x27 36 b` and `i2cset -y <bus> 0x28 0x3E 100 b`.
  The register map is in `docs/nitro-glow.md`.
- **The fans share one LED stream.** The six intake fans are on a parallel
  splitter: every fan gets the same data from LED 1, so per-fan colours are
  impossible. Fans 1–3 have 10–12 LEDs, fans 4–6 have 8–9 (checked by eye,
  NOTES.md). `solid` fills all 240 slots with one colour; `gauge` lights LEDs 1–8
  (slots 2–9) up to the level, the last one partly, and keeps the rest in the
  level's colour. A sweep test draws the gauge too.
- **Mixed fan models render colours differently.** Fans 4–6 have a much
  stronger blue. Pure red, green, blue, blue-violet, purple and magenta match on
  both; anything mixing green, or red with a little blue, comes out bluer on
  fans 4–6. The `violet` palette and the composer's swatches use only the
  matched colours.
- **The board drops a frame sent right after its enable report**, and readback
  is stale, so a wedged board can't be detected. The engine waits 100 ms after
  enabling, resends the frame every second, and offers Reset LEDs (a USB reset
  as your user).
- **Device numbers change between boots** (`hidraw0` → `hidraw6`, `i2c-7` →
  `i2c-10`). Everything is found by name: hwmon by `name`, the board by USB id
  `0db0:0076`, the GPU bus by name plus PCI subsystem.
- More protocol evidence, captures and gotchas: `NOTES.md`, `docs/usb/`. To decode
  the board's reports in Wireshark, load `docs/usb/mystic-light.lua`
  (`wireshark -X lua_script:docs/usb/mystic-light.lua capture.pcapng`).

## Tests

`scripts/check` runs all of the commands below and `ruff check`, and fails when a file's
qmllint warnings change from the count in the script. Run it before each commit, or
let git run it: `ln -s ../../scripts/check .git/hooks/pre-commit`.

```sh
cd ~/.config/omarchy/plugins/caio.thermal-rgb
python3 -B -I -m unittest discover -s tests   # -B: a new __pycache__ in the plugin folder reloads the plugin
omarchy plugin validate "$PWD"
# qmllint finds qs.Commons/qs.Ui only under a qs/ directory, which Omarchy's shell/ is not:
mkdir -p /tmp/qs-import && ln -sfn "$OMARCHY_PATH/shell" /tmp/qs-import/qs
/usr/lib/qt6/bin/qmllint -I /tmp/qs-import *.qml   # qmllint is not on PATH
node tests/js/curve.test.js                   # Curve.js, the curve-editing rules
node tests/js/colour.test.js                  # Colour.js, the panel's previews, against engine.py
node tests/js/history.test.js                 # History.js, the temperature rings
node tests/js/settings.test.js                # Settings.js, settings edits the engine must accept
```

qmllint's remaining warnings are `Style.font.*`, `Style.bar`, `Commons.Color.popups`
and `bar.*` "not found on type QObject": Omarchy declares those as plain `QtObject`s,
and its own plugins get the same warnings.

qmllint stops checking a file, without a message, at the first function nested in a
handler (an `onPaint` with a helper `function`, or a `forEach(function …)`), and passes
everything after it. Keep loops and helpers at component level, and check that a
mistake planted at the end of each file is reported. It doesn't report a required
property left unset on a Repeater's delegate either (`FanCard { widget: … }`): open
every tab and the wide view and read `qs log` too.

CI (`.github/workflows/tests.yml`) runs the unit tests, the Node tests and ruff 0.17.6.

## History

This repo absorbed [omarchy-mystic-sync](https://github.com/caioniehues/omarchy-mystic-sync),
an earlier version that drove the same LEDs through OpenRGB's SDK server. Its
palettes, composer, screen-off handling and Nitro+ register fix live on here;
its daemon, CLI and systemd units were dropped.

## License

MIT
