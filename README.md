# Thermal RGB

An Omarchy bar widget that colours the case fans and the graphics card by how
hard the machine is working, and shows the temperatures, fan speeds and
lighting health in the bar. It talks to the hardware directly (USB HID and
I²C) from one stdlib-only Python script; no OpenRGB server.

- Each LED follows a source: `fans` (the intake fans' duty from CoolerControl),
  `gpu-curve` (the GPU fan curve's duty at the junction temperature),
  `cpu-temp`, `gpu-temp`, `cpu-load` or `gpu-load`.
- The level runs through a palette (`hue`, `thermal`, `ice-fire`, `traffic`,
  `violet`, or your own) and is eased over about a second, so colours drift
  instead of flickering.
- When Hyprland turns every screen off, the LEDs go dark; they come back
  within a quarter second of the screens.
- The popup shows temperatures, each fan header, the palette with a marker at
  the current level, a palette picker and a palette composer that shows the
  selected stop live on the LEDs.

Built for an MSI B650 GAMING PLUS WIFI (MS-7E26, a 185-byte Mystic Light board)
with a Sapphire Radeon RX 7800 XT Nitro+. Other boards and cards are not
supported: the GPU LED is only written on that card's PCI subsystem
(`1da2:d475`).

## How it works

```
/sys hwmon (k10temp, amdgpu, nct6687) ─┐                      ┌─ 0x53 frames → /dev/hidraw* → Mystic Light → fans
/proc/stat, gpu_busy_percent ──────────┼─ engine.py (4 Hz) ───┤
/etc/coolercontrol/config.toml ────────┘   ≤ 30 fps easing    └─ regs 0x1A-0x1C → /dev/i2c-N → Nitro Glow → GPU LED
          stdout: one JSON status line per second   ▲ stdin: reset, config, preview
                        ▼                            │
                 Service.qml ◄──── settings ──── BarWidget.qml
```

The plugin's service runs `engine.py` as a child process and restarts it if it
dies. At start the engine USB-resets the board (it does not always take the
per-LED mode otherwise), so the LEDs blink once on every shell restart.

## Install

Needs `python3`, the `openrgb` package (only for its udev rules, which give
your user the hidraw, I²C and USB permissions), `nct6687d-dkms-git` for the fan
sensors, and CoolerControl for the fan curves.

```sh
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
| `caseSource` | what the case fans follow | `fans` |
| `gpuSource` | what the GPU LED follows | `gpu-curve` |
| `palette` | palette name | `hue` |
| `brightness` | 5–100 % | `100` |
| `palettes` | custom palettes from the composer: name → 2–8 `[position 0..1, "#rrggbb"]` stops | `{}` |

`cpu-temp` maps 40–90 °C, `gpu-temp` 40–100 °C (junction), loads 0–100 %.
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
  impossible. The engine fills all 240 slots with one colour.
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
- More protocol evidence, captures and gotchas: `NOTES.md`, `docs/usb/`.

## Tests

```sh
python3 -I -m unittest discover -s tests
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
