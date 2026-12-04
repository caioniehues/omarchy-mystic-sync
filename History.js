.pragma library

// The temperatures over time, kept by Service.qml in memory: a ring of 60 points per window, 1 min of the 1 s
// readings, 10 min of 10 s averages, 1 h of 1 min averages. A point is [cpu, cpuMin, cpuMax, gpu, gpuMin, gpuMax];
// a sensor with no reading in the point's span has null in all three. No QML here: tests/js/history.test.js runs it.

var SIZE = 60
var WINDOWS = ["1m", "10m", "1h"]

function empty() { return { ticks: 0, "1m": [], "10m": [], "1h": [] } }

function round1(v) { return Math.round(v * 10) / 10 }

// One point for a span of points: the average of each sensor's averages, the lowest minimum, the highest maximum.
function merge(points) {
  var out = []
  for (var at = 0; at < 6; at += 3) {
    var known = points.filter(function(p) { return p[at] !== null })
    if (known.length === 0) { out.push(null, null, null); continue }
    var sum = 0, lo = Infinity, hi = -Infinity
    for (var i = 0; i < known.length; i++) {
      sum += known[i][at]
      lo = Math.min(lo, known[i][at + 1])
      hi = Math.max(hi, known[i][at + 2])
    }
    out.push(round1(sum / known.length), lo, hi)
  }
  return out
}

// The history after one more 1 s reading (null for a sensor that has none); the input is left as it was.
function add(h, cpu, gpu) {
  var ticks = h.ticks + 1
  var minute = h["1m"].concat([[cpu, cpu, cpu, gpu, gpu, gpu]]).slice(-SIZE)
  return {
    ticks: ticks,
    "1m": minute,
    "10m": ticks % 10 ? h["10m"] : h["10m"].concat([merge(minute.slice(-10))]).slice(-SIZE),
    "1h": ticks % 60 ? h["1h"] : h["1h"].concat([merge(minute)]).slice(-SIZE)
  }
}

// The lowest and highest reading in a window: { cpu: [lo, hi], gpu: [lo, hi] }, null for a sensor never read.
function range(points) {
  var all = merge(points)
  return { cpu: all[0] === null ? null : [all[1], all[2]], gpu: all[3] === null ? null : [all[4], all[5]] }
}
