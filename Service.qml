import QtQuick
import Quickshell.Io
import qs.Commons as Commons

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
  readonly property var fans: status.fans !== undefined ? status.fans : []
  readonly property var gpuFan: status.gpu_fan ? status.gpu_fan : null
  // CoolerControl through the engine: auth, busy, error, identify, snapshot; and the plan for the last cc_plan.
  readonly property var cc: status.cc ? status.cc : null
  readonly property var ccPlan: status.cc_plan ? status.cc_plan : null
  // Each fan role's CoolerControl tuning, offset and curve range (engine.py role_settings).
  readonly property var roles: status.roles ? status.roles : ({})
  function ccSend(msg) { if (engine.running) engine.write(JSON.stringify(msg) + "\n") }
  // Each fan's rpm over the last minute, by label, for the wide view's cards.
  property var rpmHistory: ({})
  readonly property var history: status.history !== undefined ? status.history : []
  readonly property string caseColor: status.case !== undefined ? String(status.case) : ""
  readonly property string gpuColor: status.gpu_led !== undefined ? String(status.gpu_led) : ""
  readonly property real progress: status.x !== undefined ? Number(status.x) : 0
  readonly property real gpuProgress: status.gpu_x !== undefined ? Number(status.gpu_x) : 0
  readonly property bool dark: Boolean(status.dark)
  readonly property bool paused: status.enabled === false
  readonly property var ranges: status.ranges !== undefined ? status.ranges : ({})
  readonly property real floor: status.floor !== undefined ? Number(status.floor) : 30
  readonly property var headers: status.headers !== undefined ? status.headers : ({})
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
  // Updated only when the palette map changes, so the popup's palette picker doesn't rebuild every second.
  property var palettes: ({})
  property string _palettesJson: ""
  readonly property var configErrors: status.config_errors !== undefined ? status.config_errors : []
  readonly property string resetError: status.reset_error !== undefined ? String(status.reset_error) : ""
  // "defaults" only means CoolerControl's config was unreadable, which the engine covers for.
  readonly property bool healthy: {
    if (resetError !== "") return false
    for (const key in health)
      if (health[key] !== "ok" && health[key] !== "defaults") return false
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
    if (line.length > 16384) return
    try {
      const next = JSON.parse(line)
      if (!next || typeof next !== "object") return
      if (next.palettes !== undefined) {
        const pj = JSON.stringify(next.palettes)
        if (pj !== _palettesJson) {
          _palettesJson = pj
          palettes = next.palettes
        }
      }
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
