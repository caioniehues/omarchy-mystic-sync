pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Colour.js" as Colour
import "Curve.js" as Curve
import "Settings.js" as Settings

// Thermal RGB: the bar icon shows the hottest temperature in the live case colour; the panel shows the readings and
// owns the settings. The engine runs in Service.qml.
// IPC: omarchy-shell caio.thermal-rgb open|close|show|hide|toggle|pause|resume|togglePause|lightsOff|status|
// scene <name>|nextScene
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
  // A pin beside the temperature while a fan role is held off its curve.
  readonly property var heldRoles: Object.keys(cc.hold || {})
  readonly property string heldMark: heldRoles.length > 0 ? "󰐃" : ""
  // A vertical bar stacks the temperature under the glyph, as the clock stacks its lines.
  readonly property var verticalLines: [glyph].concat(hotText === "" ? [] : [hotText], heldMark === "" ? [] : [heldMark])

  readonly property var problems: {
    var out = []
    if (!service) out.push(strings.t("health.service"))
    else if (!service.engineRunning) {
      out.push(strings.t("health.engine").arg(service.lastError !== "" ? service.lastError : strings.t("health.engine.crashed")))
    }
    for (const key in health)
      if (health[key] !== "ok")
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
  // The engine's lists (engine.py LISTS), empty until it first reports.
  readonly property var lists: service ? service.lists
    : ({ sources: [], effects: [], palettes: [], board_rests: [], gpu_rests: [], max_palettes: 0, max_scenes: 0 })
  readonly property var builtinPalettes: lists.palettes
  readonly property var sourceList: lists.sources
  readonly property var effectList: lists.effects
  readonly property var boardRests: lists.board_rests
  readonly property var gpuRests: lists.gpu_rests
  // Colours that look the same on both fan models (README, "Mixed fan models").
  readonly property var matchedColors: ["#ff0000", "#00ff00", "#0000ff", "#5a00ff", "#b400ff", "#ff00ff"]
  readonly property int maxCustomPalettes: lists.max_palettes

  // Lighting scenes: the six settings of engine.py SCENE_KEYS under a name, in the scenes setting.
  readonly property var scenes: service ? service.scenes : ({})
  readonly property var sceneNames: Object.keys(scenes)
  // The lighting now, as the engine runs it, in a scene's shape.
  readonly property var lightingNow: service ? { caseSource: service.caseSource, gpuSource: service.gpuSource,
    palette: service.casePalette, gpuPalette: service.gpuPalette, effect: service.effect, brightness: service.brightness } : null
  function sceneIsOn(name) {
    const sc = scenes[name]
    return !!sc && !!lightingNow && Object.keys(sc).every(k => sc[k] === lightingNow[k])
  }
  function applyScene(name) {
    if (!scenes[name]) return false
    saveSettings(scenes[name])
    return true
  }
  function nextScene() {   // the one after the scene that is on, or the first
    if (sceneNames.length === 0) return ""
    const on = sceneNames.findIndex(n => sceneIsOn(n))
    const name = sceneNames[(on + 1) % sceneNames.length]
    applyScene(name)
    return name
  }
  // Saves the lighting now as name, over a scene of that name: "" when saved, else why not.
  function saveScene(name) {
    if (!/^[a-z0-9-]{1,24}$/.test(name)) return strings.t("scenes.bad_name")
    const all = Object.assign({}, settings.scenes || {})
    if (all[name] === undefined && Object.keys(all).length >= lists.max_scenes)
      return strings.t("scenes.too_many").arg(lists.max_scenes)
    all[name] = lightingNow
    saveSettings({ scenes: all })
    return ""
  }
  function deleteScene(name) {
    const all = Object.assign({}, settings.scenes || {})
    delete all[name]
    saveSettings({ scenes: Object.keys(all).length > 0 ? all : undefined })
  }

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
  // For the panel's files (OverviewTab.qml and the rest), which reach this widget as widget.
  readonly property var tr: strings
  readonly property color alertColor: button.activeColor
  // The panel's tree, built the first time it opens (KeyboardPanel.content): null until then.
  readonly property var ui: panel.loadedContent
  readonly property var cc: service && service.cc ? service.cc
    : ({ auth: "none", busy: false, error: "", identify: "", snapshot: false, snapshot_info: null, hold: {} })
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
    const bar = ui.scrollView.ScrollBar.vertical, h = Math.max(1, ui.scrollColumn.height)
    const top = item.mapToItem(ui.scrollColumn, 0, 0).y / h, bottom = top + item.height / h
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

  // ---- the fan view's controls: CoolerControl presets as Modes, and each role's tuning ----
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
    const fan = fanByChannel("fan6")
    if (fan) service.ccSend({ cmd: "cc_preview", fan: "fan6", graphs: livePoints(fan), offset: [[50, -v]] })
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
    const info = cc.snapshot_info
    var msg = info && info.taken
      ? strings.t("confirm.restore.when").arg(new Date(info.taken * 1000).toLocaleString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat))
      : strings.t("confirm.restore")
    const made = info ? ["profiles", "functions", "sensors", "modes"].filter(k => info[k] > 0)
      .map(k => strings.tn("count." + k, info[k]).arg(Commons.I18n.formatNumber(info[k]))) : []
    if (made.length > 0) msg += " " + strings.t("confirm.restore.deletes").arg(made.join(", "))
    // Thermal RGB names its Modes so (engine.py _preset), and Restore deletes every one it made.
    if (info && info.modes > 0 && modeName.indexOf("Thermal RGB \u00b7 ") === 0)
      msg += " " + strings.t("confirm.restore.active").arg(modeName)
    confirmKind = "restore"
    confirmMessage = msg
    confirmOpen = true
  }
  function askHold() {
    confirmKind = "hold"
    confirmMessage = strings.t("confirm.hold").arg(strings.t("role." + tuneRole)).arg(Commons.I18n.formatNumber(holdDuty))
    confirmOpen = true
  }
  function closeConfirm() {
    confirmOpen = false
    refocus()
  }
  // The keys go back to the panel after a field or a dialog had them.
  function refocus() { if (ui) ui.forceActiveFocus() }
  function confirmAccepted() {
    if (confirmKind === "apply") {
      const fan = fanByChannel(confirmChannel), d = fan ? draftOf(fan) : null
      if (d) service.ccSend({ cmd: "cc_apply", fan: confirmChannel, graphs: d.graphs, offset: d.offset })
    } else if (confirmKind === "restore") {
      service.ccSend({ cmd: "cc_restore" })
      drafts = ({})
      tuneDraft = ({ fields: {}, smoothing: undefined, pressure: undefined })
    } else if (confirmKind === "hold") {
      service.ccSend({ cmd: "cc_hold", role: tuneRole, duty: holdDuty })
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
  onConfirmOpenChanged: if (confirmOpen && ui) { ui.confirmDialog.selectedIndex = 0; ui.confirmDialog.forceActiveFocus() }
  readonly property real cardWidth: ui ? (ui.scrollView.availableWidth - 2 * cardGap) / 3 : 0

  // ---- colour math (mirrors engine.py: rgb, hsv, oklch) ----
  function paletteAt(x) { return Colour.sample(palettes[service ? service.casePalette : "hue"], x) }

  // ---- popup navigation & composer state ----
  property string activeTab: "overview"   // "overview" | "compose" | "setup"
  property string cName: ""
  property string cSpace: "oklch"
  property var cStops: []                 // [[position 0..1, "#rrggbb"], ...], first at 0, last at 1
  property int cSel: -1
  property string cLed: "case"
  property string cError: ""
  readonly property bool cMiddle: cSel > 0 && cSel < cStops.length - 1
  // The selected stop's hue, saturation and value (0..1) as the sliders left them. Taken from its colour only when that
  // changes another way: black has every hue and saturation, grey every hue, so reading them back would reset them.
  property var cHsv: [0, 1, 1]
  function syncHsv() {
    if (cSel < 0 || cSel >= cStops.length || !cStops[cSel]) return
    const rgb = Colour.parseRgb(cStops[cSel][1])
    cHsv = Colour.rgbToHsv(rgb[0], rgb[1], rgb[2])
  }
  // Stops are stored 0..1 and shown in the units of the previewed LED's source, as mystic-sync's composer did:
  // degrees or load across its range, fan duty across its curve's range, and % of range for hottest/busiest/off.
  readonly property string cSource: service ? (cLed === "gpu" ? service.gpuSource : service.caseSource) : ""
  readonly property var cRange: service && service.ranges[cSource] !== undefined ? service.ranges[cSource] : null
  // A fan source spans its own curve's lowest to highest duty (fans, cpu-fans, gpu-curve).
  readonly property var cRoleRange: service && service.spans[cSource] !== undefined ? service.spans[cSource] : null
  readonly property string cUnit: cRange ? (cSource.indexOf("temp") >= 0 ? "temp" : "load") : cRoleRange ? "duty" : "range"
  readonly property var cSpan: cRange ? cRange : cRoleRange ? cRoleRange : [0, 100]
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
  function loadPalette(name, forceDuplicate) {
    var pal = palettes[name]
    if (!pal) return
    var stops = Array.isArray(pal) ? pal : pal.stops
    cStops = stops.map(function(s) { return [s[0], s[1]] })
    cSpace = pal.space || "oklch"
    cName = (forceDuplicate || builtinPalettes.indexOf(name) >= 0) ? (name + "-2").slice(0, 24) : name
    if (ui) ui.composeTab.nameInput.text = cName
    cError = ""
    select(-1)
  }
  function syncHexField() {
    if (!ui) return
    if (cSel >= 0 && cSel < cStops.length && cStops[cSel]) ui.composeTab.hexInput.text = cStops[cSel][1]
  }
  function select(i) {
    cSel = i
    syncHsv()
    syncHexField()
    pushPreview()
  }
  function pushPreview() {
    if (service) service.preview(cLed, opened && activeTab === "compose" && cSel >= 0 && cStops[cSel] ? cStops[cSel][1] : "")
  }
  function editStop(i, pos, color, from) {   // from: "hex" (its field), "hsv" (the sliders), or neither
    const recolour = cStops[i][1] !== color
    var s = cStops.slice()
    s[i] = [pos, color]
    cStops = s
    if (from !== "hex") syncHexField()
    if (recolour && from !== "hsv" && i === cSel) syncHsv()
    pushPreview()
  }
  function setHsv(h, s, v) {
    if (cSel < 0 || !cStops[cSel]) return
    cHsv = [h, s, v]
    var rgb = Colour.hsvToRgb(h, s, v)
    editStop(cSel, cStops[cSel][0], Colour.hex(rgb[0], rgb[1], rgb[2]), "hsv")
  }
  function addStopAt(pos) {
    if (cStops.length >= 8) return
    var p = Math.round(Math.max(0.02, Math.min(0.98, pos)) * 100) / 100
    var idx = cStops.length - 1
    for (let k = 1; k < cStops.length; k++) {
      if (p < cStops[k][0]) { idx = k; break }
    }
    var col = Colour.sample({ space: cSpace, stops: cStops }, p)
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
      cError = strings.t("composer.too_many").arg(maxCustomPalettes)
      return
    }
    custom[cName] = { space: cSpace, stops: cStops }
    cError = ""
    saveSettings({ palettes: custom, palette: cName })
    activeTab = "overview"
    select(-1)
  }
  function deletePalette() {
    cError = ""
    saveSettings(Settings.deletePalette(settings, cName))
    activeTab = "overview"
    select(-1)
  }

  onOpenedChanged: {
    if (!opened) { activeTab = "overview"; select(-1); keySheet = false; cursor = null; confirmOpen = false }
    else if (ui) ui.overviewTab.temperatureGraph.requestPaint()
  }
  onActiveTabChanged: {
    if (activeTab === "compose") {
      if (service) loadPalette(service.casePalette, false)
    } else {
      select(-1)
    }
    if (!ui) return
    if (activeTab === "overview") ui.overviewTab.temperatureGraph.requestPaint()
    ui.scrollView.ScrollBar.vertical.position = 0
    // A field clicked on the last tab is hidden now, and would keep the keyboard from the tab keys.
    if (opened) ui.forceActiveFocus()
  }

  onExpandedChanged: {
    cursor = null
    if (!ui) return
    ui.scrollView.ScrollBar.vertical.position = 0
    if (opened) ui.forceActiveFocus()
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
      if (root.opened && root.activeTab === "overview" && root.ui)
        root.ui.overviewTab.temperatureGraph.requestPaint()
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
    function scene(name: string): string { return root.applyScene(name) ? "ok" : "no scene " + name }
    function nextScene(): string { return root.nextScene() || "no scenes" }
    function status(): string {
      const s = root.service ? root.service.status : {}
      return JSON.stringify({ enabled: s.enabled, cpu: s.cpu, gpu: s.gpu, cpu_load: s.cpu_load, gpu_load: s.gpu_load,
                              case: s.case, gpu_led: s.gpu_led, lights_off: s.lights_off, health: s.health,
                              fans: root.service ? root.service.fans : [], gpu_fan: s.gpu_fan, cc: s.cc,
                              roles: root.service ? root.service.roles : {} })
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    foreground: root.ink
    active: root.warn
    text: root.vertical ? "" : root.glyph + (root.hotText === "" ? "" : " " + root.hotText) + (root.heldMark === "" ? "" : " " + root.heldMark)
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
      if (root.heldRoles.length > 0)
        base = strings.t("bar.tooltip.held").arg(base).arg(root.heldRoles.map(r => strings.t("fans.held_role")
          .arg(strings.t("role." + r)).arg(Commons.I18n.formatNumber(root.cc.hold[r]))).join(", "))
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
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(root.expanded ? 760 : 360))
    // One frame for every tab, tall enough for all of Overview, so switching tabs doesn't resize the card;
    // Compose and Setup scroll under the tabs.
    contentHeight: panel.cappedContentHeight(Style.space(830))

    // Built the first time the panel opens; root code reaches it through ui.
    content: PanelKeyCatcher {
      id: keyCatcher
      property alias scrollView: scrollArea
      property alias scrollColumn: column
      property alias confirmDialog: confirmDialog
      property alias overviewTab: overviewTab
      property alias composeTab: composeTab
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
            PlainText {
              text: "󰈐"
              color: root.ink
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

        PlainText {
          visible: root.service !== null && root.service.paused
          width: parent.width
          wrapMode: Text.WordWrap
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

      PlainText {                   // the keys, as jonasbove.devices lists its own under the list
        id: keyHint
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        horizontalAlignment: Text.AlignHCenter
        color: Qt.darker(root.popupText, 1.8)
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

          FansView {
            visible: root.expanded
            width: parent.width
            widget: root
          }

          OverviewTab {
            id: overviewTab
            visible: !root.expanded && root.activeTab === "overview"
            width: parent.width
            widget: root
          }

          ComposeTab {
            id: composeTab
            visible: !root.expanded && root.activeTab === "compose"
            width: parent.width
            widget: root
          }

          SetupTab {
            visible: !root.expanded && root.activeTab === "setup"
            width: parent.width
            widget: root
          }
        }
      }

      ConfirmDialog {
        id: confirmDialog
        anchors.fill: parent
        z: 20
        opened: root.confirmOpen
        message: root.confirmMessage
        confirmText: strings.t(root.confirmKind === "restore" ? "cc.restore" : root.confirmKind === "preset" ? "fans.switch"
          : root.confirmKind === "hold" ? "fans.hold_button" : "cards.apply")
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
              PlainText {
                width: Style.space(96)
                color: Commons.Color.accent
                font.pixelSize: Style.font.bodySmall
                font.bold: true
                text: keyRow.modelData.keys
              }
              PlainText {
                width: parent.width - Style.space(104)
                wrapMode: Text.WordWrap
                font.pixelSize: Style.font.bodySmall
                text: strings.t(keyRow.modelData.text)
              }
            }
          }
          PlainText {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            color: Qt.darker(root.popupText, 1.8)
            text: strings.t("keys.back")
          }
        }
      }
    }
  }
}
