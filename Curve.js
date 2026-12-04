.pragma library

// Editing a fan curve: [[°C, %], ...] points, as CoolerControl stores a Graph profile's speed_profile.
// No QML here, so tests/js/curve.test.js runs it under Node (omadocker's Model.js pattern).
// A moved point never makes an invalid curve: temperatures stay 1 °C apart and rising, duty never falls along the
// curve, and a point dragged past its neighbours pushes them along instead of being refused (the cooler-control
// fork's normalizeThresholds, for any number of points).

var TEMP_MIN = 0
var TEMP_MAX = 100

function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)) }

function movePoint(points, i, temp, duty) {
  var p = points.map(function(q) { return [Number(q[0]), Number(q[1])] })
  var n = p.length
  p[i] = [clamp(Math.round(temp), TEMP_MIN + i, TEMP_MAX - (n - 1 - i)), clamp(Math.round(duty), 0, 100)]
  for (var j = i + 1; j < n; j++) p[j] = [Math.max(p[j][0], p[j - 1][0] + 1), Math.max(p[j][1], p[j - 1][1])]
  for (var k = i - 1; k >= 0; k--) p[k] = [Math.min(p[k][0], p[k + 1][0] - 1), Math.min(p[k][1], p[k + 1][1])]
  return p
}

// A key press: dt and dd are -1, 0 or 1; Shift steps by 5.
function stepPoint(points, i, dt, dd, big) {
  var k = big ? 5 : 1
  return movePoint(points, i, points[i][0] + dt * k, points[i][1] + dd * k)
}

function clampOffset(offset) { return clamp(Math.round(offset), -100, 100) }

function sameCurves(a, b) {
  if (a.length !== b.length) return false
  for (var g = 0; g < a.length; g++) {
    if (a[g].length !== b[g].length) return false
    for (var i = 0; i < a[g].length; i++)
      if (Number(a[g][i][0]) !== Number(b[g][i][0]) || Number(a[g][i][1]) !== Number(b[g][i][1])) return false
  }
  return true
}
