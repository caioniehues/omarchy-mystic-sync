# Thermal RGB

An Omarchy bar widget that colours the case fans and the graphics card by how
hard the machine is working, and shows the temperatures, fan speeds and
lighting health in the bar. It talks to the hardware directly (USB HID and
I²C) from one stdlib-only Python script; no OpenRGB server.

- Each LED follows a source: `fans` (the intake fans' duty from CoolerControl),
  `gpu-curve` (the GPU fan curve's duty at the junction temperature),
  `cpu-temp`, `gpu-temp`, `cpu-load`, `gpu-load`, `hottest` / `busiest`
  (whichever of CPU and GPU is further into its range) or `off` (that LED dark).
  Temperatures and loads map through editable ranges.
- The level runs through an OKLCH, HSV, or RGB palette (`hue`, `omarchy` synced
  live to your active Omarchy theme, `thermal`, `ice-fire`, `traffic`, `violet`,
  or your own), with optional independent palettes for Case and GPU, gamma-corrected
  brightness (and hardware brightness `0x3E` on the Nitro+), and 30 fps easing that
  shows heat at once (τ 0.07 s) and lets cooling drift (τ 1 s).
- Case fans support `solid`, `breathe`, `wave`, and `dual` (two-zone) effects
  over the 240-LED per-slot stream; each header (JRGB1/2, JRAINBOW1/2) can follow
  the case colour, the GPU colour or stay off.
- Pause (the panel's switch, or `enabled: false`) hands both devices back their own
  rainbow; stopping the engine does the same instead of freezing the last frame.
- Ambient awareness: goes dark when Hyprland turns every screen off (via
  `.socket2.sock`), optionally dims with Night Light (`hyprsunset`), and
  optionally turns off during fullscreen media playback.
- The keyboard panel (`omarchy-shell caio.thermal-rgb toggle`) opens on a header
  with the live CPU/GPU temperatures and loads and the pause switch, over three tabs
  (`Overview` / `Compose` / `Setup`): a 60 s CPU/GPU thermal sparkline,
  dual-marker palette scale, quick brightness & lights toggle, fan headers with
  duty bars, inline source/effect/header/ambient controls, and a draggable-stop
  palette composer whose stops read in the source's units (°C, % load, % duty)
  with Low/High range fields and live hardware sweep testing.

Built for an MSI B650 GAMING PLUS WIFI (MS-7E26, a 185-byte Mystic Light board)
with a Sapphire Radeon RX 7800 XT Nitro+. Other boards and cards are not
supported: the GPU LED is only written on that card's PCI subsystem
(`1da2:d475`).

## How it works

```
/sys hwmon (k10temp, amdgpu, nct6687) ─┐                      ┌─ 0x53 frames (240 slots), 0x52 rest → /dev/hidraw* → Mystic Light → fans
/proc/stat, gpu_busy_percent ──────────┼─ engine.py (4 Hz) ───┤
/etc/coolercontrol/config.toml ────────┤   ≤ 30 fps easing    └─ regs 0x1A-0x1C, 0x3E → /dev/i2c-N → Nitro Glow → GPU LED
Hyprland .socket2.sock, /proc (night) ─┘
          stdout: one JSON status line per second   ▲ stdin: reset, config, theme, preview, sweep
                        ▼                            │
                 Service.qml ◄──── settings ──── Panel.qml
```

The plugin's service runs `engine.py` as a child process and restarts it if it
dies. On its first start after boot the engine USB-resets the board (it does not
always take the per-LED mode otherwise), so the LEDs blink once per boot.

## Install

Needs `python3`, `nct6687d-dkms-git` for the fan sensors, CoolerControl for the
fan curves, and udev permissions for hidraw/USB/I²C — either the included
standalone [99-thermal-rgb.rules](99-thermal-rgb.rules) or the `openrgb` package:

```sh
sudo cp ~/Projects/omarchy-thermal-rgb/99-thermal-rgb.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger

ln -s ~/Projects/omarchy-thermal-rgb ~/.config/omarchy/plugins/caio.thermal-rgb
omarchy plugin enable caio.thermal-rgb
omarchy bar put caio.thermal-rgb --section right
omarchy-restart-shell
```

Run nothing else that drives these LEDs (OpenRGB, SignalRGB, the old
mystic-sync units) at the same time: they would fight over the colours.

## Settings

In the widget's settings (stored in `shell.json` with the bar entry):

| Key | Meaning | Default |
|---|---|---|
| `enabled` | off pauses: board and GPU run their own rainbow (the panel's switch) | `true` |
| `caseSource` | what the case fans follow | `fans` |
| `gpuSource` | what the GPU LED follows | `gpu-curve` |
| `palette` | case palette name (`hue`, `omarchy`, `thermal`, `ice-fire`, `traffic`, `violet`, or custom) | `hue` |
| `gpuPalette` | independent GPU palette name, or `""` to follow `palette` | `""` |
| `effect` | case fan effect (`solid`, `breathe`, `wave`, `dual`) | `solid` |
| `brightness` | 0–100 % (gamma-corrected on case, hardware `0x3E` on GPU) | `100` |
| `lightsOff` | keep LEDs dark even while screens are on (also middle-click bar icon) | `false` |
| `nightDim` | cap brightness while `hyprsunset` (Night Light) is active | `false` |
| `nightBrightness` | brightness cap (%) during Night Light | `25` |
| `mediaDim` | turn LEDs off during fullscreen media players/browsers | `false` |
| `palettes` | custom palettes from the composer: name → `{"space": "oklch"\|"hsv"\|"rgb", "stops": [...]}` | `{}` |
| `ranges` | low/high per reading, from the composer's Low/High fields: `cpu-temp`, `gpu-temp` (0–125 °C), `cpu-load`, `gpu-load` (0–100 %) | 40–90, 40–100, 0–100, 0–100 |
| `headers` | `JRGB1`, `JRGB2`, `JRAINBOW1`, `JRAINBOW2` → `case`, `gpu` or `off` (Setup tab) | all `case` |

`palettes`, `ranges` and `headers` are edited from the panel, not the settings form.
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
  NOTES.md). `solid` and `breathe` fill all 240 slots with one colour; `wave`
  animates a 16-LED ring pattern, longer than any fan, so a fan shows part of
  it; `dual` puts the case colour on slots 0–7 (JRGB1, JRGB2 and the fans'
  LEDs 1–6) and the GPU colour on slots 8+.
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

```sh
python3 -B -I -m unittest discover -s tests   # -B: a new __pycache__ in the plugin folder reloads the plugin
omarchy plugin validate ~/Projects/omarchy-thermal-rgb   # the repo path, not the symlink
```

CI (`.github/workflows/tests.yml`) runs the unit tests.

## History

This repo absorbed [omarchy-mystic-sync](https://github.com/caioniehues/omarchy-mystic-sync),
an earlier version that drove the same LEDs through OpenRGB's SDK server. Its
palettes, composer, screen-off handling and Nitro+ register fix live on here;
its daemon, CLI and systemd units were dropped.

## License

MIT
