pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Curve.js" as Curve

// Thermal RGB: the bar icon shows the hottest temperature in the live case colour; the panel shows the readings and
// owns the settings. The engine runs in Service.qml.
// IPC: omarchy-shell caio.thermal-rgb open|close|show|hide|toggle|pause|resume|togglePause|lightsOff|status
Panel {
  id: root
  moduleName: "caio.thermal-rgb"
  ipcTarget: "caio.thermal-rgb"
  manageIpc: false
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // What BarWidget gives a widget; Panel is not one.
  readonly property bool vertical: bar ? bar.vertical : false
  readonly property var service: bar && bar.shell ? bar.shell.serviceFor(moduleName) : null
  readonly property var health: service ? service.health : ({})
  readonly property bool warn: !service || !service.healthy
  readonly property color popupText: Commons.Color.popups.text
  readonly property color sliderTrackColor: Qt.rgba(popupText.r, popupText.g, popupText.b, 0.25)
  readonly property color subtleFill: Qt.rgba(popupText.r, popupText.g, popupText.b, 0.12)

  // The live case colour, typed as a colour so its channels can be read.
  readonly property color caseColour: service && !service.paused && !service.dark && service.caseColor !== ""
    ? service.caseColor : barForeground

  // Pulled toward the bar text, so it stays readable on any theme.
  readonly property color ink: Qt.rgba(caseColour.r * 0.72 + barForeground.r * 0.28,
                                       caseColour.g * 0.72 + barForeground.g * 0.28,
                                       caseColour.b * 0.72 + barForeground.b * 0.28, 1)
  readonly property string glyph: warn ? "󱑬" : "󰈐"
  readonly property string hotText: !service || service.hot === null
    ? "" : Commons.I18n.formatNumber(Math.round(service.hot)) + "°"
  // A vertical bar stacks the temperature under the glyph, as the clock stacks its lines.
  readonly property var verticalLines: hotText === "" ? [glyph] : [glyph, hotText]

  readonly property var problems: {
    var out = []
    if (!service) out.push(strings.t("health.service"))
    else if (!service.engineRunning) {
      out.push(strings.t("health.engine").arg(service.lastError !== "" ? service.lastError : strings.t("health.engine.crashed")))
    }
    for (const key in health)
      if (health[key] !== "ok" && health[key] !== "defaults")
        out.push(strings.t("health." + key).arg(health[key]))
    if (service && service.resetError !== "")
      out.push(strings.t("health.reset").arg(service.resetError))
    if (service && service.configErrors.length)
      out.push(strings.t("health.config").arg(service.configErrors.join("; ")))
    return out
  }

  // The engine owns the settings' meaning; the widget only forwards them.
  function pushConfig() { if (service) service.configure(settings) }
  onSettingsChanged: pushConfig()
  onServiceChanged: pushConfig()

  function saveSettings(change) {
    if (!bar || !bar.shell || typeof bar.shell.updateEntryInline !== "function") return
    var entry = { id: moduleName }
    for (const key in settings) if (key !== "id") entry[key] = settings[key]
    for (const k in change) {
      if (change[k] === undefined) delete entry[k]
      else entry[k] = change[k]
    }
    bar.shell.updateEntryInline(moduleName, entry)
  }

  readonly property var palettes: service ? service.palettes : ({})
  readonly property var paletteNames: Object.keys(palettes)
  readonly property var builtinPalettes: ["hue", "omarchy", "thermal", "ice-fire", "traffic", "violet"]
  readonly property var sourceList: ["fans", "cpu-fans", "exhaust-fans", "max-fans", "gpu-curve", "cpu-temp", "gpu-temp",
    "cpu-load", "gpu-load", "hottest", "busiest", "off"]
  readonly property var headerList: ["JRAINBOW1", "JRAINBOW2", "JRGB1", "JRGB2"]
  readonly property var boardRests: ["rainbow-wave", "color-shift", "breathing", "static"]
  readonly property var gpuRests: ["rainbow", "runway", "color-cycle", "off"]
  // Colours that look the same on both fan models (README, "Mixed fan models").
  readonly property var matchedColors: ["#ff0000", "#00ff00", "#0000ff", "#5a00ff", "#b400ff", "#ff00ff"]
  readonly property int maxCustomPalettes: 12

  // The wide view: one card per fan instead of the tabs, remembered across restarts (the cooler-control fork's Expand).
  readonly property bool expanded: setting("expanded", false) === true
  function setExpanded(on) { root.saveSettings({ expanded: on ? true : undefined }) }
  readonly property var cardFans: service ? service.fans.concat(service.gpuFan ? [service.gpuFan] : []) : []
  // The cards repeat over the fans' labels, which change only when a fan comes or goes: the fan objects are new
  // every second, and a Repeater over them would rebuild every card, restarting its fill-in.
  property var cardKeys: []
  onCardFansChanged: {
    const keys = cardFans.map(function(f) { return f.label })
    if (keys.join("\u0001") !== cardKeys.join("\u0001")) cardKeys = keys
    for (const channel in drafts) {   // applied, or moved back where it was: nothing left to apply
      const fan = fanByChannel(channel)
      if (fan && !edited(fan)) discard(channel)
    }
  }
  function fanByLabel(label) {
    for (const f of cardFans) if (f.label === label) return f
    return null
  }
  readonly property real cardGap: Style.space(8)

  // Every key the panel takes, for the ? sheet (omadocker's ShortcutSheet); README's Usage says the same.
  readonly property var keyList: [
    { keys: "1  2  3", text: "keys.tabs" }, { keys: "← →  h l", text: "keys.step" },
    { keys: "↑ ↓  j k", text: "keys.scroll" }, { keys: "[ ]", text: "keys.temp" },
    { keys: "Enter", text: "keys.apply" }, { keys: "- +", text: "keys.offset" }, { keys: "i  r", text: "keys.identify" }, { keys: "e", text: "keys.fans" },
    { keys: "?", text: "keys.sheet" }, { keys: "Esc", text: "keys.close" }
  ]
  property bool keySheet: false

  // ---- curve editing in the wide view; the engine talks to CoolerControl ----
  readonly property var cc: service && service.cc ? service.cc
    : ({ auth: "none", busy: false, error: "", identify: "", snapshot: false })
  readonly property bool canEdit: cc.auth === "ok" && !cc.busy
  // Edits not applied yet, by header: { graphs: [[[°C, %], ...], ...], offset: [[%, points]] or null }.
  property var drafts: ({})
  // The keyboard's curve point: { channel, graph, point }, or null.
  property var cursor: null
  function fanByChannel(channel) {
    for (const f of cardFans) if (f.channel === channel) return f
    return null
  }
  function livePoints(fan) {
    const out = []
    for (const g of fan.graphs) out.push(g.points)
    return out
  }
  function draftOf(fan) { return drafts[fan.channel] || { graphs: livePoints(fan), offset: fan.offset } }
  function edited(fan) {
    const d = drafts[fan.channel]
    return d !== undefined
      && (!Curve.sameCurves(d.graphs, livePoints(fan)) || JSON.stringify(d.offset) !== JSON.stringify(fan.offset))
  }
  function shownGraphs(fan) {   // the draft's points with the live curves' sources
    const d = draftOf(fan), out = []
    for (let i = 0; i < fan.graphs.length; i++) out.push({ source: fan.graphs[i].source, points: d.graphs[i] })
    return out
  }
  function setDraft(channel, draft) {
    const next = Object.assign({}, drafts)
    next[channel] = draft
    drafts = next
  }
  function discard(channel) {
    const next = Object.assign({}, drafts)
    delete next[channel]
    drafts = next
  }
  function movePoint(channel, graph, point, temp, duty) {
    const fan = fanByChannel(channel)
    if (!fan || !canEdit) return
    const d = draftOf(fan), graphs = d.graphs.slice()
    graphs[graph] = Curve.movePoint(graphs[graph], point, temp, duty)
    setDraft(channel, { graphs: graphs, offset: d.offset })
    previewDraft(channel)
  }
  function stepCursor(dt, dd, big) {
    const fan = cursor ? fanByChannel(cursor.channel) : null
    if (!fan || !canEdit) return
    const d = draftOf(fan), graphs = d.graphs.slice()
    graphs[cursor.graph] = Curve.stepPoint(graphs[cursor.graph], cursor.point, dt, dd, big)
    setDraft(fan.channel, { graphs: graphs, offset: d.offset })
    previewDraft(fan.channel)
  }
  function stepOffset(fan, delta) {
    const d = draftOf(fan)
    setDraft(fan.channel, { graphs: d.graphs, offset: [[d.offset[0][0], Curve.clampOffset(d.offset[0][1] + delta)]] })
    previewDraft(fan.channel)
  }
  // Left/Right walk every point of every editable card, in reading order.
  function moveCursor(step) {
    const stops = []
    for (const f of cardFans) {
      if (f.channel === undefined) continue
      const d = draftOf(f)
      for (let g = 0; g < d.graphs.length; g++)
        for (let p = 0; p < d.graphs[g].length; p++) stops.push({ channel: f.channel, graph: g, point: p })
    }
    if (!stops.length) return
    let at = -1
    for (let i = 0; i < stops.length; i++)
      if (cursor && stops[i].channel === cursor.channel && stops[i].graph === cursor.graph && stops[i].point === cursor.point) at = i
    cursor = stops[at < 0 ? (step > 0 ? 0 : stops.length - 1) : (at + step + stops.length) % stops.length]
  }
  function reveal(item) {   // scrolls the wide view so the card with the cursor shows
    const bar = scrollArea.ScrollBar.vertical, h = Math.max(1, column.height)
    const top = item.mapToItem(column, 0, 0).y / h, bottom = top + item.height / h
    if (top < bar.position) bar.position = top
    else if (bottom > bar.position + bar.size) bar.position = Math.min(1 - bar.size, bottom - bar.size)
  }

  // The LEDs show what a drafted curve would light at the current temperatures (the engine's cc_preview).
  function previewDraft(channel) {
    const fan = fanByChannel(channel)
    if (!fan) return
    const d = draftOf(fan)
    service.ccSend({ cmd: "cc_preview", fan: channel, graphs: d.graphs, offset: d.offset })
  }

  // ---- Setup's FANS: CoolerControl presets as Modes, and each role's tuning ----
  readonly property var presetNames: ["Silent", "Balanced", "Performance"]
  readonly property var roleNames: ["cpu", "intake", "exhaust"]
  readonly property var roles: service && service.roles ? service.roles : ({})
  // The presets a Thermal RGB Mode is named for ("Thermal RGB · CPU Silent · Case Balanced"), or none.
  // Without one, the preset the role's profile was generated for ("CPU Cooler (Performance)").
  readonly property var activePresets: {
    const m = /^Thermal RGB \u00b7 CPU (\w+) \u00b7 Case (\w+)$/.exec(cc.mode || "")
    if (m) return { cpu: m[1], case: m[2] }
    const tail = /\((Silent|Balanced|Performance)\)$/
    const c = roles.cpu ? tail.exec(roles.cpu.profile) : null, k = roles.intake ? tail.exec(roles.intake.profile) : null
    return { cpu: c ? c[1] : "", case: k ? k[1] : "" }
  }
  property string tuneRole: "cpu"
  // Tuning not applied yet, for tuneRole: { fields: {...}, smoothing: seconds or undefined, pressure: points or undefined }.
  property var tuneDraft: ({ fields: {}, smoothing: undefined, pressure: undefined })
  property int holdDuty: 60
  readonly property var roleNow: roles[tuneRole] || null
  function tuneValue(key) {
    if (tuneDraft.fields[key] !== undefined) return tuneDraft.fields[key]
    return roleNow ? roleNow.function[key] : null
  }
  readonly property int smoothingNow: tuneDraft.smoothing !== undefined ? tuneDraft.smoothing : roleNow ? roleNow.smoothing : 0
  // Positive pressure is how far the exhaust runs below the intake curve.
  readonly property int pressureNow: tuneDraft.pressure !== undefined ? tuneDraft.pressure
    : roles.exhaust && roles.exhaust.offset !== null ? -roles.exhaust.offset : 0
  readonly property bool tuneEdited: Object.keys(tuneDraft.fields).length > 0 || tuneDraft.smoothing !== undefined
    || tuneDraft.pressure !== undefined
  onTuneRoleChanged: tuneDraft = ({ fields: {}, smoothing: undefined, pressure: undefined })
  function setTune(key, value) {
    const fields = Object.assign({}, tuneDraft.fields)
    if (roleNow && roleNow.function[key] === value) delete fields[key]
    else fields[key] = value
    tuneDraft = { fields: fields, smoothing: tuneDraft.smoothing, pressure: tuneDraft.pressure }
  }
  function stepTune(key, dir, big, step, lo, hi) {
    const v = Number(tuneValue(key) || 0) + dir * (big ? step * 5 : step)
    setTune(key, Math.round(Math.max(lo, Math.min(hi, v)) * 10) / 10)
  }
  // Max step down 0 is "same as up": CoolerControl mirrors the up steps while step_size_min_decreasing is 0.
  function stepDown(dir, big) {
    const v = Math.max(0, Math.min(100, Number(tuneValue("step_size_max_decreasing") || 0) + dir * (big ? 25 : 5)))
    setTune("step_size_max_decreasing", v)
    setTune("step_size_min_decreasing", v === 0 ? 0 : Math.min(v, 2))
  }
  readonly property var smoothingSteps: [0, 2, 4, 8, 15, 30, 60]
  function stepSmoothing(dir) {
    let i = smoothingSteps.indexOf(smoothingNow)
    if (i < 0) i = 0
    const v = smoothingSteps[Math.max(0, Math.min(smoothingSteps.length - 1, i + dir))]
    const now = roleNow ? roleNow.smoothing : 0
    tuneDraft = { fields: tuneDraft.fields, smoothing: v === now ? undefined : v, pressure: tuneDraft.pressure }
  }
  function stepPressure(dir, big) {
    const v = Math.max(-50, Math.min(50, pressureNow + dir * (big ? 5 : 1)))
    const now = roles.exhaust && roles.exhaust.offset !== null ? -roles.exhaust.offset : 0
    tuneDraft = { fields: tuneDraft.fields, smoothing: tuneDraft.smoothing, pressure: v === now ? undefined : v }
    const fan = fanByChannel("fan4")
    if (fan) service.ccSend({ cmd: "cc_preview", fan: "fan4", graphs: livePoints(fan), offset: [[50, -v]] })
  }
  function askTune() {
    const parts = []
    for (const k in tuneDraft.fields)
      if (k !== "step_size_min_decreasing") parts.push(strings.t("tune." + k) + " " + tuneLabel(k, tuneDraft.fields[k]))
    if (tuneDraft.smoothing !== undefined) parts.push(strings.t("tune.smoothing") + " " + smoothingLabel(tuneDraft.smoothing))
    if (tuneDraft.pressure !== undefined) parts.push(strings.t("tune.pressure") + " " + pressureLabel(tuneDraft.pressure))
    confirmKind = "tune"
    confirmMessage = strings.t("confirm.tune").arg(strings.t("role." + tuneRole)).arg(parts.join(", "))
    confirmOpen = true
  }
  function askPreset(cpu, kase) {
    confirmKind = "preset"
    pendingPreset = { cpu: cpu, case: kase }
    confirmMessage = strings.t("confirm.preset").arg(cpu).arg(kase)
    confirmOpen = true
  }
  property var pendingPreset: null
  function tuneLabel(key, v) {
    if (v === null || v === undefined) return "--"
    if (typeof v === "boolean") return strings.t(v ? "tune.on" : "tune.off")
    if (key === "response_delay") return strings.t("tune.seconds").arg(Commons.I18n.formatNumber(v))
    if (key === "deviance") return strings.t("tune.degrees").arg(Commons.I18n.formatNumber(v))
    if (key === "step_size_max_decreasing" && v === 0) return strings.t("tune.same_as_up")
    return strings.t("popup.percent").arg(Commons.I18n.formatNumber(v))
  }
  function smoothingLabel(v) { return v === 0 ? strings.t("tune.off") : strings.t("tune.seconds").arg(Commons.I18n.formatNumber(v)) }
  function pressureLabel(v) {
    return strings.t(v > 0 ? "tune.positive" : v < 0 ? "tune.negative" : "tune.neutral").arg(Commons.I18n.formatNumber(Math.abs(v)))
  }

  // Palette per preset: each Thermal RGB Mode remembers the case palette last used under it.
  readonly property string modeName: cc.mode || ""
  readonly property string casePaletteNow: service ? service.casePalette : ""
  function rememberPalette() {
    if (!settings.presetPalette || modeName === "" || casePaletteNow === "") return
    const map = Object.assign({}, settings.presetPalettes || {})
    if (map[modeName] === casePaletteNow) return
    map[modeName] = casePaletteNow
    saveSettings({ presetPalettes: map })
  }
  onModeNameChanged: {
    const stored = settings.presetPalette && settings.presetPalettes ? settings.presetPalettes[modeName] : undefined
    if (stored !== undefined && stored !== casePaletteNow) saveSettings({ palette: stored })
    else rememberPalette()
  }
  onCasePaletteNowChanged: rememberPalette()

  // Apply asks the engine what it would write, then asks you; restore asks you first too.
  property bool confirmOpen: false
  property string confirmKind: ""
  property string confirmChannel: ""
  property string confirmMessage: ""
  property int planId: 0
  property bool waitingPlan: false
  property string planError: ""
  function askApply(fan) {
    if (!fan || !edited(fan) || !canEdit) return
    const d = draftOf(fan)
    planId += 1
    waitingPlan = true
    confirmChannel = fan.channel
    service.ccSend({ cmd: "cc_plan", id: planId, fan: fan.channel, graphs: d.graphs, offset: d.offset })
  }
  function askRestore() {
    confirmKind = "restore"
    confirmMessage = strings.t("confirm.restore")
    confirmOpen = true
  }
  function closeConfirm() {
    confirmOpen = false
    keyCatcher.forceActiveFocus()
  }
  function confirmAccepted() {
    if (confirmKind === "apply") {
      const fan = fanByChannel(confirmChannel), d = fan ? draftOf(fan) : null
      if (d) service.ccSend({ cmd: "cc_apply", fan: confirmChannel, graphs: d.graphs, offset: d.offset })
    } else if (confirmKind === "restore") {
      service.ccSend({ cmd: "cc_restore" })
      drafts = ({})
      tuneDraft = ({ fields: {}, smoothing: undefined, pressure: undefined })
    } else if (confirmKind === "preset" && pendingPreset) {
      service.ccSend({ cmd: "cc_preset", cpu: pendingPreset.cpu, case: pendingPreset.case })
    } else if (confirmKind === "tune") {
      const fields = tuneDraft.fields
      if (Object.keys(fields).length > 0 || tuneDraft.smoothing !== undefined)
        service.ccSend({ cmd: "cc_tune", role: tuneRole, fields: fields,
                         smoothing: tuneDraft.smoothing === undefined ? null : tuneDraft.smoothing })
      if (tuneDraft.pressure !== undefined) service.ccSend({ cmd: "cc_pressure", pressure: tuneDraft.pressure })
      tuneDraft = ({ fields: {}, smoothing: undefined, pressure: undefined })
    }
    closeConfirm()
  }
  onConfirmOpenChanged: if (confirmOpen) { confirmDialog.selectedIndex = 0; confirmDialog.forceActiveFocus() }
  readonly property real cardWidth: (scrollArea.availableWidth - 2 * cardGap) / 3

  // ---- colour math (mirrors engine.py: rgb, hsv, oklch) ----
  function hex(r, g, b) {
    return "#" + [r, g, b].map(function(v) { return ("0" + Math.max(0, Math.min(255, Math.round(v))).toString(16)).slice(-2) }).join("")
  }
  function parseRgb(h) {
    return [parseInt(h.substr(1, 2), 16), parseInt(h.substr(3, 2), 16), parseInt(h.substr(5, 2), 16)]
  }
  function rgbToHsv(r, g, b) {
    r /= 255; g /= 255; b /= 255
    var mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn, h = 0
    if (d > 1e-6) {
      if (mx === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6
      else if (mx === g) h = ((b - r) / d + 2) / 6
      else h = ((r - g) / d + 4) / 6
    }
    return [h, mx === 0 ? 0 : d / mx, mx]
  }
  function hsvToRgb(h, s, v) {
    h = ((h % 1) + 1) % 1
    var i = Math.floor(h * 6), f = h * 6 - i, p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s)
    var m = [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][i % 6]
    return [Math.round(m[0] * 255), Math.round(m[1] * 255), Math.round(m[2] * 255)]
  }
  function srgbToLin(c) { c /= 255; return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4) }
  function linToSrgb(c) {
    c = Math.max(0, Math.min(1, c))
    return Math.max(0, Math.min(255, Math.round((c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055) * 255)))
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
    var d = ((h1 - h0 + period / 2) % period + period) % period - period / 2
    return ((h0 + d * f) % period + period) % period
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
  function paletteAt(x) { return sample(palettes[service ? service.casePalette : "hue"], x) }

  // ---- popup navigation & composer state ----
  property string activeTab: "overview"   // "overview" | "compose" | "setup"
  property string cName: ""
  property string cSpace: "oklch"
  property var cStops: []                 // [[position 0..1, "#rrggbb"], ...], first at 0, last at 1
  property int cSel: -1
  property string cLed: "case"
  property string cError: ""
  readonly property bool cMiddle: cSel > 0 && cSel < cStops.length - 1
  readonly property var cHsv: {
    if (cSel >= 0 && cSel < cStops.length && cStops[cSel]) {
      const rgb = parseRgb(cStops[cSel][1])
      return rgbToHsv(rgb[0], rgb[1], rgb[2])
    }
    return [0, 1, 1]
  }
  // Stops are stored 0..1 and shown in the units of the previewed LED's source, as mystic-sync's composer did:
  // degrees or load across its range, fan duty from the curve's floor, and % of range for hottest/busiest/off.
  readonly property string cSource: service ? (cLed === "gpu" ? service.gpuSource : service.caseSource) : ""
  readonly property var cRange: service && service.ranges[cSource] !== undefined ? service.ranges[cSource] : null
  // A fan role's source spans that role's curve (cpu-fans, exhaust-fans); fans and gpu-curve span the intake's floor.
  readonly property var cRoleRange: {
    const role = { "cpu-fans": "cpu", "exhaust-fans": "exhaust" }[cSource]
    return role && service && service.roles[role] ? service.roles[role].range : null
  }
  readonly property string cUnit: cRange ? (cSource.indexOf("temp") >= 0 ? "temp" : "load")
    : (cSource === "fans" || cSource === "gpu-curve" || cRoleRange) ? "duty" : "range"
  readonly property var cSpan: cRange ? cRange : cRoleRange ? cRoleRange : (cUnit === "duty" ? [service.floor, 100] : [0, 100])
  // The lowest and highest reading the engine has seen for this source since it started.
  readonly property var cSeen: cRange && service.seen[cSource] !== undefined ? service.seen[cSource] : null
  function valueLabel(v) {
    return strings.t("composer.unit." + cUnit).arg(Commons.I18n.formatNumber(Math.round(v)))
  }
  function posLabel(p) {
    return valueLabel(cSpan[0] + p * (cSpan[1] - cSpan[0]))
  }
  function saveRange(lo, hi) {
    var ranges = JSON.parse(JSON.stringify(settings.ranges || {}))
    ranges[cSource] = [lo, hi]
    saveSettings({ ranges: ranges })
  }
  function saveHeader(name, route) {
    var headers = JSON.parse(JSON.stringify(settings.headers || {}))
    headers[name] = route
    saveSettings({ headers: headers })
  }

  function loadPalette(name, forceDuplicate) {
    var pal = palettes[name]
    if (!pal) return
    var stops = Array.isArray(pal) ? pal : pal.stops
    cStops = stops.map(function(s) { return [s[0], s[1]] })
    cSpace = pal.space || "oklch"
    cName = (forceDuplicate || builtinPalettes.indexOf(name) >= 0) ? (name + "-2").slice(0, 24) : name
    if (typeof nameField !== "undefined") nameField.text = cName
    cError = ""
    select(-1)
  }
  function syncHexField() {
    if (typeof hexField === "undefined") return
    if (cSel >= 0 && cSel < cStops.length && cStops[cSel]) hexField.text = cStops[cSel][1]
  }
  function select(i) {
    cSel = i
    syncHexField()
    pushPreview()
  }
  function pushPreview() {
    if (service) service.preview(cLed, opened && activeTab === "compose" && cSel >= 0 && cStops[cSel] ? cStops[cSel][1] : "")
  }
  function editStop(i, pos, color, fromHexInput) {
    var s = cStops.slice()
    s[i] = [pos, color]
    cStops = s
    if (!fromHexInput) syncHexField()
    pushPreview()
  }
  function setHsv(h, s, v) {
    if (cSel < 0 || !cStops[cSel]) return
    var rgb = hsvToRgb(h, s, v)
    editStop(cSel, cStops[cSel][0], hex(rgb[0], rgb[1], rgb[2]))
  }
  function addStopAt(pos) {
    if (cStops.length >= 8) return
    var p = Math.round(Math.max(0.02, Math.min(0.98, pos)) * 100) / 100
    var idx = cStops.length - 1
    for (let k = 1; k < cStops.length; k++) {
      if (p < cStops[k][0]) { idx = k; break }
    }
    var col = sample({ space: cSpace, stops: cStops }, p)
    var next = cStops.slice()
    next.splice(idx, 0, [p, col])
    cStops = next
    select(idx)
  }
  function removeStopAt(idx) {
    if (idx <= 0 || idx >= cStops.length - 1) return
    var s = cStops.slice()
    s.splice(idx, 1)
    cStops = s
    select(-1)
  }
  function savePalette() {
    if (!/^[a-z0-9-]{1,24}$/.test(cName) || builtinPalettes.indexOf(cName) >= 0) {
      cError = strings.t("composer.bad_name")
      return
    }
    var custom = settings.palettes && typeof settings.palettes === "object" ? JSON.parse(JSON.stringify(settings.palettes)) : {}
    if (custom[cName] === undefined && Object.keys(custom).length >= maxCustomPalettes) {
      cError = strings.t("composer.too_many")
      return
    }
    custom[cName] = { space: cSpace, stops: cStops }
    cError = ""
    saveSettings({ palettes: custom, palette: cName })
    activeTab = "overview"
    select(-1)
  }
  function deletePalette() {
    var custom = JSON.parse(JSON.stringify(settings.palettes || {}))
    delete custom[cName]
    cError = ""
    saveSettings({
      palettes: custom,
      palette: settings.palette === cName ? "hue" : settings.palette,
      gpuPalette: settings.gpuPalette === cName ? "" : settings.gpuPalette
    })
    activeTab = "overview"
    select(-1)
  }

  onOpenedChanged: {
    if (!opened) { activeTab = "overview"; select(-1); keySheet = false; cursor = null; confirmOpen = false }
    else if (typeof sparkline !== "undefined") sparkline.requestPaint()
  }
  onActiveTabChanged: {
    if (activeTab === "compose") {
      if (service) loadPalette(service.casePalette, false)
    } else {
      select(-1)
    }
    if (activeTab === "overview" && typeof sparkline !== "undefined") sparkline.requestPaint()
    scrollArea.ScrollBar.vertical.position = 0
    // A field clicked on the last tab is hidden now, and would keep the keyboard from the tab keys.
    if (opened) keyCatcher.forceActiveFocus()
  }

  onExpandedChanged: {
    cursor = null
    scrollArea.ScrollBar.vertical.position = 0
    if (opened) keyCatcher.forceActiveFocus()
  }

  Connections {
    target: root.service
    function onCcPlanChanged() {
      const p = root.service.ccPlan
      if (!root.waitingPlan || !p || p.id !== root.planId) return
      root.waitingPlan = false
      root.planError = p.error
      if (p.error !== "") return
      const fan = root.fanByChannel(p.fan), label = fan ? fan.label : p.fan, parts = []
      if (p.copies.length)
        parts.push(strings.t("confirm.copies").arg(label).arg(p.copies.join(", ")).arg(p.others.join(", ")))
      if (p.edits.length) parts.push(strings.t("confirm.edits").arg(p.edits.join(", ")).arg(label))
      root.confirmKind = "apply"
      root.confirmMessage = parts.join(" ")
      root.confirmOpen = true
    }
  }

  Connections {
    target: root.service
    function onHistoryChanged() {
      if (root.opened && root.activeTab === "overview" && typeof sparkline !== "undefined")
        sparkline.requestPaint()
    }
  }

  // A section's first row, as omarchy.monitor draws them: glyph and small-caps label left, its value right.
  component SectionHeader: Item {
    id: sectionHeader
    property string icon
    property string text
    property string value
    default property alias trailing: trailingRow.data
    width: parent.width
    implicitHeight: Math.max(headerLabel.implicitHeight, trailingRow.implicitHeight)
    Row {
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(6)
      Text {
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        color: Qt.darker(root.popupText, 1.4)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        text: sectionHeader.icon
      }
      PanelSectionHeader {
        id: headerLabel
        anchors.verticalCenter: parent.verticalCenter
        text: sectionHeader.text
        foreground: root.popupText
        fontFamily: Style.font.family
      }
    }
    Row {
      id: trailingRow
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(8)
      Text {
        visible: sectionHeader.value !== ""
        textFormat: Text.PlainText
        color: Qt.darker(root.popupText, 1.4)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: true
        text: sectionHeader.value
      }
    }
  }

  // A setting stepped with − and + (right-click: a bigger step), its value between them.
  component StepRow: Item {
    id: stepRow
    property string label
    property string value
    property bool active: true
    signal stepped(int dir, bool big)
    width: parent.width
    height: Math.max(stepLabel.implicitHeight, stepButtons.implicitHeight)
    Text {
      id: stepLabel
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      width: parent.width - stepButtons.width - Style.space(6)
      elide: Text.ElideRight
      textFormat: Text.PlainText
      color: root.popupText
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
      text: stepRow.label
    }
    Row {
      id: stepButtons
      anchors.right: parent.right
      spacing: Style.space(4)
      Button {
        text: "−"
        bordered: true
        foreground: root.popupText
        enabled: stepRow.active
        onClicked: stepRow.stepped(-1, false)
        onRightClicked: stepRow.stepped(-1, true)
      }
      Text {
        anchors.verticalCenter: parent.verticalCenter
        width: Style.space(84)
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        textFormat: Text.PlainText
        color: root.popupText
        font.family: Style.font.family
        font.pixelSize: Style.font.bodySmall
        font.bold: true
        text: stepRow.value
      }
      Button {
        text: "+"
        bordered: true
        foreground: root.popupText
        enabled: stepRow.active
        onClicked: stepRow.stepped(1, false)
        onRightClicked: stepRow.stepped(1, true)
      }
    }
  }

  component ToggleRow: Item {
    id: toggleRow
    property string label
    property bool checked
    property bool active: true
    signal flipped(bool to)
    width: parent.width
    height: Math.max(toggleLabel.implicitHeight, toggleSwitch.implicitHeight)
    Text {
      id: toggleLabel
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      width: parent.width - toggleSwitch.width - Style.space(6)
      elide: Text.ElideRight
      textFormat: Text.PlainText
      color: root.popupText
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
      text: toggleRow.label
    }
    ToggleSwitch {
      id: toggleSwitch
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      enabled: toggleRow.active
      checked: toggleRow.checked
      onToggled: toggleRow.flipped(!checked)
    }
  }

  // Equal-width choices, as omarchy.monitor's scale and refresh rate grids.
  component ChoiceGrid: Grid {
    id: choices
    property var values: []
    property string labelPrefix
    property string current
    signal picked(string value)
    readonly property real cellWidth: (width - spacing * (columns - 1)) / columns
    width: parent.width
    spacing: Style.spacing.xs
    Repeater {
      model: choices.values
      Button {
        required property string modelData
        width: choices.cellWidth
        text: strings.t(choices.labelPrefix + modelData)
        bordered: true
        foreground: root.popupText
        selected: choices.current === modelData
        onClicked: choices.picked(modelData)
      }
    }
  }

  // A fan's CoolerControl curves, duty against 20-100 °C, after the fork's CurveGraph: a CPU-driven curve in the
  // text colour and a GPU-driven one in the warning colour, as in TEMPERATURE, each with a dot where its sensor is
  // now. Editable, its points are handles: drag one, and a point dragged past its neighbours pushes them (Curve.js).
  component CurveChart: Canvas {
    id: chart
    property var graphs: []
    property var offset: null
    property real grow: 1
    property bool editable: false
    property int cursorGraph: -1
    property int cursorPoint: -1
    signal pointMoved(int graph, int point, real temp, real duty)
    signal pointPicked(int graph, int point)
    readonly property real lo: 20
    readonly property real hi: 100
    property int dragGraph: -1
    property int dragPoint: -1
    readonly property int tipGraph: dragGraph >= 0 ? dragGraph : cursorGraph
    readonly property int tipPoint: dragGraph >= 0 ? dragPoint : cursorPoint
    function px(t) { return (Math.max(lo, Math.min(hi, t)) - lo) / (hi - lo) * width }
    function py(d) { return height - 2 - Math.max(0, Math.min(100, d)) / 100 * (height - 4) }
    function interp(points, t) {   // engine.py interp: linear, clamped at both ends
      if (t <= points[0][0]) return points[0][1]
      for (let i = 1; i < points.length; i++)
        if (t <= points[i][0]) {
          const a = points[i - 1], b = points[i]
          return b[0] > a[0] ? a[1] + (b[1] - a[1]) * (t - a[0]) / (b[0] - a[0]) : b[1]
        }
      return points[points.length - 1][1]
    }
    function temp(source) {
      if (!root.service) return null
      return source === "cpu" ? root.service.cpu : source === "gpu" ? root.service.gpu : null
    }
    function pointAt(x, y) {
      let best = null, bestD = Style.space(12)
      for (let g = 0; g < graphs.length; g++)
        for (let p = 0; p < graphs[g].points.length; p++) {
          const pt = graphs[g].points[p], d = Math.hypot(x - px(pt[0]), y - py(pt[1]))
          if (d <= bestD) { best = [g, p]; bestD = d }
        }
      return best
    }
    onGraphsChanged: requestPaint()
    onGrowChanged: requestPaint()
    onWidthChanged: requestPaint()
    onEditableChanged: requestPaint()
    onTipPointChanged: requestPaint()
    onTipGraphChanged: requestPaint()
    onPaint: {
      const ctx = getContext("2d")
      ctx.clearRect(0, 0, width, height)
      ctx.fillStyle = Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.06)
      ctx.fillRect(0, 0, width, height)
      ctx.strokeStyle = Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.14)
      ctx.lineWidth = 1
      for (const d of [25, 50, 75]) {
        const y = Math.round(chart.py(d)) + 0.5
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(chart.width, y); ctx.stroke()
      }
      for (let gi = 0; gi < chart.graphs.length; gi++) {
        const g = chart.graphs[gi]
        const col = g.source === "gpu" ? Commons.Color.warning : root.popupText
        const pts = g.points
        ctx.strokeStyle = col
        ctx.lineWidth = 1.6
        ctx.beginPath()
        ctx.moveTo(0, chart.py(pts[0][1]))
        for (const p of pts) ctx.lineTo(chart.px(p[0]), chart.py(p[1]))
        ctx.lineTo(chart.width, chart.py(pts[pts.length - 1][1]))
        ctx.stroke()
        if (chart.editable) {
          for (let pi = 0; pi < pts.length; pi++) {
            const hot = gi === chart.tipGraph && pi === chart.tipPoint
            ctx.beginPath()
            ctx.arc(chart.px(pts[pi][0]), chart.py(pts[pi][1]), Style.space(hot ? 5 : 3), 0, Math.PI * 2)
            ctx.fillStyle = hot ? Commons.Color.accent : Commons.Color.popups.background
            ctx.fill()
            ctx.lineWidth = 1.4
            ctx.strokeStyle = hot ? Commons.Color.accent : col
            ctx.stroke()
          }
        }
        const t = chart.temp(g.source)
        if (t === null || t === undefined) continue
        const x = Math.round(chart.px(t)) + 0.5
        ctx.strokeStyle = Qt.rgba(col.r, col.g, col.b, 0.45)
        ctx.lineWidth = 1
        ctx.setLineDash([3, 3])
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, chart.height); ctx.stroke()
        ctx.setLineDash([])
        ctx.fillStyle = col
        ctx.beginPath()
        ctx.arc(x, chart.py(chart.interp(pts, t) * chart.grow), Style.space(3), 0, Math.PI * 2)
        ctx.fill()
      }
    }
    MouseArea {
      anchors.fill: parent
      enabled: chart.editable
      hoverEnabled: true
      preventStealing: true   // a drag is the chart's from the first pixel, inside the scrolling wide view
      cursorShape: containsMouse && chart.pointAt(mouseX, mouseY) !== null ? Qt.SizeAllCursor : Qt.ArrowCursor
      onPressed: function(mouse) {
        const hit = chart.pointAt(mouse.x, mouse.y)
        if (!hit) { mouse.accepted = false; return }
        chart.dragGraph = hit[0]
        chart.dragPoint = hit[1]
        chart.pointPicked(hit[0], hit[1])
      }
      onPositionChanged: function(mouse) {
        if (chart.dragGraph < 0) return
        chart.pointMoved(chart.dragGraph, chart.dragPoint, chart.lo + mouse.x / chart.width * (chart.hi - chart.lo),
                         (chart.height - 2 - mouse.y) / (chart.height - 4) * 100)
      }
      onReleased: { chart.dragGraph = -1; chart.dragPoint = -1 }
      onCanceled: { chart.dragGraph = -1; chart.dragPoint = -1 }
    }
    Text {
      anchors.left: parent.left
      anchors.top: parent.top
      anchors.margins: Style.space(3)
      textFormat: Text.PlainText
      color: Qt.darker(root.popupText, 1.6)
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
      text: strings.t("cards.axis")
    }
    Text {   // an overlay's offset, which the drawn curves don't include
      visible: chart.offset !== null && chart.offset !== undefined
      anchors.right: parent.right
      anchors.top: parent.top
      anchors.margins: Style.space(3)
      textFormat: Text.PlainText
      color: root.popupText
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
      font.bold: true
      text: !visible ? "" : chart.offset.length === 1
        ? strings.t("cards.offset").arg(Commons.I18n.formatNumber(chart.offset[0][1]))
        : strings.t("cards.offset_curve")
    }
    Rectangle {   // the point being dragged or under the keyboard cursor, in numbers
      readonly property var pt: chart.tipGraph >= 0 && chart.tipGraph < chart.graphs.length
        && chart.tipPoint < chart.graphs[chart.tipGraph].points.length ? chart.graphs[chart.tipGraph].points[chart.tipPoint] : null
      visible: pt !== null && chart.editable
      x: pt ? Math.max(0, Math.min(chart.width - width, chart.px(pt[0]) - width / 2)) : 0
      y: pt ? (chart.py(pt[1]) - height - Style.space(8) < 0 ? chart.py(pt[1]) + Style.space(8) : chart.py(pt[1]) - height - Style.space(8)) : 0
      width: tipText.implicitWidth + Style.space(8)
      height: tipText.implicitHeight + Style.space(4)
      radius: Style.space(3)
      color: Commons.Color.popups.background
      border.width: 1
      border.color: Commons.Color.accent
      Text {
        id: tipText
        anchors.centerIn: parent
        textFormat: Text.PlainText
        color: root.popupText
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: true
        text: parent.pt ? strings.t("cards.point").arg(Commons.I18n.formatNumber(parent.pt[0]))
          .arg(Commons.I18n.formatNumber(parent.pt[1])) : ""
      }
    }
  }

  // One fan in the wide view, after the fork's FanCard: duty, rpm and what CoolerControl drives it by, its rpm over the
  // last minute, and its curves, editable with a token; an edit stays a draft here until Apply.
  component FanCard: Rectangle {
    id: card
    required property string modelData
    readonly property var fan: root.fanByLabel(modelData) || ({ label: modelData, rpm: null, duty: null })
    readonly property bool firmware: fan.graphs === undefined   // the GPU fan follows the card's own curve
    readonly property bool isEdited: !firmware && root.edited(fan)
    readonly property bool hasCursor: !firmware && root.cursor !== null && root.cursor.channel === fan.channel
    readonly property var draft: firmware ? null : root.draftOf(fan)
    readonly property var history: root.service && root.service.rpmHistory[modelData] ? root.service.rpmHistory[modelData] : []
    readonly property color dim: Qt.darker(root.popupText, 1.4)
    // Fills from 0 each time the panel opens, as battle-station's rings do.
    property real grow: root.opened ? 1 : 0
    Behavior on grow { NumberAnimation { duration: Style.duration(400); easing.type: Easing.OutCubic } }
    onHistoryChanged: rpmLine.requestPaint()
    onHasCursorChanged: if (hasCursor) root.reveal(card)
    width: root.cardWidth
    height: cardBody.implicitHeight + Style.space(20)
    radius: Style.cornerRadius
    color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.04)
    border.width: hasCursor || isEdited ? 2 : 1
    border.color: fan.stalled ? button.activeColor : fan.lagging ? Commons.Color.warning
      : hasCursor || isEdited ? Commons.Color.accent : Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.15)

    Column {
      id: cardBody
      x: Style.space(10)
      y: Style.space(10)
      width: parent.width - Style.space(20)
      spacing: Style.space(6)

      Item {
        width: parent.width
        height: Math.max(nameText.implicitHeight, dutyText.implicitHeight)
        Text {
          id: nameText
          anchors.left: parent.left
          anchors.verticalCenter: parent.verticalCenter
          width: parent.width - dutyText.implicitWidth - Style.space(6)
          elide: Text.ElideRight
          textFormat: Text.PlainText
          color: root.popupText
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          text: card.fan.label
        }
        Text {
          id: dutyText
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          color: root.popupText
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          font.bold: true
          text: card.fan.duty === null ? "--"
            : strings.t("popup.percent").arg(Commons.I18n.formatNumber(Math.round(card.fan.duty * card.grow)))
        }
      }

      Rectangle {
        width: parent.width
        height: Style.space(3)
        radius: height / 2
        color: root.subtleFill
        Rectangle {
          height: parent.height
          radius: parent.radius
          width: parent.width * Math.max(0, Math.min(1, (card.fan.duty === null ? 0 : card.fan.duty) / 100)) * card.grow
          color: card.fan.stalled ? button.activeColor : root.popupText
        }
      }

      Text {
        width: parent.width
        elide: Text.ElideRight
        textFormat: Text.PlainText
        color: card.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        readonly property string rpm: Commons.I18n.formatNumber(card.fan.rpm === null ? 0 : card.fan.rpm)
        text: card.fan.target === undefined || card.fan.target === null ? strings.t("cards.rpm").arg(rpm)
          : strings.t("cards.rpm_target").arg(rpm).arg(Commons.I18n.formatNumber(card.fan.target))
      }

      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        color: card.fan.stalled ? button.activeColor : card.fan.lagging ? Commons.Color.warning
          : card.isEdited || root.cc.identify === card.fan.channel ? Commons.Color.accent : card.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: card.fan.stalled === true || card.fan.lagging === true || card.isEdited
        text: card.fan.stalled ? strings.t("popup.fan.stalled")
          : card.fan.lagging ? strings.t("cards.lagging")
          : root.cc.identify === card.fan.channel ? strings.t("cards.identifying")
          : card.isEdited ? strings.t("cards.edited")
          : card.firmware ? strings.t("cards.firmware") : card.fan.profile
      }

      Text {
        visible: !card.firmware && card.fan.shared_with.length > 0
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        color: card.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        text: visible ? strings.t("cards.shared").arg(card.fan.shared_with.join(", ")) : ""
      }

      Canvas {                 // rpm over the last minute, scaled to its own peak
        id: rpmLine
        width: parent.width
        height: Style.space(30)
        onPaint: {
          const ctx = getContext("2d")
          ctx.clearRect(0, 0, width, height)
          const h = card.history
          if (h.length < 2) return
          const top = Math.max(500, Math.max.apply(null, h) * 1.15)
          ctx.strokeStyle = Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.7)
          ctx.lineWidth = 1.4
          ctx.beginPath()
          for (let i = 0; i < h.length; i++) {
            const x = i / (h.length - 1) * width, y = height - 1 - h[i] / top * (height - 2)
            if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y)
          }
          ctx.stroke()
        }
      }

      CurveChart {
        visible: !card.firmware
        width: parent.width
        height: Style.space(84)
        graphs: card.firmware ? [] : root.shownGraphs(card.fan)
        offset: card.draft ? card.draft.offset : null
        grow: card.grow
        editable: root.canEdit && !card.firmware
        cursorGraph: card.hasCursor ? root.cursor.graph : -1
        cursorPoint: card.hasCursor ? root.cursor.point : -1
        onPointPicked: function(graph, point) { root.cursor = { channel: card.fan.channel, graph: graph, point: point } }
        onPointMoved: function(graph, point, temp, duty) { root.movePoint(card.fan.channel, graph, point, temp, duty) }
      }

      Item {                   // an overlay's fixed offset, in steps of 1 (right-click: 5)
        visible: !card.firmware && card.draft !== null && card.draft.offset !== null && card.draft.offset.length === 1
        width: parent.width
        height: offsetRow.implicitHeight
        Text {
          anchors.left: parent.left
          anchors.verticalCenter: parent.verticalCenter
          width: parent.width - offsetRow.width - Style.space(6)
          elide: Text.ElideRight
          textFormat: Text.PlainText
          color: card.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          text: strings.t("cards.offset_label")
        }
        Row {
          id: offsetRow
          anchors.right: parent.right
          spacing: Style.space(4)
          Button {
            text: "−"
            bordered: true
            foreground: root.popupText
            enabled: root.canEdit
            onClicked: root.stepOffset(card.fan, -1)
            onRightClicked: root.stepOffset(card.fan, -5)
          }
          Text {
            anchors.verticalCenter: parent.verticalCenter
            width: Style.space(44)
            horizontalAlignment: Text.AlignHCenter
            textFormat: Text.PlainText
            color: root.popupText
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
            font.bold: true
            text: card.draft && card.draft.offset && card.draft.offset.length === 1
              ? strings.t("popup.percent").arg(Commons.I18n.formatNumber(card.draft.offset[0][1])) : ""
          }
          Button {
            text: "+"
            bordered: true
            foreground: root.popupText
            enabled: root.canEdit
            onClicked: root.stepOffset(card.fan, 1)
            onRightClicked: root.stepOffset(card.fan, 5)
          }
        }
      }

      Flow {
        visible: !card.firmware && root.cc.auth === "ok"
        width: parent.width
        spacing: Style.space(4)
        Button {
          visible: card.isEdited
          text: strings.t("cards.apply")
          iconText: "󰄬"
          bordered: true
          foreground: root.popupText
          enabled: root.canEdit
          onClicked: root.askApply(card.fan)
        }
        Button {
          visible: card.isEdited
          text: strings.t("cards.discard")
          iconText: "󰑐"
          foreground: root.popupText
          onClicked: root.discard(card.fan.channel)
        }
        Button {
          text: strings.t("cards.identify")
          iconText: "󰈐"
          foreground: root.popupText
          enabled: root.canEdit && root.cc.identify === ""
          onClicked: root.service.ccSend({ cmd: "cc_identify", fan: card.fan.channel })
        }
      }
    }
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Commons.ShellIpc {
    target: root.ipcTarget
    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.toggle() }
    function pause(): string { root.saveSettings({ enabled: false }); return "ok" }
    function resume(): string { root.saveSettings({ enabled: true }); return "ok" }
    function togglePause(): string { root.saveSettings({ enabled: !root.setting("enabled", true) }); return "ok" }
    function lightsOff(): string { root.saveSettings({ lightsOff: !root.setting("lightsOff", false) }); return "ok" }
    function status(): string {
      const s = root.service ? root.service.status : {}
      return JSON.stringify({ enabled: s.enabled, cpu: s.cpu, gpu: s.gpu, cpu_load: s.cpu_load, gpu_load: s.gpu_load,
                              case: s.case, gpu_led: s.gpu_led, lights_off: s.lights_off, health: s.health,
                              fans: s.fans, gpu_fan: s.gpu_fan, cc: s.cc, roles: s.roles })
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    foreground: root.ink
    active: root.warn
    text: root.vertical ? "" : root.glyph + (root.hotText === "" ? "" : " " + root.hotText)
    labelVisible: !root.vertical
    hasVisualContent: true
    fixedHeight: root.vertical ? root.verticalLines.length * Style.bar.iconSlot : -1
    tooltipText: {
      if (!root.service || root.service.cpu === null || root.service.gpu === null)
        return strings.t("bar.tooltip.missing")
      var intake = root.service.fans.length > 2 && root.service.fans[2].duty !== null ? root.service.fans[2].duty : 0
      var base = strings.t("bar.tooltip")
        .arg(Commons.I18n.formatNumber(Math.round(root.service.cpu)))
        .arg(Commons.I18n.formatNumber(Math.round(root.service.gpu)))
        .arg(Commons.I18n.formatNumber(intake))
      return root.warn ? strings.t("bar.tooltip.warn").arg(base) : base
    }
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.MiddleButton) root.saveSettings({ lightsOff: !(root.service && root.service.lightsOff) })
      else if (mouseButton !== Qt.RightButton) root.toggle()
    }

    Column {
      visible: root.vertical
      anchors.fill: parent
      Repeater {
        model: root.verticalLines
        OpticalGlyph {
          required property string modelData
          width: button.width
          height: Style.bar.iconSlot
          text: modelData
          fontFamily: button.fontFamily
          fontSize: modelData.length > 3 ? button.fontSize * 0.9 : button.fontSize
          color: root.warn ? button.activeColor : button.foreground
        }
      }
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(root.expanded ? 760 : 360))
    // One frame for every tab, tall enough for all of Overview, so switching tabs doesn't resize the card;
    // Compose and Setup scroll under the tabs.
    contentHeight: panel.cappedContentHeight(Style.space(680))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      onCloseRequested: {
        if (root.keySheet) root.keySheet = false
        else if (root.cursor !== null) root.cursor = null
        else root.close()
      }
      onReturnRequested: if (root.expanded && root.cursor !== null) root.askApply(root.fanByChannel(root.cursor.channel))
      onTabRequested: function(direction) { root.switchPanel(direction) }
      // 1-3 pick a tab; Left/Right (h/l) step through them, as they move along a row in the shell's other panels;
      // Up/Down (j/k) scroll the tab; e opens and closes the wide fan view, where 1-3 go back to a tab.
      onTextKey: function(text) {
        if (text === "?") { root.keySheet = !root.keySheet; return }
        if (root.keySheet) return
        if (text === "e") { root.setExpanded(!root.expanded); return }
        if (text === "r" && root.expanded && root.cc.snapshot && root.canEdit) { root.askRestore(); return }
        if (text === "i" && root.expanded && root.cursor !== null && root.canEdit && root.cc.identify === "") {
          root.service.ccSend({ cmd: "cc_identify", fan: root.cursor.channel })
          return
        }
        const offset = { "-": -1, "+": 1, "=": 1 }[text]   // = is + without Shift
        const picked = root.cursor !== null ? root.fanByChannel(root.cursor.channel) : null
        if (offset !== undefined && root.expanded && picked && root.canEdit && picked.offset && picked.offset.length === 1) {
          root.stepOffset(picked, offset)
          return
        }
        const temp = { "[": -1, "]": 1, "{": -5, "}": 5 }[text]   // Shift-[ and Shift-] step by 5
        if (temp !== undefined) { if (root.expanded) root.stepCursor(temp, 0, false); return }
        const option = tabGroup.options[Number(text) - 1]
        if (!option) return
        root.activeTab = option.value
        if (root.expanded) root.setExpanded(false)
      }
      onMoveRequested: function(dx, dy) {
        if (root.keySheet) return
        const n = tabGroup.options.length
        if (dx !== 0 && !root.expanded) root.activeTab = tabGroup.options[(tabGroup.selectedOptionIndex() + dx + n) % n].value
        if (dx !== 0 && root.expanded) root.moveCursor(dx)
        if (dy !== 0 && root.expanded && root.cursor !== null) { root.stepCursor(0, -dy, keyCatcher.shiftHeld); return }
        const scroll = scrollArea.ScrollBar.vertical
        if (dy !== 0) scroll.position = Math.max(0, Math.min(1 - scroll.size, scroll.position + dy * 0.1))
      }

      Column {
        id: pinned
        width: parent.width
        spacing: Style.space(8)

        PanelHero {
          width: parent.width
          title: "Thermal RGB"
          meta: {
            var s = root.service
            if (!s || !s.engineRunning) return strings.t("hero.stopped")
            function n(v) { return v === null || v === undefined ? "--" : Commons.I18n.formatNumber(Math.round(v)) }
            return strings.t("hero.meta").arg(n(s.cpu)).arg(n(s.cpuLoad)).arg(n(s.gpu)).arg(n(s.gpuLoad))
          }
          foreground: root.popupText
          fontFamily: Style.font.family
          iconComponent: Component {
            Text {
              textFormat: Text.PlainText
              text: "󰈐"
              color: root.ink
              font.family: Style.font.family
              font.pixelSize: Style.font.display
            }
          }
          trailingControl: Component {
            Row {
              spacing: Style.space(8)
              Button {
                anchors.verticalCenter: parent.verticalCenter
                text: root.expanded ? strings.t("cards.collapse") : strings.t("cards.expand")
                iconText: root.expanded ? "󰡌" : "󰡎"
                bordered: true
                foreground: root.popupText
                onClicked: root.setExpanded(!root.expanded)
              }
              ToggleSwitch {
                anchors.verticalCenter: parent.verticalCenter
                visible: root.service !== null && root.service.engineRunning
                checked: root.service !== null && !root.service.paused
                foreground: root.popupText
                onToggled: root.saveSettings({ enabled: !checked })
              }
            }
          }
        }

        Text {
          visible: root.service !== null && root.service.paused
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          color: root.popupText
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
          text: root.service ? strings.t("hero.paused")
            .arg(strings.t("paused.board." + root.service.restBoard))
            .arg(strings.t("paused.gpu." + root.service.restGpu)) : ""
        }

        // Top navigation tabs: Overview / Compose / Setup
        ButtonGroup {
          id: tabGroup
          visible: !root.expanded
          width: parent.width
          options: [
            { value: "overview", label: strings.t("tab.overview"), icon: "󰊚" },
            { value: "compose", label: strings.t("tab.compose"), icon: "󰏘" },
            { value: "setup", label: strings.t("tab.setup"), icon: "󰒓" }
          ]
          value: root.activeTab
          foreground: root.popupText
          fontFamily: Style.font.family
          onChanged: function(v) { root.activeTab = v }
        }
      }

      Text {                   // the keys, as jonasbove.devices lists its own under the list
        id: keyHint
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        horizontalAlignment: Text.AlignHCenter
        textFormat: Text.PlainText
        color: Qt.darker(root.popupText, 1.8)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        text: strings.t(root.expanded ? "panel.keys_wide" : "panel.keys")
      }

      ScrollView {
        id: scrollArea
        anchors.top: pinned.bottom
        anchors.topMargin: Style.space(8)
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: keyHint.top
        anchors.bottomMargin: Style.space(6)
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        Column {
          id: column
          width: scrollArea.availableWidth
          spacing: Style.space(8)

          Column {                 // the wide view's line about CoolerControl: what editing needs, what went wrong
            visible: root.expanded && (root.cc.auth !== "ok" || root.cc.error !== "" || root.planError !== "" || root.cc.snapshot)
            width: parent.width
            spacing: Style.space(6)
            Text {
              visible: root.cc.auth !== "ok"
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              color: root.cc.auth === "invalid" || root.cc.auth === "read-only" ? button.activeColor : Qt.darker(root.popupText, 1.4)
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: strings.t("cc.hint." + root.cc.auth)
            }
            Text {
              visible: text !== ""
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              color: button.activeColor
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: root.cc.error !== "" ? root.cc.error : root.planError
            }
            Item {
              visible: root.cc.snapshot
              width: parent.width
              height: restoreWide.implicitHeight
              Text {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                color: root.popupText
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                text: strings.t("cc.changed")
              }
              Button {
                id: restoreWide
                anchors.right: parent.right
                text: strings.t("cc.restore")
                iconText: "󰑐"
                bordered: true
                foreground: root.popupText
                enabled: root.canEdit
                onClicked: root.askRestore()
              }
            }
          }

          Flow {                 // the wide view
            visible: root.expanded
            width: parent.width
            spacing: root.cardGap
            Repeater {
              model: root.cardKeys
              FanCard {}
            }
          }

          // ================================================================
          // TAB 1: OVERVIEW
          // ================================================================
          Column {
            visible: !root.expanded && root.activeTab === "overview"
            width: parent.width
            spacing: Style.space(8)

            SectionHeader {
              icon: "󰔏"
              text: strings.t("section.temperature")
              // In the colours of the graph's two lines, so the readings are its legend too.
              Text {
                textFormat: Text.PlainText
                color: root.popupText
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                font.bold: true
                text: strings.t("popup.cpu").arg(root.service && root.service.cpu !== null
                  ? Commons.I18n.formatNumber(root.service.cpu, 1) : "--")
              }
              Text {
                textFormat: Text.PlainText
                color: Commons.Color.warning
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                font.bold: true
                text: strings.t("popup.gpu").arg(root.service && root.service.gpu !== null
                  ? Commons.I18n.formatNumber(root.service.gpu, 1) : "--")
              }
            }

            // 60-second dual-line thermal sparkline (CPU + GPU)
            Canvas {
              id: sparkline
              width: parent.width
              height: Style.space(42)
              onPaint: {
                var ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                var hist = root.service ? root.service.history : []
                // Subtle background + 60°C / 80°C guide lines
                ctx.fillStyle = Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.06)
                ctx.fillRect(0, 0, width, height)
                ctx.strokeStyle = Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.14)
                ctx.lineWidth = 1
                var lo = 30, hi = 100
                for (const t of [60, 80]) {
                  const y = height - ((t - lo) / (hi - lo)) * height
                  ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke()
                }
                if (!hist || hist.length < 2) return
                for (const [idx, col] of [[0, root.popupText], [1, Commons.Color.warning]]) {
                  ctx.strokeStyle = col
                  ctx.lineWidth = 1.6
                  ctx.beginPath()
                  let started = false
                  for (let i = 0; i < hist.length; i++) {
                    const v = hist[i][idx]
                    if (v === null || v === undefined) { started = false; continue }
                    const x = (i / Math.max(1, hist.length - 1)) * width
                    const y = height - Math.max(0, Math.min(1, (v - lo) / (hi - lo))) * (height - 4) - 2
                    if (!started) { ctx.moveTo(x, y); started = true } else ctx.lineTo(x, y)
                  }
                  ctx.stroke()
                }
              }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰏘"
              text: strings.t("section.palette")
              value: root.service ? root.service.casePalette : ""
            }

            // Palette colour scale with Case (bar) and GPU (dot) markers
            Item {
              id: paletteScale
              width: parent.width
              height: Style.space(10)
              readonly property real casePos: Math.max(0, Math.min(1, root.service ? root.service.progress : 0))
              readonly property real gpuPos: Math.max(0, Math.min(1, root.service ? root.service.gpuProgress : 0))

              Row {
                anchors.fill: parent
                Repeater {
                  model: 48
                  Rectangle {
                    required property int index
                    width: paletteScale.width / 48
                    height: paletteScale.height
                    color: root.paletteAt((index + 0.5) / 48)
                  }
                }
              }
              Rectangle {
                width: Style.space(2)
                height: paletteScale.height + Style.space(4)
                y: -Style.space(2)
                color: root.popupText
                x: (LayoutMirroring.enabled ? 1 - paletteScale.casePos : paletteScale.casePos) * (paletteScale.width - width)
                Behavior on x { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }
              }
              Rectangle {
                visible: root.service !== null && (root.service.caseSource !== root.service.gpuSource || root.service.gpuPalette !== "")
                width: Style.space(6)
                height: Style.space(6)
                radius: width / 2
                y: paletteScale.height - height / 2
                color: root.service && root.service.gpuColor !== "" ? root.service.gpuColor : root.popupText
                border.color: root.popupText
                border.width: 1
                x: (LayoutMirroring.enabled ? 1 - paletteScale.gpuPos : paletteScale.gpuPos) * (paletteScale.width - width)
                Behavior on x { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }
              }
            }

            // Case & GPU live swatches with active sources
            Row {
              spacing: Style.space(8)
              Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: Style.space(10)
                height: Style.space(10)
                color: root.service && !root.service.dark && root.service.caseColor !== "" ? root.service.caseColor : "transparent"
                border.color: root.popupText
                border.width: 1
              }
              Text {
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                color: root.popupText
                font.family: Style.font.family
                font.pixelSize: Style.font.bodySmall
                text: strings.t("popup.case_source").arg(strings.t("source." + (root.service ? root.service.caseSource : "fans")))
              }
              Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: Style.space(10)
                height: Style.space(10)
                radius: width / 2
                color: root.service && !root.service.dark && root.service.gpuColor !== "" ? root.service.gpuColor : "transparent"
                border.color: root.popupText
                border.width: 1
              }
              Text {
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                color: root.popupText
                font.family: Style.font.family
                font.pixelSize: Style.font.bodySmall
                text: strings.t("popup.gpu_source").arg(strings.t("source." + (root.service ? root.service.gpuSource : "gpu-curve")))
              }
            }

            // Palette picker chips
            Flow {
              width: parent.width
              spacing: Style.space(6)
              Repeater {
                model: root.paletteNames
                Rectangle {
                  id: chip
                  required property string modelData
                  readonly property bool current: root.service && root.service.casePalette === modelData
                  width: Style.space(104)
                  height: chipLabel.implicitHeight + Style.space(14)
                  radius: Style.cornerRadius
                  color: "transparent"
                  border.width: current ? 2 : 1
                  border.color: current ? root.popupText : Qt.darker(root.popupText, 2)
                  Row {
                    x: Style.space(3)
                    y: Style.space(3)
                    Repeater {
                      model: 18
                      Rectangle {
                        required property int index
                        width: (Style.space(104) - Style.space(6)) / 18
                        height: Style.space(6)
                        color: root.sample(root.palettes[chip.modelData], index / 17)
                      }
                    }
                  }
                  Text {
                    id: chipLabel
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: Style.space(10)
                    textFormat: Text.PlainText
                    color: root.popupText
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                    text: chip.modelData
                  }
                  MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.saveSettings({ palette: chip.modelData })
                  }
                }
              }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰃟"
              text: strings.t("section.brightness")
              // An ambient dim tells why the LEDs are dimmer than the slider, except while it is dragged.
              value: brightnessSlider.dragging || !root.service || root.service.ambientDim === ""
                ? strings.t("popup.percent").arg(Commons.I18n.formatNumber(Math.round(brightnessSlider.liveValue)))
                : strings.t("popup.ambient." + root.service.ambientDim)
            }

            Row {
              width: parent.width
              spacing: Style.space(8)
              PanelSlider {
                id: brightnessSlider
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width - lightsBtn.width - parent.spacing
                height: Style.space(24)
                bar: root.bar
                trackColor: root.sliderTrackColor
                fillColor: root.popupText
                knobColor: root.popupText
                minimum: 0
                maximum: 100
                step: 5
                integer: true
                value: root.service ? root.service.brightness : 100
                onReleased: function(v) { root.saveSettings({ brightness: Math.round(v) }) }
              }
              Button {
                id: lightsBtn
                anchors.verticalCenter: parent.verticalCenter
                text: root.service && root.service.lightsOff ? strings.t("popup.lights_on") : strings.t("popup.lights_off")
                iconText: root.service && root.service.lightsOff ? "󰛨" : "󰌶"
                bordered: true
                foreground: root.popupText
                onClicked: root.saveSettings({ lightsOff: !(root.service && root.service.lightsOff) })
              }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰈐"
              text: strings.t("section.fans")
              value: root.service && root.service.fans.length > 2 && root.service.fans[2].duty !== null
                ? strings.t("popup.intake").arg(Commons.I18n.formatNumber(root.service.fans[2].duty)) : ""
            }

            // Fans with horizontal duty bars
            Column {
              width: parent.width
              spacing: Style.space(3)
              Repeater {
                model: root.service ? root.service.fans : []
                Item {
                  id: fanRow
                  required property var modelData
                  width: parent.width
                  height: fanText.implicitHeight + Style.space(4)
                  Rectangle {
                    anchors.fill: parent
                    radius: 2
                    color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.05)
                  }
                  Rectangle {
                    anchors.left: parent.left
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    radius: 2
                    width: parent.width * Math.max(0, Math.min(1, (fanRow.modelData.duty === null ? 0 : fanRow.modelData.duty) / 100))
                      * (root.opened ? 1 : 0)
                    color: root.subtleFill
                    Behavior on width { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }
                  }
                  Text {
                    id: fanText
                    anchors.left: parent.left
                    anchors.leftMargin: Style.space(4)
                    anchors.verticalCenter: parent.verticalCenter
                    textFormat: Text.PlainText
                    color: fanRow.modelData.stalled ? button.activeColor : root.popupText
                    font.family: Style.font.family
                    font.pixelSize: Style.font.bodySmall
                    text: strings.t("popup.fan")
                      .arg(fanRow.modelData.label)
                      .arg(Commons.I18n.formatNumber(fanRow.modelData.rpm === null ? 0 : fanRow.modelData.rpm))
                      .arg(Commons.I18n.formatNumber(fanRow.modelData.duty === null ? 0 : fanRow.modelData.duty))
                  }
                  Rectangle {          // badged in its row, as storage-drives badges a drive
                    visible: fanRow.modelData.stalled === true
                    anchors.right: parent.right
                    anchors.rightMargin: Style.space(4)
                    anchors.verticalCenter: parent.verticalCenter
                    width: stallLabel.implicitWidth + Style.space(8)
                    height: stallLabel.implicitHeight + Style.space(2)
                    radius: Style.cornerRadius
                    color: "transparent"
                    border.width: 1
                    border.color: button.activeColor
                    Text {
                      id: stallLabel
                      anchors.centerIn: parent
                      textFormat: Text.PlainText
                      color: button.activeColor
                      font.family: Style.font.family
                      font.pixelSize: Style.font.caption
                      font.bold: true
                      text: strings.t("popup.fan.stalled")
                    }
                  }
                }
              }
            }

            // Health warnings
            Column {
              visible: root.problems.length > 0
              width: parent.width
              spacing: Style.space(2)
              Repeater {
                model: root.problems
                Text {
                  required property var modelData
                  width: parent.width
                  wrapMode: Text.WordWrap
                  textFormat: Text.PlainText
                  color: button.activeColor
                  font.family: Style.font.family
                  font.pixelSize: Style.font.bodySmall
                  text: modelData
                }
              }
            }

            PanelSeparator { foreground: root.popupText }

            Row {
              spacing: Style.space(8)
              Button {
                text: strings.t("popup.curves")
                iconText: "󰏌"
                foreground: root.popupText
                onClicked: root.bar.run("xdg-open http://127.0.0.1:11987")
              }
              Button {
                text: strings.t("popup.reset")
                iconText: "󰑐"
                foreground: root.popupText
                enabled: root.service && root.service.engineRunning
                onClicked: if (root.service) root.service.resetLeds()
              }
            }
          }

          // ================================================================
          // TAB 2: VISUAL PALETTE COMPOSER
          // ================================================================
          Column {
            id: composer
            visible: !root.expanded && root.activeTab === "compose"
            width: parent.width
            spacing: Style.space(8)

            SectionHeader {
              icon: "󰏫"
              text: strings.t("section.name")
            }
            TextField {
              id: nameField
              width: parent.width
              text: root.cName
              placeholderText: strings.t("composer.name")
              foreground: root.popupText
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              onTextEdited: root.cName = text
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰚠"
              text: strings.t("section.blend")
            }
            ButtonGroup {
              width: parent.width
              options: [
                { value: "oklch", label: "OKLCH" },
                { value: "hsv", label: "HSV" },
                { value: "rgb", label: "RGB" }
              ]
              value: root.cSpace
              foreground: root.popupText
              fontFamily: Style.font.family
              onChanged: function(v) { root.cSpace = v }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰢵"
              text: strings.t("section.stops")
              value: strings.t("composer.stops_count").arg(Commons.I18n.formatNumber(root.cStops.length))
            }

            // Clickable gradient bar (click anywhere to add a stop)
            Item {
              id: gradBar
              width: parent.width
              height: Style.space(22)
              Row {
                anchors.fill: parent
                Repeater {
                  model: 64
                  Rectangle {
                    required property int index
                    width: gradBar.width / 64
                    height: parent.height
                    color: root.sample({ space: root.cSpace, stops: root.cStops }, index / 63)
                  }
                }
              }
              MouseArea {
                anchors.fill: parent
                cursorShape: root.cStops.length < 8 ? Qt.CrossCursor : Qt.ArrowCursor
                onClicked: function(mouse) {
                  var frac = mouse.x / Math.max(1, gradBar.width)
                  if (LayoutMirroring.enabled) frac = 1 - frac
                  root.addStopAt(frac)
                }
              }
            }

            // Draggable stops track: click to select, drag middle stops, right-click to delete
            Item {
              id: stopsTrack
              width: parent.width
              height: Style.space(22)
              Repeater {
                model: root.cStops
                Rectangle {
                  id: stopHandle
                  required property var modelData
                  required property int index
                  readonly property bool isMiddle: index > 0 && index < root.cStops.length - 1
                  x: (LayoutMirroring.enabled ? 1 - modelData[0] : modelData[0]) * (stopsTrack.width - width)
                  width: Style.space(18)
                  height: Style.space(18)
                  radius: Style.space(3)
                  color: modelData[1]
                  border.width: index === root.cSel ? 3 : 1
                  border.color: index === root.cSel ? root.popupText : Qt.darker(root.popupText, 2)

                  MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    cursorShape: stopHandle.isMiddle ? Qt.SizeHorCursor : Qt.PointingHandCursor
                    property bool dragged: false
                    onPressed: function(mouse) {
                      dragged = false
                      if (mouse.button === Qt.RightButton) {
                        if (stopHandle.isMiddle) root.removeStopAt(stopHandle.index)
                      } else {
                        root.select(stopHandle.index)
                      }
                    }
                    onPositionChanged: function(mouse) {
                      if (!(mouse.buttons & Qt.LeftButton) || !stopHandle.isMiddle) return
                      dragged = true
                      var pt = mapToItem(stopsTrack, mouse.x, 0)
                      var usable = Math.max(1, stopsTrack.width - stopHandle.width)
                      var frac = Math.max(0, Math.min(1, (pt.x - stopHandle.width / 2) / usable))
                      if (LayoutMirroring.enabled) frac = 1 - frac
                      var lo = root.cStops[stopHandle.index - 1][0] + 0.01
                      var hi = root.cStops[stopHandle.index + 1][0] - 0.01
                      if (lo <= hi) {
                        const clamped = Math.round(Math.max(lo, Math.min(hi, frac)) * 100) / 100
                        if (clamped !== root.cStops[stopHandle.index][0])
                          root.editStop(stopHandle.index, clamped, root.cStops[stopHandle.index][1])
                      }
                    }
                  }
                }
              }
            }

            Item {                     // the range ends, in the previewed LED's units
              width: parent.width
              height: lowEnd.implicitHeight
              Text {
                id: lowEnd
                anchors.left: parent.left
                textFormat: Text.PlainText
                color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.7)
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                text: root.posLabel(0)
              }
              Text {
                anchors.right: parent.right
                textFormat: Text.PlainText
                color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.7)
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                text: root.posLabel(1)
              }
            }

            Text {
              width: parent.width
              textFormat: Text.PlainText
              color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.7)
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: strings.t("composer.hint")
            }

            // Selected stop HSV editor + hex + fan-matched swatches
            Column {
              id: stopEditor
              visible: root.cSel >= 0 && root.cSel < root.cStops.length
              width: parent.width
              spacing: Style.space(6)
              readonly property var stop: visible ? root.cStops[root.cSel] : [0, "#000000"]

              Row {
                width: parent.width
                spacing: Style.space(8)
                Text {
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  color: root.popupText
                  font.family: Style.font.family
                  font.pixelSize: Style.font.bodySmall
                  text: strings.t("composer.stop")
                    .arg(Commons.I18n.formatNumber(root.cSel + 1))
                    .arg(root.posLabel(stopEditor.stop[0]))
                }
                ButtonGroup {
                  options: [
                    { value: "case", label: strings.t("popup.case") },
                    { value: "gpu", label: strings.t("popup.gpu_led") },
                    { value: "both", label: strings.t("popup.both") }
                  ]
                  value: root.cLed
                  foreground: root.popupText
                  fontFamily: Style.font.family
                  onChanged: function(v) { if (root.service) root.service.preview(root.cLed, ""); root.cLed = v; root.pushPreview() }
                }
              }

              // H / S / V sliders
              Row {
                spacing: Style.space(8)
                Text {
                  width: Style.space(22)
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  color: root.popupText
                  font.family: Style.font.family
                  font.pixelSize: Style.font.bodySmall
                  text: strings.t("composer.hue")
                }
                PanelSlider {
                  width: composer.width - Style.space(30)
                  height: Style.space(24)
                  bar: root.bar
                  trackColor: root.sliderTrackColor
                  fillColor: root.popupText
                  knobColor: root.popupText
                  minimum: 0
                  maximum: 360
                  step: 1
                  integer: true
                  value: Math.round(root.cHsv[0] * 360)
                  onMoved: function(v) { root.setHsv(v / 360, root.cHsv[1], root.cHsv[2]) }
                }
              }
              Row {
                spacing: Style.space(8)
                Text {
                  width: Style.space(22)
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  color: root.popupText
                  font.family: Style.font.family
                  font.pixelSize: Style.font.bodySmall
                  text: strings.t("composer.sat")
                }
                PanelSlider {
                  width: composer.width - Style.space(30)
                  height: Style.space(24)
                  bar: root.bar
                  trackColor: root.sliderTrackColor
                  fillColor: root.popupText
                  knobColor: root.popupText
                  minimum: 0
                  maximum: 100
                  step: 1
                  integer: true
                  value: Math.round(root.cHsv[1] * 100)
                  onMoved: function(v) { root.setHsv(root.cHsv[0], v / 100, root.cHsv[2]) }
                }
              }
              Row {
                spacing: Style.space(8)
                Text {
                  width: Style.space(22)
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  color: root.popupText
                  font.family: Style.font.family
                  font.pixelSize: Style.font.bodySmall
                  text: strings.t("composer.val")
                }
                PanelSlider {
                  width: composer.width - Style.space(30)
                  height: Style.space(24)
                  bar: root.bar
                  trackColor: root.sliderTrackColor
                  fillColor: root.popupText
                  knobColor: root.popupText
                  minimum: 0
                  maximum: 100
                  step: 1
                  integer: true
                  value: Math.round(root.cHsv[2] * 100)
                  onMoved: function(v) { root.setHsv(root.cHsv[0], root.cHsv[1], v / 100) }
                }
              }

              Row {
                spacing: Style.space(6)
                TextField {
                  id: hexField
                  width: Style.space(96)
                  text: stopEditor.stop[1]
                  foreground: root.popupText
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  onTextEdited: {
                    if (/^#[0-9a-fA-F]{6}$/.test(text)) {
                      root.cError = ""
                      root.editStop(root.cSel, root.cStops[root.cSel][0], text.toLowerCase(), true)
                    }
                  }
                  onEditingFinished: {
                    if (!/^#[0-9a-fA-F]{6}$/.test(text)) {
                      root.cError = strings.t("composer.bad_hex")
                      root.syncHexField()
                    }
                  }
                }
                Repeater {           // known to match on both fan models
                  model: root.matchedColors
                  Rectangle {
                    id: swatch
                    required property string modelData
                    anchors.verticalCenter: parent.verticalCenter
                    width: Style.space(20)
                    height: Style.space(20)
                    radius: Style.space(2)
                    color: modelData
                    border.width: 1
                    border.color: Qt.darker(root.popupText, 2)
                    MouseArea {
                      anchors.fill: parent
                      cursorShape: Qt.PointingHandCursor
                      onClicked: root.editStop(root.cSel, root.cStops[root.cSel][0], swatch.modelData)
                    }
                  }
                }
              }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰡎"
              text: strings.t("section.range")
              value: root.cSource !== "" ? strings.t("source." + root.cSource) : ""
            }

            Flow {                     // the previewed LED's source range, shared by both LEDs on that source
              visible: root.cRange !== null
              width: parent.width
              spacing: Style.space(12)
              NumberField {
                label: strings.t("composer.low")
                from: 0
                to: root.cRange ? Math.round(root.cRange[1]) - 1 : 100
                value: root.cRange ? Math.round(root.cRange[0]) : 0
                foreground: root.popupText
                onModified: function(v) { root.saveRange(v, root.cRange[1]) }
              }
              NumberField {
                label: strings.t("composer.high")
                from: root.cRange ? Math.round(root.cRange[0]) + 1 : 1
                to: root.cUnit === "temp" ? 125 : 100
                value: root.cRange ? Math.round(root.cRange[1]) : 100
                foreground: root.popupText
                onModified: function(v) { root.saveRange(root.cRange[0], v) }
              }
            }
            Row {
              visible: root.cSeen !== null
              spacing: Style.space(8)
              Text {
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.7)
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                text: root.cSeen ? strings.t("composer.seen").arg(root.valueLabel(root.cSeen[0])).arg(root.valueLabel(root.cSeen[1])) : ""
              }
              Button {
                anchors.verticalCenter: parent.verticalCenter
                text: strings.t("composer.use_seen")
                iconText: "󰄬"
                bordered: true
                foreground: root.popupText
                onClicked: {
                  const lo = Math.floor(root.cSeen[0])
                  root.saveRange(lo, Math.max(lo + 1, Math.ceil(root.cSeen[1])))
                }
              }
            }
            Text {
              visible: root.cRange === null
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.7)
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: root.cUnit === "duty"
                ? strings.t("composer.note.duty").arg(Commons.I18n.formatNumber(Math.round(root.cSpan[0])))
                : strings.t("composer.note.range")
            }

            PanelSeparator { foreground: root.popupText }

            Flow {
              width: parent.width
              spacing: Style.space(6)
              Button {
                text: strings.t("composer.sweep")
                iconText: "󰐊"
                enabled: root.service && root.service.engineRunning && root.cStops.length >= 2
                bordered: true
                foreground: root.popupText
                onClicked: if (root.service) root.service.sweep(root.cLed, root.cStops, root.cSpace)
              }
              Button {
                text: strings.t("composer.duplicate")
                iconText: "󰆏"
                bordered: true
                foreground: root.popupText
                onClicked: if (root.service) root.loadPalette(root.service.casePalette, true)
              }
              Button {
                text: strings.t("composer.save")
                iconText: "󰆓"
                bordered: true
                foreground: root.popupText
                onClicked: root.savePalette()
              }
              Button {
                text: strings.t("composer.delete")
                iconText: "󰆴"
                visible: root.settings.palettes !== undefined && root.settings.palettes !== null
                  && root.settings.palettes[root.cName] !== undefined
                bordered: true
                foreground: root.popupText
                onClicked: root.deletePalette()
              }
            }
            Text {
              visible: root.cError !== ""
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              color: button.activeColor
              font.family: Style.font.family
              font.pixelSize: Style.font.bodySmall
              text: root.cError
            }
          }

          // ================================================================
          // TAB 3: SETUP (Sources, GPU Palette, Effects, Ambient Dim)
          // ================================================================
          Column {
            visible: !root.expanded && root.activeTab === "setup"
            width: parent.width
            spacing: Style.space(8)

            SectionHeader {
              icon: "󰈐"
              text: strings.t("setup.case_source")
            }
            ChoiceGrid {
              columns: 3
              values: root.sourceList
              labelPrefix: "source."
              current: root.service ? root.service.caseSource : ""
              onPicked: function(v) { root.saveSettings({ caseSource: v }) }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰌨"
              text: strings.t("setup.gpu_source")
            }
            ChoiceGrid {
              columns: 3
              values: root.sourceList
              labelPrefix: "source."
              current: root.service ? root.service.gpuSource : ""
              onPicked: function(v) { root.saveSettings({ gpuSource: v }) }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰏘"
              text: strings.t("setup.gpu_palette")
            }
            Flow {
              width: parent.width
              spacing: Style.space(4)
              Button {
                text: strings.t("setup.same_as_case")
                bordered: true
                foreground: root.popupText
                selected: !root.service || root.service.gpuPalette === ""
                onClicked: root.saveSettings({ gpuPalette: "" })
              }
              Repeater {
                model: root.paletteNames
                Button {
                  required property string modelData
                  text: modelData
                  bordered: true
                  foreground: root.popupText
                  selected: root.service && root.service.gpuPalette === modelData
                  onClicked: root.saveSettings({ gpuPalette: modelData })
                }
              }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰥛"
              text: strings.t("setup.effect")
            }
            ButtonGroup {
              width: parent.width
              options: [
                { value: "solid", label: strings.t("setup.effect.solid") },
                { value: "breathe", label: strings.t("setup.effect.breathe") },
                { value: "wave", label: strings.t("setup.effect.wave") },
                { value: "dual", label: strings.t("setup.effect.dual") }
              ]
              value: root.service ? root.service.effect : "solid"
              foreground: root.popupText
              fontFamily: Style.font.family
              onChanged: function(v) { root.saveSettings({ effect: v }) }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󱁑"
              text: strings.t("setup.headers")
            }
            Repeater {
              model: root.headerList
              Item {
                id: headerRow
                required property string modelData
                width: parent.width
                height: routeGroup.implicitHeight
                Text {
                  anchors.left: parent.left
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  color: root.popupText
                  font.family: Style.font.family
                  font.pixelSize: Style.font.bodySmall
                  text: headerRow.modelData
                }
                ButtonGroup {
                  id: routeGroup
                  anchors.right: parent.right
                  options: [
                    { value: "case", label: strings.t("popup.case") },
                    { value: "gpu", label: strings.t("popup.gpu_led") },
                    { value: "off", label: strings.t("setup.route.off") }
                  ]
                  value: root.service && root.service.headers[headerRow.modelData] ? root.service.headers[headerRow.modelData] : "case"
                  foreground: root.popupText
                  fontFamily: Style.font.family
                  onChanged: function(v) { root.saveHeader(headerRow.modelData, v) }
                }
              }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰏤"
              text: strings.t("setup.rest_board")
            }
            ChoiceGrid {
              columns: 2
              values: root.boardRests
              labelPrefix: "setup.rest.board."
              current: root.service ? root.service.restBoard : ""
              onPicked: function(v) { root.saveSettings({ restBoard: v }) }
            }
            SectionHeader {
              icon: "󰏤"
              text: strings.t("setup.rest_gpu")
            }
            ChoiceGrid {
              columns: 2
              values: root.gpuRests
              labelPrefix: "setup.rest.gpu."
              current: root.service ? root.service.restGpu : ""
              onPicked: function(v) { root.saveSettings({ restGpu: v }) }
            }
            Text {
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.7)
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: strings.t("setup.rest_note")
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰖔"
              text: strings.t("setup.ambient")
            }
            Item {
              width: parent.width
              height: Math.max(nightLabel.implicitHeight, nightSwitch.implicitHeight)
              Text {
                id: nightLabel
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                color: root.popupText
                font.family: Style.font.family
                font.pixelSize: Style.font.bodySmall
                text: strings.t("setup.night_dim").arg(Commons.I18n.formatNumber(root.settings.nightBrightness !== undefined ? root.settings.nightBrightness : 25))
              }
              ToggleSwitch {
                id: nightSwitch
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                checked: Boolean(root.settings.nightDim)
                onToggled: root.saveSettings({ nightDim: !checked })
              }
            }
            PanelSlider {
              visible: Boolean(root.settings.nightDim)
              width: parent.width
              height: Style.space(24)
              bar: root.bar
              trackColor: root.sliderTrackColor
              fillColor: root.popupText
              knobColor: root.popupText
              minimum: 5
              maximum: 100
              step: 5
              integer: true
              value: root.settings.nightBrightness !== undefined ? root.settings.nightBrightness : 25
              onReleased: function(v) { root.saveSettings({ nightBrightness: Math.round(v) }) }
            }

            Item {
              width: parent.width
              height: Math.max(mediaLabel.implicitHeight, mediaSwitch.implicitHeight)
              Text {
                id: mediaLabel
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                color: root.popupText
                font.family: Style.font.family
                font.pixelSize: Style.font.bodySmall
                text: strings.t("setup.media_dim")
              }
              ToggleSwitch {
                id: mediaSwitch
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                checked: Boolean(root.settings.mediaDim)
                onToggled: root.saveSettings({ mediaDim: !checked })
              }
            }

            PanelSeparator { foreground: root.popupText; visible: root.cc.auth === "ok" }

            Column {                   // FANS: CoolerControl's presets, then one role's tuning
              visible: root.cc.auth === "ok"
              width: parent.width
              spacing: Style.space(8)

              SectionHeader {
                icon: "󰈐"
                text: strings.t("fans.presets")
                value: root.modeName === "" ? strings.t("fans.no_mode") : root.modeName.replace("Thermal RGB · ", "")
              }
              Text {
                textFormat: Text.PlainText
                color: Qt.darker(root.popupText, 1.4)
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                text: strings.t("role.cpu")
              }
              ChoiceGrid {
                columns: 3
                values: root.presetNames
                labelPrefix: "preset."
                current: root.activePresets.cpu
                onPicked: function(v) { if (root.canEdit) root.askPreset(v, root.activePresets.case || v) }
              }
              Text {
                textFormat: Text.PlainText
                color: Qt.darker(root.popupText, 1.4)
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                text: strings.t("fans.case")
              }
              ChoiceGrid {
                columns: 3
                values: root.presetNames
                labelPrefix: "preset."
                current: root.activePresets.case
                onPicked: function(v) { if (root.canEdit) root.askPreset(root.activePresets.cpu || v, v) }
              }
              ToggleRow {
                label: strings.t("fans.palette_per_preset")
                checked: Boolean(root.settings.presetPalette)
                onFlipped: function(to) { root.saveSettings({ presetPalette: to }) }
              }

              PanelSeparator { foreground: root.popupText }

              SectionHeader {
                icon: "󰒓"
                text: strings.t("fans.tuning")
                value: root.roleNow ? root.roleNow.profile : ""
              }
              ChoiceGrid {
                columns: 3
                values: root.roleNames
                labelPrefix: "role."
                current: root.tuneRole
                onPicked: function(v) { root.tuneRole = v }
              }
              StepRow {
                label: strings.t("tune.response_delay")
                value: root.tuneLabel("response_delay", root.tuneValue("response_delay"))
                active: root.canEdit
                onStepped: function(dir, big) { root.stepTune("response_delay", dir, big, 1, 0, 60) }
              }
              StepRow {
                label: strings.t("tune.deviance")
                value: root.tuneLabel("deviance", root.tuneValue("deviance"))
                active: root.canEdit
                onStepped: function(dir, big) { root.stepTune("deviance", dir, big, 0.5, 0, 10) }
              }
              ToggleRow {
                label: strings.t("tune.only_downward")
                checked: root.tuneValue("only_downward") === true
                active: root.canEdit
                onFlipped: function(to) { root.setTune("only_downward", to) }
              }
              StepRow {
                label: strings.t("tune.duty_maximum")
                value: root.tuneLabel("duty_maximum", root.tuneValue("duty_maximum"))
                active: root.canEdit
                onStepped: function(dir, big) { root.stepTune("duty_maximum", dir, big, 5, 5, 100) }
              }
              StepRow {
                label: strings.t("tune.step_size_max_decreasing")
                value: root.tuneLabel("step_size_max_decreasing", root.tuneValue("step_size_max_decreasing"))
                active: root.canEdit
                onStepped: function(dir, big) { root.stepDown(dir, big) }
              }
              ToggleRow {
                label: strings.t("tune.bypass_min_at_extremes")
                checked: root.tuneValue("bypass_min_at_extremes") === true
                active: root.canEdit
                onFlipped: function(to) { root.setTune("bypass_min_at_extremes", to) }
              }
              StepRow {
                label: strings.t("tune.smoothing")
                value: root.smoothingLabel(root.smoothingNow)
                active: root.canEdit
                onStepped: function(dir, big) { root.stepSmoothing(dir) }
              }
              StepRow {
                visible: root.tuneRole === "exhaust"
                label: strings.t("tune.pressure")
                value: root.pressureLabel(root.pressureNow)
                active: root.canEdit
                onStepped: function(dir, big) { root.stepPressure(dir, big) }
              }
              Text {
                width: parent.width
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                color: Qt.darker(root.popupText, 1.4)
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                text: strings.t("fans.tuning_note." + root.tuneRole)
              }
              Row {
                visible: root.tuneEdited
                spacing: Style.space(6)
                Button {
                  text: strings.t("cards.apply")
                  iconText: "󰄬"
                  bordered: true
                  foreground: root.popupText
                  enabled: root.canEdit
                  onClicked: root.askTune()
                }
                Button {
                  text: strings.t("cards.discard")
                  iconText: "󰑐"
                  foreground: root.popupText
                  onClicked: root.tuneDraft = ({ fields: {}, smoothing: undefined, pressure: undefined })
                }
              }

              PanelSeparator { foreground: root.popupText }

              SectionHeader {
                icon: "󰏤"
                text: strings.t("fans.hold")
                value: root.cc.hold && root.cc.hold[root.tuneRole] !== undefined
                  ? strings.t("fans.held_at").arg(Commons.I18n.formatNumber(root.cc.hold[root.tuneRole])) : ""
              }
              StepRow {
                label: strings.t("fans.hold_at").arg(strings.t("role." + root.tuneRole))
                value: strings.t("popup.percent").arg(Commons.I18n.formatNumber(root.holdDuty))
                onStepped: function(dir, big) { root.holdDuty = Math.max(20, Math.min(100, root.holdDuty + dir * (big ? 20 : 5))) }
              }
              Row {
                spacing: Style.space(6)
                Button {
                  text: strings.t("fans.hold_button")
                  iconText: "󰏤"
                  bordered: true
                  foreground: root.popupText
                  enabled: root.canEdit
                  onClicked: root.service.ccSend({ cmd: "cc_hold", role: root.tuneRole, duty: root.holdDuty })
                }
                Button {
                  visible: root.cc.hold && root.cc.hold[root.tuneRole] !== undefined
                  text: strings.t("fans.release")
                  iconText: "󰐊"
                  foreground: root.popupText
                  enabled: !root.cc.busy
                  onClicked: root.service.ccSend({ cmd: "cc_release", role: root.tuneRole })
                }
              }
            }

            PanelSeparator { foreground: root.popupText }

            SectionHeader {
              icon: "󰌆"
              text: strings.t("setup.coolercontrol")
              value: strings.t("cc.auth." + root.cc.auth)
            }
            Text {
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.7)
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: strings.t("cc.hint." + root.cc.auth)
            }
            Row {
              width: parent.width
              spacing: Style.space(8)
              TextField {
                id: tokenField
                width: parent.width - connectButton.width - parent.spacing
                password: true
                placeholderText: strings.t("cc.token_placeholder")
                foreground: root.popupText
                font.family: Style.font.family
                font.pixelSize: Style.font.bodySmall
                onAccepted: connectButton.clicked()
              }
              Button {
                id: connectButton
                anchors.verticalCenter: parent.verticalCenter
                text: strings.t("cc.connect")
                iconText: "󰌷"
                bordered: true
                foreground: root.popupText
                enabled: tokenField.text.trim() !== "" && !root.cc.busy
                onClicked: {
                  root.service.ccSend({ cmd: "cc_token", token: tokenField.text.trim() })
                  tokenField.text = ""
                  keyCatcher.forceActiveFocus()
                }
              }
            }
            Text {
              visible: root.cc.error !== ""
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              color: button.activeColor
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: root.cc.error
            }
            Button {
              visible: root.cc.snapshot
              text: strings.t("cc.restore")
              iconText: "󰑐"
              bordered: true
              foreground: root.popupText
              enabled: root.canEdit
              onClicked: root.askRestore()
            }

            Text {
              visible: root.service !== null && root.service.boardInfo !== ""
              width: parent.width
              horizontalAlignment: Text.AlignHCenter
              textFormat: Text.PlainText
              color: Qt.rgba(root.popupText.r, root.popupText.g, root.popupText.b, 0.55)
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: root.service ? root.service.boardInfo : ""
            }
          }
        }
      }

      ConfirmDialog {
        id: confirmDialog
        anchors.fill: parent
        z: 20
        opened: root.confirmOpen
        message: root.confirmMessage
        confirmText: strings.t(root.confirmKind === "restore" ? "cc.restore" : root.confirmKind === "preset" ? "fans.switch" : "cards.apply")
        background: Commons.Color.popups.background
        foreground: root.popupText
        fontFamily: Style.font.family
        Keys.onPressed: function(event) { if (confirmDialog.handleKey(event)) event.accepted = true }
        onCanceled: root.closeConfirm()
        onConfirmed: root.confirmAccepted()
      }

      Rectangle {
        anchors.fill: parent
        visible: root.keySheet
        z: 10
        color: Commons.Color.popups.background
        MouseArea { anchors.fill: parent; onClicked: root.keySheet = false }
        Column {
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(8)
          SectionHeader { icon: "󰌌"; text: strings.t("keys.title") }
          Repeater {
            model: root.keyList
            Row {
              id: keyRow
              required property var modelData
              width: parent.width
              spacing: Style.space(8)
              Text {
                width: Style.space(96)
                textFormat: Text.PlainText
                color: Commons.Color.accent
                font.family: Style.font.family
                font.pixelSize: Style.font.bodySmall
                font.bold: true
                text: keyRow.modelData.keys
              }
              Text {
                width: parent.width - Style.space(104)
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                color: root.popupText
                font.family: Style.font.family
                font.pixelSize: Style.font.bodySmall
                text: strings.t(keyRow.modelData.text)
              }
            }
          }
          Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            textFormat: Text.PlainText
            color: Qt.darker(root.popupText, 1.8)
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
            text: strings.t("keys.back")
          }
        }
      }
    }
  }
}
