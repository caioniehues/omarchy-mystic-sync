.pragma library

// Colour maths for the panel's palette previews: the same blends engine.py lights the LEDs with (blend_colour,
// palette_colour), so a preview shows what the fans will. No QML here: tests/js/colour.test.js runs it under Node and
// checks it against engine.py.

// Python's round(): a half goes to the even neighbour, as engine.py rounds, so a preview matches the LEDs exactly.
function round(v) {
  const r = Math.round(v)
  return Math.abs(v % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r
}
function hex(r, g, b) {
  return "#" + [r, g, b].map(function(v) { return ("0" + Math.max(0, Math.min(255, round(v))).toString(16)).slice(-2) }).join("")
}
function parseRgb(h) {
  return [parseInt(h.substr(1, 2), 16), parseInt(h.substr(3, 2), 16), parseInt(h.substr(5, 2), 16)]
}
// Python's float %: never negative for a positive p, with no extra rounding.
function mod(a, p) {
  const r = a % p
  return r < 0 ? r + p : r
}
// colorsys.rgb_to_hsv, step for step, so the floats match the engine's.
function rgbToHsv(r, g, b) {
  r /= 255; g /= 255; b /= 255
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn
  if (mn === mx) return [0, 0, mx]
  const rc = (mx - r) / d, gc = (mx - g) / d, bc = (mx - b) / d
  const h = r === mx ? bc - gc : g === mx ? 2 + rc - bc : 4 + gc - rc
  return [mod(h / 6, 1), d / mx, mx]
}
function hsvToRgb(h, s, v) {
  h = mod(h, 1)
  var i = Math.floor(h * 6), f = h * 6 - i, p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s)
  var m = [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][i % 6]
  return [round(m[0] * 255), round(m[1] * 255), round(m[2] * 255)]
}
function srgbToLin(c) { c /= 255; return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4) }
function linToSrgb(c) {
  c = Math.max(0, Math.min(1, c))
  return Math.max(0, Math.min(255, round((c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055) * 255)))
}
function cbrt(x) { return x < 0 ? -Math.pow(-x, 1 / 3) : Math.pow(x, 1 / 3) }
function rgbToOklab(c) {
  var r = srgbToLin(c[0]), g = srgbToLin(c[1]), b = srgbToLin(c[2])
  var l = cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
  var m = cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
  var s = cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
  return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
          1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
          0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s]
}
function oklabToRgb(L, a, b) {
  var l = Math.pow(L + 0.3963377774 * a + 0.2158037573 * b, 3)
  var m = Math.pow(L - 0.1055613458 * a - 0.0638541728 * b, 3)
  var s = Math.pow(L - 0.0894841775 * a - 1.2914855480 * b, 3)
  return [linToSrgb(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
          linToSrgb(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
          linToSrgb(-0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)]
}
function lerpAngle(h0, h1, f, period) {
  const d = mod(h1 - h0 + period / 2, period) - period / 2
  return mod(h0 + d * f, period)
}
function blendRgb(c0, c1, f, space) {
  if (f <= 0) return c0
  if (f >= 1) return c1
  if (space === "hsv") {
    const a = rgbToHsv(c0[0], c0[1], c0[2]), b = rgbToHsv(c1[0], c1[1], c1[2])
    if (a[1] < 1e-4) a[0] = b[0]; else if (b[1] < 1e-4) b[0] = a[0]
    return hsvToRgb(lerpAngle(a[0], b[0], f, 1), a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)
  }
  if (space === "oklch") {
    const la = rgbToOklab(c0), lb = rgbToOklab(c1)
    const ca = Math.sqrt(la[1] * la[1] + la[2] * la[2]), cb = Math.sqrt(lb[1] * lb[1] + lb[2] * lb[2])
    let ha = Math.atan2(la[2], la[1]), hb = Math.atan2(lb[2], lb[1])
    if (ca < 1e-4) ha = hb; else if (cb < 1e-4) hb = ha
    const L = la[0] + (lb[0] - la[0]) * f, C = ca + (cb - ca) * f, h = lerpAngle(ha, hb, f, 2 * Math.PI)
    return oklabToRgb(L, C * Math.cos(h), C * Math.sin(h))
  }
  return [c0[0] + (c1[0] - c0[0]) * f, c0[1] + (c1[1] - c0[1]) * f, c0[2] + (c1[2] - c0[2]) * f]
}
function sample(pal, t) {
  var stops = Array.isArray(pal) ? pal : (pal && pal.stops ? pal.stops : null)
  var space = pal && pal.space ? pal.space : "rgb"
  if (!stops || !stops.length) return "#000000"
  t = Math.max(0, Math.min(1, t))
  for (let i = 1; i < stops.length; i++) {
    if (t <= stops[i][0]) {
      const a = stops[i - 1], b = stops[i], f = b[0] === a[0] ? 0 : (t - a[0]) / (b[0] - a[0])
      const rgb = blendRgb(parseRgb(a[1]), parseRgb(b[1]), f, space)
      return hex(rgb[0], rgb[1], rgb[2])
    }
  }
  return stops[stops.length - 1][1]
}
