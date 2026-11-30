import QtQuick
import Quickshell
import Quickshell.Io

// The plugin's service: runs engine.py, which turns the intake fans' duty and the
// GPU junction temperature into LED colours and drives the Mystic Light board and
// the Nitro Glow GPU LED. The engine prints one JSON status line per second,
// takes {"cmd":"reset"} on stdin, and exits when its stdin closes.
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
  readonly property var fans: status.fans !== undefined ? status.fans : []
  readonly property string caseColor: status.case !== undefined ? String(status.case) : ""
  readonly property string gpuColor: status.gpu_led !== undefined ? String(status.gpu_led) : ""
  readonly property real progress: status.x !== undefined ? Number(status.x) : 0
  readonly property var health: status.health !== undefined ? status.health : ({})
  // "defaults" only means CoolerControl's config was unreadable, which the engine covers for.
  readonly property bool healthy: {
    for (var key in health)
      if (health[key] !== "ok" && health[key] !== "defaults") return false
    return engineRunning
  }

  property bool engineRunning: false
  property string lastError: ""
  property int restartDelay: 2
  property double startedAt: 0

  function resetLeds() {
    if (engine.running) engine.write("{\"cmd\":\"reset\"}\n")
  }

  Process {
    id: engine
    command: ["python3", "-u", root.scriptPath]
    running: root.scriptPath !== ""
    stdinEnabled: true
    stdout: SplitParser { onRead: function(line) { root.readStatus(line) } }
    stderr: SplitParser { onRead: function(line) { root.lastError = String(line).slice(0, 300) } }
    onStarted: {
      root.engineRunning = true
      root.startedAt = Date.now()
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
    if (line.length > 8192) return
    try {
      var next = JSON.parse(line)
      if (!next || typeof next !== "object") return
      status = next
      engineRunning = true
      lastError = ""
    } catch (e) {
    }
  }
}
