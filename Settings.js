.pragma library

// Edits of the bar entry's settings that keep them valid for engine.py's parse_config. No QML here:
// tests/js/settings.test.js runs it under Node and hands the result to the engine.

// The change that deletes a custom palette, for Panel.qml's saveSettings (undefined removes a key). The case palette
// falls back to hue and the GPU's to the case one, in each scene too, and Modes forget it: the engine would drop a
// scene or refuse a setting that still named it, with a warning the panel offers no way to clear.
function deletePalette(settings, name) {
  const palettes = Object.assign({}, settings.palettes)
  delete palettes[name]
  const scenes = {}
  for (const key in settings.scenes || {}) {
    const scene = Object.assign({}, settings.scenes[key])
    if (scene.palette === name) scene.palette = "hue"
    if (scene.gpuPalette === name) scene.gpuPalette = ""
    scenes[key] = scene
  }
  const remembered = {}
  for (const mode in settings.presetPalettes || {})
    if (settings.presetPalettes[mode] !== name) remembered[mode] = settings.presetPalettes[mode]
  return {
    palettes: palettes,
    palette: settings.palette === name ? "hue" : settings.palette,
    gpuPalette: settings.gpuPalette === name ? "" : settings.gpuPalette,
    scenes: Object.keys(scenes).length > 0 ? scenes : undefined,
    presetPalettes: Object.keys(remembered).length > 0 ? remembered : undefined
  }
}
