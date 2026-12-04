import QtQuick
import Quickshell.Io
import qs.Commons as Commons
import "History.js" as History

// The plugin's service: runs engine.py, which turns sources into LED colours and
// drives the MSI Mystic Light board and Sapphire Nitro Glow GPU LED.
Item {
  id: root
  visible: false

  property var shell: null
  property var manifest: null

  readonly property string scriptPath: manifest && manifest.__sourceDir
    ? String(manifest.__sourceDir) + "/engine.py" : ""

  property var status: ({})
  readonly property var cpu: status.cpu !== undefined ? status.cpu : null
  readonly property var gpu: status.gpu !== undefined ? status.gpu : null
  readonly property var hot: status.hot !== undefined ? status.hot : null
  readonly property var cpuLoad: status.cpu_load !== undefined ? status.cpu_load : null
  readonly property var gpuLoad: status.gpu_load !== undefined ? status.gpu_load : null
  // Each fan with its curves, which come only when CoolerControl's config changes (engine.py split_curves).
  readonly property var fans: (status.fans || []).map(function(f) { return Object.assign({}, curves[f.label], f) })
  readonly property var gpuFan: status.gpu_fan ? status.gpu_fan : null
  // CoolerControl through the engine: auth, busy, error, identify, snapshot; and the plan for the last cc_plan.
  readonly property var cc: status.cc ? status.cc : null
  readonly property var ccPlan: status.cc_plan ? status.cc_plan : null
  // These come only when they change (engine.py only_changed); each holds until the next. roles: each fan role's
  // CoolerControl tuning and curve range (engine.py role_settings); presets: FAN PRESETS' rows and the preset each runs
  // (engine.py preset_status); curves: what CoolerControl drives each fan by, by label; lists: what the panel offers,
  // sent once per start (engine.py LISTS).
  property var roles: ({})
  property var presets: ({})
  property var curves: ({})
  property var lists: ({ sources: [], effects: [], palettes: [], board_rests: [], gpu_rests: [], max_palettes: 0,
                         max_scenes: 0, roles: [], presets: [] })
  property var palettes: ({})
  // The saved lighting scenes, as the engine took them (engine.py SCENE_KEYS): {name: {caseSource, ...}}.
  property var scenes: ({})
  // CoolerControl's Modes, [{uid, name}], for the game mode picker (engine.py cc_modes).
  property var modes: []
  // The game Mode is on: a window tagged game is open, or closed less than 30 s ago (engine.py game_job).
  readonly property bool gaming: Boolean(status.game)
  function ccSend(msg) { if (engine.running) engine.write(JSON.stringify(msg) + "\n") }
  // Each fan's rpm over the last minute, by label, for the wide view's cards.
  property var rpmHistory: ({})
  // CPU and GPU temperatures over 1 min, 10 min and 1 h (History.js), kept across engine restarts.
  property var history: History.empty()
  readonly property string caseColor: status.case !== undefined ? String(status.case) : ""
  readonly property string gpuColor: status.gpu_led !== undefined ? String(status.gpu_led) : ""
  readonly property real progress: status.x !== undefined ? Number(status.x) : 0
  readonly property real gpuProgress: status.gpu_x !== undefined ? Number(status.gpu_x) : 0
  readonly property bool dark: Boolean(status.dark)
  readonly property bool paused: status.enabled === false
  readonly property var ranges: status.ranges !== undefined ? status.ranges : ({})
  // The duty range each fan source runs over (engine.py fan_span): {"fans": [lo, hi], ...}.
  readonly property var spans: status.spans !== undefined ? status.spans : ({})
  readonly property var seen: status.seen !== undefined ? status.seen : ({})
  readonly property string restBoard: status.rest_board !== undefined ? String(status.rest_board) : "rainbow-wave"
  readonly property string restGpu: status.rest_gpu !== undefined ? String(status.rest_gpu) : "rainbow"
  readonly property string boardInfo: status.board_info !== undefined ? String(status.board_info) : ""
  readonly property bool lightsOff: Boolean(status.lights_off)
  readonly property int brightness: status.brightness !== undefined ? Number(status.brightness) : 100
  readonly property string ambientDim: status.ambient_dim !== undefined ? String(status.ambient_dim) : ""
  readonly property string caseSource: status.case_source !== undefined ? String(status.case_source) : "fans"
  readonly property string gpuSource: status.gpu_source !== undefined ? String(status.gpu_source) : "gpu-curve"
  // Not "palette": every Item has one.
  readonly property string casePalette: status.palette !== undefined ? String(status.palette) : "hue"
  readonly property string gpuPalette: status.gpu_palette !== undefined ? String(status.gpu_palette) : ""
  readonly property string effect: status.effect !== undefined ? String(status.effect) : "solid"
  readonly property var health: status.health !== undefined ? status.health : ({})
  // What the engine flashes the LEDs red for (engine.py alerts_now): "cpu", "gpu", "fan:<label>", "test".
  readonly property var alerts: status.alert !== undefined ? status.alert : []
  property var _alerted: []
  // One critical notification as each alert starts, a low one as it clears.
  onAlertsChanged: {
    for (const a of alerts) if (_alerted.indexOf(a) < 0) notifyAlert(a, false)
    for (const a of _alerted) if (alerts.indexOf(a) < 0) notifyAlert(a, true)
    _alerted = alerts
  }
  function notifyAlert(alert, cleared) {
    const kind = alert.indexOf("fan:") === 0 ? "fan" : alert
    const temp = kind === "cpu" ? cpu : gpu
    const what = kind === "fan" ? alert.slice(4) : Commons.I18n.formatNumber(temp === null ? 0 : Math.round(temp))
    Commons.Util.execArgv(["omarchy-notification-send", "-u", cleared ? "low" : "critical",
                           "-g", kind === "fan" ? "󱑬" : "󰸁", strings.t("alert.title"),
                           strings.t("alert." + kind + (cleared ? ".clear" : "")).arg(what)])
  }
  readonly property var configErrors: status.config_errors !== undefined ? status.config_errors : []
  readonly property string resetError: status.reset_error !== undefined ? String(status.reset_error) : ""
  readonly property bool healthy: {
    if (resetError !== "") return false
    for (const key in health)
      if (health[key] !== "ok") return false
    return engineRunning
  }

  property bool engineRunning: false
  property string lastError: ""
  property int restartDelay: 2
  property double startedAt: 0

  function colorToHex(c) {
    function ch(v) { return ("0" + Math.max(0, Math.min(255, Math.round(v * 255))).toString(16)).slice(-2) }
    return "#" + ch(c.r) + ch(c.g) + ch(c.b)
  }

  readonly property var themeColors: [
    colorToHex(Commons.Color.accent),
    colorToHex(Commons.Color.warning),
    colorToHex(Commons.Color.urgent)
  ]
  onThemeColorsChanged: sendTheme()

  function sendTheme() {
    if (engine.running) engine.write(JSON.stringify({ cmd: "theme", colors: themeColors }) + "\n")
  }

  function resetLeds() {
    if (engine.running) engine.write("{\"cmd\":\"reset\"}\n")
  }

  // The bar widget's settings; resent whenever the engine (re)starts.
  property var config: ({})
  function configure(settings) {
    config = settings || {}
    sendConfig()
  }
  function sendConfig() {
    var msg = { cmd: "config" }
    for (const key in config) if (key !== "cmd") msg[key] = config[key]
    if (engine.running) engine.write(JSON.stringify(msg) + "\n")
  }

  // Shows a colour on one or both LEDs ("case", "gpu", "both") for the composer; "" ends it.
  property var previewing: null
  function preview(led, color) {
    previewing = color !== "" ? { cmd: "preview", led: led, color: color } : null
    if (engine.running) engine.write(JSON.stringify(previewing || { cmd: "preview" }) + "\n")
  }
  function sweep(led, stops, space) {
    previewing = null
    if (engine.running) engine.write(JSON.stringify({ cmd: "sweep", led: led, stops: stops, space: space }) + "\n")
  }
  Timer {  // the engine drops a preview after 3 s, so a closed shell can't leave it stuck
    interval: 1000
    repeat: true
    running: root.previewing !== null
    onTriggered: if (engine.running) engine.write(JSON.stringify(root.previewing) + "\n")
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Process {
    id: engine
    command: ["/usr/bin/python3", "-u", root.scriptPath]
    running: root.scriptPath !== ""
    stdinEnabled: true
    stdout: SplitParser { onRead: function(line) { root.readStatus(line) } }
    stderr: SplitParser { onRead: function(line) { root.lastError = String(line).slice(0, 300) } }
    onStarted: {
      root.engineRunning = true
      root.startedAt = Date.now()
      root.sendTheme()
      root.sendConfig()
    }
    onExited: {
      root.engineRunning = false
      // Back off from 2 s to 60 s, and start over after a run of five minutes.
      root.restartDelay = Date.now() - root.startedAt > 300000 ? 2 : Math.min(60, root.restartDelay * 2)
      engineRestart.interval = root.restartDelay * 1000
      engineRestart.start()
    }
  }

  Timer {
    id: engineRestart
    repeat: false
    onTriggered: engine.running = true
  }

  function readStatus(line) {
    try {
      const next = JSON.parse(line)
      if (!next || typeof next !== "object") return
      if (next.palettes !== undefined) palettes = next.palettes
      if (next.roles !== undefined) roles = next.roles
      if (next.presets !== undefined) presets = next.presets
      if (next.curves !== undefined) curves = next.curves
      if (next.lists !== undefined) lists = next.lists
      if (next.scenes !== undefined) scenes = next.scenes
      if (next.modes !== undefined) modes = next.modes
      history = History.add(history, next.cpu === undefined ? null : next.cpu, next.gpu === undefined ? null : next.gpu)
      status = next
      const h = {}
      for (const f of (next.fans || []).concat(next.gpu_fan ? [next.gpu_fan] : []))
        h[f.label] = (rpmHistory[f.label] || []).concat([f.rpm === null ? 0 : f.rpm]).slice(-60)
      rpmHistory = h
      engineRunning = true
      lastError = ""
    } catch (e) {
    }
  }
}
