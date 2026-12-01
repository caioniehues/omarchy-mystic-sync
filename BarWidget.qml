import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "caio.thermal-rgb"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property var service: bar && bar.shell ? bar.shell.serviceFor(moduleName) : null
  readonly property var health: service ? service.health : ({})
  readonly property bool warn: !service || !service.healthy
  readonly property color foregroundColor: bar ? bar.barForeground : Commons.Color.foreground

  // The live case colour, typed as a colour so its channels can be read.
  readonly property color caseColour: service && service.caseColor !== ""
    ? service.caseColor : foregroundColor

  // Pulled toward the bar text, so it stays readable on any theme.
  readonly property color ink: Qt.rgba(caseColour.r * 0.72 + foregroundColor.r * 0.28,
                                       caseColour.g * 0.72 + foregroundColor.g * 0.28,
                                       caseColour.b * 0.72 + foregroundColor.b * 0.28, 1)

  readonly property var problems: {
    var out = []
    if (!service) out.push(strings.t("health.service"))
    else if (!service.engineRunning) {
      out.push(strings.t("health.engine").arg(service.lastError !== "" ? service.lastError : strings.t("health.engine.crashed")))
    }
    for (var key in health)
      if (health[key] !== "ok" && health[key] !== "defaults")
        out.push(strings.t("health." + key).arg(health[key]))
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
    for (var key in settings) if (key !== "id") entry[key] = settings[key]
    for (var k in change) {
      if (change[k] === undefined) delete entry[k]
      else entry[k] = change[k]
    }
    bar.shell.updateEntryInline(moduleName, entry)
  }

  readonly property var palettes: service ? service.palettes : ({})
  readonly property var paletteNames: Object.keys(palettes)
  readonly property var builtinPalettes: ["hue", "thermal", "ice-fire", "traffic", "violet"]
  // Colours that look the same on both fan models (README, "Mixed fan models").
  readonly property var matchedColors: ["#ff0000", "#00ff00", "#0000ff", "#5a00ff", "#b400ff", "#ff00ff"]

  function hex(r, g, b) {
    return "#" + [r, g, b].map(function(v) { return ("0" + Math.max(0, Math.min(255, Math.round(v))).toString(16)).slice(-2) }).join("")
  }
  function channel(h, i) { return parseInt(h.substr(1 + 2 * i, 2), 16) }
  // stops: [[position, "#rrggbb"], ...]; the same blend as engine.palette_colour.
  function sample(stops, t) {
    if (!stops || !stops.length) return "#000000"
    for (var i = 1; i < stops.length; i++) {
      if (t <= stops[i][0]) {
        var a = stops[i - 1], b = stops[i], f = b[0] === a[0] ? 0 : (t - a[0]) / (b[0] - a[0])
        function mix(k) { return root.channel(a[1], k) + (root.channel(b[1], k) - root.channel(a[1], k)) * f }
        return root.hex(mix(0), mix(1), mix(2))
      }
    }
    return stops[stops.length - 1][1]
  }
  function paletteAt(x) { return sample(palettes[service ? service.palette : "hue"], x) }

  // ---- palette composer: edits a copy; Save writes it into the widget's settings ----
  property bool composing: false
  property string cName: ""
  property var cStops: []          // [[position 0..1, "#rrggbb"], ...], first at 0, last at 1
  property int cSel: -1            // selected stop; while >= 0 it is shown on cLed
  property string cLed: "case"
  property string cError: ""
  readonly property bool cMiddle: cSel > 0 && cSel < cStops.length - 1

  function loadPalette(name) {
    if (!palettes[name]) return
    cStops = palettes[name].map(function(s) { return [s[0], s[1]] })
    cName = builtinPalettes.indexOf(name) >= 0 ? name + "-2" : name
    cError = ""
    select(-1)
  }
  function select(i) {
    cSel = i
    pushPreview()
  }
  function pushPreview() {
    if (service) service.preview(cLed, popupOpen && composing && cSel >= 0 && cStops[cSel] ? cStops[cSel][1] : "")
  }
  function editStop(i, pos, color) {
    var s = cStops.slice()
    s[i] = [pos, color]
    cStops = s
    pushPreview()
  }
  function setChannel(ch, v) {
    var c = [0, 1, 2].map(function(k) { return root.channel(root.cStops[root.cSel][1], k) })
    c[ch] = v
    editStop(cSel, cStops[cSel][0], hex(c[0], c[1], c[2]))
  }
  function addStop() {             // split the widest gap, starting with the colour already there
    var s = cStops, i = 0
    for (var k = 1; k < s.length - 1; k++) if (s[k + 1][0] - s[k][0] > s[i + 1][0] - s[i][0]) i = k
    var p = Math.round((s[i][0] + s[i + 1][0]) * 50) / 100
    var next = s.slice()
    next.splice(i + 1, 0, [p, sample(s, p)])
    cStops = next
    select(i + 1)
  }
  function removeStop() {
    var s = cStops.slice()
    s.splice(cSel, 1)
    cStops = s
    select(-1)
  }
  function savePalette() {
    if (!/^[a-z0-9-]{1,24}$/.test(cName) || builtinPalettes.indexOf(cName) >= 0) {
      cError = strings.t("composer.bad_name")
      return
    }
    var custom = settings.palettes && typeof settings.palettes === "object" ? JSON.parse(JSON.stringify(settings.palettes)) : {}
    custom[cName] = cStops
    cError = ""
    saveSettings({ palettes: custom, palette: cName })
  }
  function deletePalette() {
    var custom = JSON.parse(JSON.stringify(settings.palettes || {}))
    delete custom[cName]
    saveSettings({ palettes: custom, palette: settings.palette === cName ? "hue" : settings.palette })
  }

  property bool popupOpen: false
  function close() { popupOpen = false }
  onPopupOpenChanged: if (!popupOpen) { composing = false; select(-1) }

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    foreground: root.ink
    active: root.warn
    text: (root.warn ? "󱑬" : "󰈐") + (root.vertical || !root.service || root.service.hot === null
      ? "" : " " + Commons.I18n.formatNumber(Math.round(root.service.hot)) + "°")
    tooltipText: root.service && root.service.cpu !== null && root.service.gpu !== null
      ? strings.t("bar.tooltip")
          .arg(Commons.I18n.formatNumber(Math.round(root.service.cpu)))
          .arg(Commons.I18n.formatNumber(Math.round(root.service.gpu)))
          .arg(Commons.I18n.formatNumber(root.service.fans.length > 2 ? root.service.fans[2].duty : 0))
      : strings.t("bar.tooltip.missing")
    onPressed: function(mouseButton) {
      if (mouseButton !== Qt.RightButton) root.popupOpen = !root.popupOpen
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(320))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(8)

      Row {
        spacing: Style.space(12)
        Text {
          textFormat: Text.PlainText
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          text: strings.t("popup.cpu").arg(root.service && root.service.cpu !== null
            ? Commons.I18n.formatNumber(root.service.cpu, 1) : "--")
        }
        Text {
          textFormat: Text.PlainText
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          text: strings.t("popup.gpu").arg(root.service && root.service.gpu !== null
            ? Commons.I18n.formatNumber(root.service.gpu, 1) : "--")
        }
      }

      // The colour scale with a marker at the current load.
      Item {
        id: scale
        width: parent.width
        height: Style.space(10)

        Row {
          anchors.fill: parent
          Repeater {
            model: 40
            Rectangle {
              required property int index
              width: scale.width / 40
              height: scale.height
              color: root.paletteAt((index + 0.5) / 40)
            }
          }
        }
        Rectangle {
          width: Style.space(2)
          height: scale.height + Style.space(4)
          y: -Style.space(2)
          color: Commons.Color.popups.text
          x: Math.max(0, Math.min(1, root.service ? root.service.progress : 0)) * (scale.width - width)
        }
      }

      Row {
        spacing: Style.space(12)
        Rectangle {
          width: Style.space(10)
          height: Style.space(10)
          color: root.service && root.service.caseColor !== "" ? root.service.caseColor : "transparent"
          border.color: Commons.Color.popups.text
          border.width: 1
        }
        Text {
          textFormat: Text.PlainText
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
          text: strings.t("popup.case")
        }
        Rectangle {
          width: Style.space(10)
          height: Style.space(10)
          color: root.service && root.service.gpuColor !== "" ? root.service.gpuColor : "transparent"
          border.color: Commons.Color.popups.text
          border.width: 1
        }
        Text {
          textFormat: Text.PlainText
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
          text: strings.t("popup.gpu_led")
        }
      }

      // Palettes: click one to use it.
      Flow {
        visible: !root.composing
        width: parent.width
        spacing: Style.space(6)
        Repeater {
          model: root.paletteNames
          Rectangle {
            required property string modelData
            readonly property bool current: root.service && root.service.palette === modelData
            width: Style.space(96)
            height: chipLabel.implicitHeight + Style.space(14)
            color: "transparent"
            border.width: current ? 2 : 1
            border.color: current ? Commons.Color.popups.text : Qt.darker(Commons.Color.popups.text, 2)
            Row {
              id: chipStrip
              x: Style.space(3)
              y: Style.space(3)
              Repeater {
                model: 16
                Rectangle {
                  required property int index
                  width: (Style.space(96) - Style.space(6)) / 16
                  height: Style.space(6)
                  color: root.sample(root.palettes[parent.parent.modelData], index / 15)
                }
              }
            }
            Text {
              id: chipLabel
              anchors.horizontalCenter: parent.horizontalCenter
              y: Style.space(10)
              textFormat: Text.PlainText
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              text: parent.modelData
            }
            MouseArea {
              anchors.fill: parent
              cursorShape: Qt.PointingHandCursor
              onClicked: root.saveSettings({ palette: parent.modelData })
            }
          }
        }
      }

      Column {
        id: composer
        visible: root.composing
        width: parent.width
        spacing: Style.space(8)

        Text {
          textFormat: Text.PlainText
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          font.bold: true
          text: strings.t("composer.title")
        }
        TextField {
          width: parent.width
          text: root.cName
          placeholderText: strings.t("composer.name")
          foreground: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          onTextEdited: root.cName = text
        }
        Row {                    // the palette as the LEDs sweep through it
          width: parent.width
          height: Style.space(18)
          Repeater {
            model: 64
            Rectangle {
              required property int index
              width: composer.width / 64
              height: parent.height
              color: root.sample(root.cStops, index / 63)
            }
          }
        }
        Item {                   // stops: click one to edit it and show it on the LEDs
          width: parent.width
          height: Style.space(22)
          Repeater {
            model: root.cStops
            Rectangle {
              required property var modelData
              required property int index
              x: modelData[0] * (parent.width - width)
              width: Style.space(20)
              height: Style.space(20)
              color: modelData[1]
              border.width: index === root.cSel ? 3 : 1
              border.color: index === root.cSel ? Commons.Color.popups.text : Qt.darker(Commons.Color.popups.text, 2)
              MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: root.select(root.cSel === parent.index ? -1 : parent.index)
              }
            }
          }
        }

        Column {
          visible: root.cSel >= 0 && root.cSel < root.cStops.length
          width: parent.width
          spacing: Style.space(6)
          readonly property var stop: visible ? root.cStops[root.cSel] : [0, "#000000"]

          Text {
            width: parent.width
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
            text: strings.t("composer.stop").arg(root.cSel + 1).arg(Math.round(parent.stop[0] * 100))
          }
          ButtonGroup {
            options: [{ value: "case", label: strings.t("popup.case") }, { value: "gpu", label: strings.t("popup.gpu_led") }]
            value: root.cLed
            foreground: Commons.Color.popups.text
            fontFamily: Style.font.family
            onChanged: function(v) { root.service.preview(root.cLed, ""); root.cLed = v; root.pushPreview() }
          }
          Row {
            visible: root.cMiddle
            spacing: Style.space(8)
            Text {
              width: Style.space(36)
              anchors.verticalCenter: parent.verticalCenter
              textFormat: Text.PlainText
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              text: strings.t("composer.position")
            }
            PanelSlider {
              width: composer.width - Style.space(44)
              height: Style.space(28)
              bar: root.bar
              minimum: root.cMiddle ? Math.round(root.cStops[root.cSel - 1][0] * 100) + 1 : 1
              maximum: root.cMiddle ? Math.round(root.cStops[root.cSel + 1][0] * 100) - 1 : 99
              step: 1
              integer: true
              value: root.cMiddle ? Math.round(root.cStops[root.cSel][0] * 100) : 0
              onMoved: function(v) { root.editStop(root.cSel, v / 100, root.cStops[root.cSel][1]) }
            }
          }
          Repeater {
            model: ["R", "G", "B"]
            Row {
              required property string modelData
              required property int index
              spacing: Style.space(8)
              Text {
                width: Style.space(36)
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                color: Commons.Color.popups.text
                font.family: Style.font.family
                font.pixelSize: Style.font.body
                text: parent.modelData
              }
              PanelSlider {
                width: composer.width - Style.space(44)
                height: Style.space(28)
                bar: root.bar
                minimum: 0
                maximum: 255
                step: 1
                integer: true
                value: root.cSel >= 0 && root.cStops[root.cSel] ? root.channel(root.cStops[root.cSel][1], parent.index) : 0
                onMoved: function(v) { root.setChannel(parent.index, v) }
              }
            }
          }
          Row {
            spacing: Style.space(6)
            TextField {
              width: Style.space(100)
              text: parent.parent.stop[1]
              foreground: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              onAccepted: if (/^#[0-9a-fA-F]{6}$/.test(text)) root.editStop(root.cSel, root.cStops[root.cSel][0], text.toLowerCase())
            }
            Repeater {           // known to match on both fan models
              model: root.matchedColors
              Rectangle {
                required property string modelData
                anchors.verticalCenter: parent.verticalCenter
                width: Style.space(20)
                height: Style.space(20)
                color: modelData
                border.width: 1
                border.color: Qt.darker(Commons.Color.popups.text, 2)
                MouseArea {
                  anchors.fill: parent
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.editStop(root.cSel, root.cStops[root.cSel][0], parent.modelData)
                }
              }
            }
          }
        }

        Flow {
          width: parent.width
          spacing: Style.space(6)
          Button {
            text: strings.t("composer.add")
            enabled: root.cStops.length < 8
            bordered: true
            foreground: Commons.Color.popups.text
            onClicked: root.addStop()
          }
          Button {
            text: strings.t("composer.remove")
            enabled: root.cMiddle
            bordered: true
            foreground: Commons.Color.popups.text
            onClicked: root.removeStop()
          }
          Button {
            text: strings.t("composer.save")
            bordered: true
            foreground: Commons.Color.popups.text
            onClicked: root.savePalette()
          }
          Button {
            text: strings.t("composer.delete")
            visible: root.settings.palettes !== undefined && root.settings.palettes !== null
              && root.settings.palettes[root.cName] !== undefined
            bordered: true
            foreground: Commons.Color.popups.text
            onClicked: root.deletePalette()
          }
          Button {
            text: strings.t("composer.back")
            bordered: true
            foreground: Commons.Color.popups.text
            onClicked: { root.composing = false; root.select(-1) }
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

      Column {
        visible: !root.composing
        width: parent.width
        spacing: Style.space(2)
        Repeater {
          model: root.service ? root.service.fans : []
          Text {
            required property var modelData
            width: parent.width
            textFormat: Text.PlainText
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
            text: strings.t("popup.fan")
              .arg(modelData.label)
              .arg(Commons.I18n.formatNumber(modelData.rpm === null ? 0 : modelData.rpm))
              .arg(Commons.I18n.formatNumber(modelData.duty === null ? 0 : modelData.duty))
          }
        }
      }

      Column {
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

      Row {
        visible: !root.composing
        spacing: Style.space(8)
        Button {
          text: strings.t("popup.compose")
          foreground: Commons.Color.popups.text
          enabled: root.service && root.service.engineRunning
          onClicked: { root.loadPalette(root.service.palette); root.composing = true }
        }
        Button {
          text: strings.t("popup.curves")
          foreground: Commons.Color.popups.text
          onClicked: root.bar.run("xdg-open http://127.0.0.1:11987")
        }
        Button {
          text: strings.t("popup.reset")
          foreground: Commons.Color.popups.text
          enabled: root.service && root.service.engineRunning
          onClicked: if (root.service) root.service.resetLeds()
        }
      }
    }
  }
}
