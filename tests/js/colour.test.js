// node tests/js/colour.test.js: Colour.js against engine.py, so the panel's previews show what the LEDs light.
const assert = require("assert")
const fs = require("fs")
const path = require("path")
const vm = require("vm")
const { execFileSync } = require("child_process")

const root = path.join(__dirname, "..", "..")
const source = fs.readFileSync(path.join(root, "Colour.js"), "utf8").replace(/^\s*\.pragma\s+library\s*$/m, "")
const Colour = {}
vm.runInNewContext(source + "\nthis.exports = { sample, blendRgb, hex, parseRgb, rgbToHsv, hsvToRgb }", Colour)
const { sample, blendRgb, hex, parseRgb } = Colour.exports

// What engine.py lights: every built-in palette at 41 levels, and blends between colour pairs in each space.
const xs = Array.from({ length: 41 }, (_, i) => i / 40)
const pairs = [["#00ff00", "#ff0000"], ["#0000ff", "#ff0000"], ["#00a0ff", "#ff001e"], ["#808080", "#ff8000"],
               ["#000000", "#ffffff"], ["#5a00ff", "#ff00ff"], ["#10e0c0", "#c4a35a"]]
const engine = JSON.parse(execFileSync("python3", ["-B", "-c", `
import json, sys
sys.path.insert(0, ${JSON.stringify(root)})
import engine
cfg = engine.parse_config({})[0]
xs, pairs = json.loads(sys.argv[1]), json.loads(sys.argv[2])
print(json.dumps({
    "palettes": engine.palettes_for_status(cfg),
    "paint": {name: [engine.hexcolour(engine.paint(x, cfg, name)) for x in xs] for name in engine.BUILTIN_NAMES},
    "blend": {space: [[engine.hexcolour(engine.blend_colour(engine.parse_hex(a), engine.parse_hex(b), x, space))
                       for x in xs] for a, b in pairs] for space in engine.SPACES}}))
`, JSON.stringify(xs), JSON.stringify(pairs)], { encoding: "utf8" }))

let passed = 0, failed = 0
function test(name, fn) {
  try { fn(); passed++ } catch (e) { failed++; console.error("FAIL  " + name + "\n      " + e.message.split("\n").join("\n      ")) }
}

for (const name of Object.keys(engine.paint)) {
  test(`the ${name} palette previews as the LEDs light it`, () => {
    assert.deepStrictEqual(xs.map(x => sample(engine.palettes[name], x)), engine.paint[name])
  })
}
for (const space of Object.keys(engine.blend)) {
  test(`blends in ${space} match the engine`, () => {
    pairs.forEach(([a, b], i) => {
      assert.deepStrictEqual(xs.map(x => { const c = blendRgb(parseRgb(a), parseRgb(b), x, space); return hex(c[0], c[1], c[2]) }),
                             engine.blend[space][i], `${a} to ${b}`)
    })
  })
}

console.log(`${passed} passed, ${failed} failed`)
process.exit(failed ? 1 : 0)
