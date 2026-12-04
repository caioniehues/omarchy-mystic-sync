// node tests/js/history.test.js: History.js, loaded as QML loads a .pragma library (as curve.test.js does).
const assert = require("assert")
const fs = require("fs")
const path = require("path")
const vm = require("vm")

const source = fs.readFileSync(path.join(__dirname, "..", "..", "History.js"), "utf8").replace(/^\s*\.pragma\s+library\s*$/m, "")
const History = {}
vm.runInNewContext(source + "\nthis.exports = { empty, add, range, SIZE }", History)
const { empty, add, range, SIZE } = History.exports

let passed = 0, failed = 0
function test(name, fn) {
  try { fn(); passed++ } catch (e) { failed++; console.error("FAIL  " + name + "\n      " + e.message.split("\n").join("\n      ")) }
}
const eq = (a, b) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b)
function feed(h, n, cpu, gpu) {
  for (let i = 0; i < n; i++) h = add(h, typeof cpu === "function" ? cpu(i) : cpu, typeof gpu === "function" ? gpu(i) : gpu)
  return h
}

test("each reading is a point of the 1 min window, its own min and max", () => {
  const h = add(empty(), 50.5, null)
  eq(h["1m"], [[50.5, 50.5, 50.5, null, null, null]])
  eq([h["10m"], h["1h"]], [[], []])
})
test("the input history is never changed", () => {
  const h = empty()
  add(h, 50, 40)
  eq(h, { ticks: 0, "1m": [], "10m": [], "1h": [] })
})
test("every 10 readings make a 10 s point: their average, lowest and highest", () => {
  const h = feed(empty(), 10, i => 40 + i, 60)
  eq(h["10m"], [[44.5, 40, 49, 60, 60, 60]])
  eq(feed(h, 9, 70, 60)["10m"].length, 1)
})
test("every 60 readings make a 1 min point", () => {
  const h = feed(empty(), 60, i => (i === 30 ? 90 : 50), 40)
  eq(h["1h"], [[50.7, 50, 90, 40, 40, 40]])
  eq(h["10m"].length, 6)
})
test("a sensor without readings in a span stays null; one missing reading doesn't pull the average down", () => {
  const h = feed(empty(), 10, null, i => (i === 3 ? null : 45))
  eq(h["10m"], [[null, null, null, 45, 45, 45]])
})
test("each window keeps its last 60 points", () => {
  const h = feed(empty(), 3600 + 125, i => i % 100, 40)
  eq([h["1m"].length, h["10m"].length, h["1h"].length], [SIZE, SIZE, SIZE])
  eq(h["1m"][SIZE - 1][0], (3600 + 124) % 100)
})
test("a window's range is its lowest minimum and highest maximum", () => {
  const h = feed(empty(), 20, i => 40 + i, null)
  eq(range(h["10m"]), { cpu: [40, 59], gpu: null })
  eq(range([]), { cpu: null, gpu: null })
})

console.log(`${passed} passed, ${failed} failed`)
process.exit(failed ? 1 : 0)
