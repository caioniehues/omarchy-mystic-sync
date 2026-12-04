// node tests/js/settings.test.js: Settings.js, and what engine.py makes of the settings it leaves.
const assert = require("assert")
const fs = require("fs")
const path = require("path")
const vm = require("vm")
const { execFileSync } = require("child_process")

const root = path.join(__dirname, "..", "..")
const source = fs.readFileSync(path.join(root, "Settings.js"), "utf8").replace(/^\s*\.pragma\s+library\s*$/m, "")
const Settings = {}
vm.runInNewContext(source + "\nthis.exports = { deletePalette }", Settings)
const { deletePalette } = Settings.exports

let passed = 0, failed = 0
function test(name, fn) {
  try { fn(); passed++ } catch (e) { failed++; console.error("FAIL  " + name + "\n      " + e.message.split("\n").join("\n      ")) }
}
const plain = v => JSON.parse(JSON.stringify(v))   // Settings.js builds its objects in its own context
const eq = (a, b) => assert.deepStrictEqual(plain(a), plain(b))
// Panel.qml's saveSettings: the change over the settings, an undefined value removing its key.
function save(settings, change) {
  const out = Object.assign({}, settings)
  for (const k in change) { if (change[k] === undefined) delete out[k]; else out[k] = change[k] }
  return out
}
// engine.py's parse_config: (the scenes it keeps, its errors).
function engine(settings) {
  return JSON.parse(execFileSync("python3", ["-B", "-c", `
import json, sys
sys.path.insert(0, ${JSON.stringify(root)})
import engine
cfg, errors = engine.parse_config(json.loads(sys.argv[1]))
print(json.dumps([cfg["scenes"], errors]))
`, JSON.stringify(settings)], { encoding: "utf8" }))
}

const stops = { space: "oklch", stops: [[0, "#0000ff"], [1, "#ff0000"]] }
const scene = (palette, gpuPalette) =>
  ({ caseSource: "fans", gpuSource: "gpu-curve", palette: palette, gpuPalette: gpuPalette, effect: "solid", brightness: 80 })
const settings = {
  palettes: { mine: stops, other: stops }, palette: "mine", gpuPalette: "mine",
  scenes: { work: scene("mine", ""), night: scene("thermal", "mine"), play: scene("other", "other") },
  presetPalette: true, presetPalettes: { "Thermal RGB · CPU Silent · Case Silent": "mine", "Quiet": "other" }
}

test("the engine takes every scene and setting before the delete", () => {
  eq(engine(settings), [settings.scenes, []])
})

test("deleting a palette moves the settings, scenes and Modes off it", () => {
  const after = save(settings, deletePalette(settings, "mine"))
  eq(after.palettes, { other: stops })
  eq([after.palette, after.gpuPalette], ["hue", ""])
  eq(after.scenes, { work: scene("hue", ""), night: scene("thermal", ""), play: scene("other", "other") })
  eq(after.presetPalettes, { "Quiet": "other" })
  eq(after.presetPalette, true)
})

test("the engine keeps every scene after the delete, with no warning", () => {
  const after = save(settings, deletePalette(settings, "mine"))
  eq(engine(after), [after.scenes, []])
})

test("a palette nothing else names leaves the rest alone", () => {
  const change = deletePalette(settings, "unused")
  eq([change.palette, change.gpuPalette, change.scenes, change.presetPalettes],
     ["mine", "mine", settings.scenes, settings.presetPalettes])
})

test("settings without scenes or Modes stay without them", () => {
  const change = deletePalette({ palettes: { mine: stops }, palette: "mine" }, "mine")
  assert.strictEqual("scenes" in save({}, change), false)
  assert.strictEqual("presetPalettes" in save({}, change), false)
  eq(save({}, change), { palettes: {}, palette: "hue" })
})

test("the last remembered Mode going removes the map", () => {
  const change = deletePalette({ palettes: { mine: stops }, presetPalettes: { Quiet: "mine" } }, "mine")
  assert.strictEqual(change.presetPalettes, undefined)
})

console.log(`${passed} passed, ${failed} failed`)
process.exit(failed ? 1 : 0)
