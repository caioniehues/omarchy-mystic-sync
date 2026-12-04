# Thermal RGB

Colours the case fans and the graphics card by fan duty, temperature or load, and shows the readings in the Omarchy bar.

## Readings

**Reading**:
A raw sensor value in °C or %, such as CPU temperature (Tctl), GPU junction temperature, a load or the intake fans' duty.
_Avoid_: metric, value

**Source**:
What a LED follows: the intake fans' duty, read on System Fan #1 (`fans`), the CPU cooler's duty (`cpu-fans`), the intake's GPU curve (`gpu-curve`), one reading, the hottest or busiest of CPU and GPU, or nothing (`off`).

**Range**:
The span of readings, low to high, that is mapped onto a palette. Temperatures and loads have one each; a fan source (`fans`, `cpu-fans`, `gpu-curve`) runs from its CoolerControl curve's lowest duty to its highest.

**Level**:
A reading placed within its range, from 0 at low to 1 at high.
_Avoid_: fraction

## Lighting

**LED**:
One of the two colours the engine works out each frame: `case` (the board's frame) and `gpu` (the Nitro+ light bar).
_Avoid_: zone

**Header**:
A physical connector on the motherboard, such as JRAINBOW1, the one the six intake fans hang off.
_Avoid_: zone (for the connector)

**Palette**:
The colour stops a level is mapped through; built-in palettes are fixed, custom ones are composed by the user.

**Stop**:
A position on a palette, from 0 to 1, with its colour.

**Preview**:
A colour held on a LED for a moment while a palette is being composed; never saved. A sweep runs a palette's stops across a LED.

**Effect**:
How the engine draws the case frame: `solid` (every LED one colour) or `gauge` (LEDs 1–8 of each fan fill up with the level).

**Resting look**:
One of the board's and the GPU chip's own effects (`restBoard`, `restGpu`), which they run with no engine driving them.

**Paused**:
Thermal RGB has stepped back (`enabled` off) and both devices run their resting look, unless the LEDs are dark; so do they while Omarchy's screensaver runs and after the engine is stopped with SIGTERM.
_Avoid_: disabled, off

**Dark**:
Every LED is black while the engine keeps running: the screens are off, Lights off is on, or the brightness is 0. Dark wins over paused.
_Avoid_: paused, off

**Stall**:
A fan reading 0 rpm for 3 s while CoolerControl drives it at the curves' floor or more.

**Seen range**:
The lowest and highest value of a reading since the engine started, offered as a range in the composer.

**Device**:
The MSI Mystic Light board (USB) or the Nitro+ LED chip (I²C).
_Avoid_: controller
