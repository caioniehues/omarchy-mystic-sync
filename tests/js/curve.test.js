// node tests/js/curve.test.js: Curve.js, loaded as QML loads a .pragma library (omadocker's tests/harness.js).
const assert = require("assert")
const fs = require("fs")
const path = require("path")
const vm = require("vm")

const source = fs.readFileSync(path.join(__dirname, "..", "..", "Curve.js"), "utf8").replace(/^\s*\.pragma\s+library\s*$/m, "")
const Curve = {}
vm.runInNewContext(source + "\nthis.exports = { movePoint, stepPoint, clampOffset, sameCurves }", Curve)
const { movePoint, stepPoint, clampOffset, sameCurves } = Curve.exports

let passed = 0, failed = 0
function test(name, fn) {
  try { fn(); passed++ } catch (e) { failed++; console.error("FAIL  " + name + "\n      " + e.message.split("\n").join("\n      ")) }
}
const eq = (a, b) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b)
const cooler = [[30, 40], [50, 70], [65, 100]]

test("a point moves and its neighbours keep their places", () => {
  eq(movePoint(cooler, 1, 45, 60), [[30, 40], [45, 60], [65, 100]])
})
test("the input curve is never changed", () => {
  movePoint(cooler, 1, 45, 60)
  eq(cooler, [[30, 40], [50, 70], [65, 100]])
})
test("dragging past a neighbour pushes it along, 1 °C apart", () => {
  eq(movePoint(cooler, 0, 66, 40), [[66, 40], [67, 70], [68, 100]])
  eq(movePoint(cooler, 2, 29, 100), [[27, 40], [28, 70], [29, 100]])
})
test("duty never falls along the curve: neighbours are pushed up or down", () => {
  eq(movePoint(cooler, 1, 50, 95), [[30, 40], [50, 95], [65, 100]])
  eq(movePoint(cooler, 1, 50, 30), [[30, 30], [50, 30], [65, 100]])
  eq(movePoint(cooler, 0, 30, 100), [[30, 100], [50, 100], [65, 100]])
})
test("temperatures stay within 0-100 °C with room for the other points", () => {
  eq(movePoint(cooler, 2, 140, 100), [[30, 40], [50, 70], [100, 100]])
  eq(movePoint(cooler, 2, -5, 100), [[0, 40], [1, 70], [2, 100]])
  eq(movePoint(cooler, 0, 120, 40), [[98, 40], [99, 70], [100, 100]])
})
test("duty stays within 0-100 % and lands on whole numbers", () => {
  eq(movePoint(cooler, 1, 50.4, 120), [[30, 40], [50, 100], [65, 100]])
  eq(movePoint(cooler, 1, 49.6, -3.3), [[30, 0], [50, 0], [65, 100]])
})
test("keys step a point by 1, or 5 with Shift", () => {
  eq(stepPoint(cooler, 1, 0, 1, false), [[30, 40], [50, 71], [65, 100]])
  eq(stepPoint(cooler, 1, -1, 0, true), [[30, 40], [45, 70], [65, 100]])
})
test("an offset stays within -100 to 100 points", () => {
  assert.strictEqual(clampOffset(-15 - 100), -100)
  assert.strictEqual(clampOffset(7.6), 8)
})
test("curves compare by value", () => {
  assert.ok(sameCurves([cooler], [[[30, 40], [50, 70], [65, 100]]]))
  assert.ok(!sameCurves([cooler], [movePoint(cooler, 1, 45, 60)]))
  assert.ok(!sameCurves([cooler], [cooler, cooler]))
})

console.log(`${passed} passed, ${failed} failed`)
process.exit(failed ? 1 : 0)
