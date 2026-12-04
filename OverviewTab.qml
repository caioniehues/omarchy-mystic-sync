pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Colour.js" as Colour
import "History.js" as History

// Overview: temperatures over 1 min, 10 min or 1 h, the palette and where each LED sits on it, scenes, brightness,
// the fans.
Column {
  id: tab
  // The bar widget that owns this (Panel.qml): its state, settings, strings and actions.
  required property var widget
  readonly property var strings: widget.tr
  property alias temperatureGraph: sparkline   // Panel.qml repaints it when the history moves
  // The window TEMPERATURE shows (History.js WINDOWS), kept while the shell runs.
  property string historyWindow: "1m"
  readonly property var points: widget.service ? widget.service.history[historyWindow] : []
  onHistoryWindowChanged: sparkline.requestPaint()
  property string sceneError: ""
  // The FANS rows repeat over the fans' labels, which change only when a fan comes or goes: service.fans is a new array
  // every second, and a Repeater over it would rebuild every row, so their duty bars would never animate.
  readonly property var fans: widget.service ? widget.service.fans : []
  property var fanLabels: []
  function syncFanLabels() {
    const labels = []
    for (const f of fans) labels.push(f.label)
    if (labels.join("\u0001") !== fanLabels.join("\u0001")) fanLabels = labels
  }
  onFansChanged: syncFanLabels()
  Component.onCompleted: syncFanLabels()
  spacing: Style.space(8)

  SectionHeader {
    icon: "󰔏"
    text: tab.strings.t("section.temperature")
    // In the colours of the graph's two lines, so the readings are its legend too.
    PlainText {
      font.bold: true
      text: tab.strings.t("popup.cpu").arg(tab.widget.service && tab.widget.service.cpu !== null
        ? Commons.I18n.formatNumber(tab.widget.service.cpu, 1) : "--")
    }
    PlainText {
      color: Commons.Color.warning
      font.bold: true
      text: tab.strings.t("popup.gpu").arg(tab.widget.service && tab.widget.service.gpu !== null
        ? Commons.I18n.formatNumber(tab.widget.service.gpu, 1) : "--")
    }
  }

  // CPU and GPU over the chosen window
  Canvas {
    id: sparkline
    width: parent.width
    height: Style.space(42)
    onPaint: {
      var ctx = getContext("2d")
      ctx.clearRect(0, 0, width, height)
      var hist = tab.points
      // Subtle background + 60°C / 80°C guide lines
      ctx.fillStyle = Qt.rgba(tab.widget.popupText.r, tab.widget.popupText.g, tab.widget.popupText.b, 0.06)
      ctx.fillRect(0, 0, width, height)
      ctx.strokeStyle = Qt.rgba(tab.widget.popupText.r, tab.widget.popupText.g, tab.widget.popupText.b, 0.14)
      ctx.lineWidth = 1
      var lo = 30, hi = 100
      for (const t of [60, 80]) {
        const y = height - ((t - lo) / (hi - lo)) * height
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke()
      }
      if (!hist || hist.length < 2) return
      for (const [idx, col] of [[0, tab.widget.popupText], [3, Commons.Color.warning]]) {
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

  // The window, and the lowest and highest reading in it, in the colours of the lines.
  Item {
    width: parent.width
    height: windowRow.implicitHeight
    Row {
      id: windowRow
      spacing: Style.space(4)
      Repeater {
        model: History.WINDOWS
        Button {
          required property string modelData
          text: tab.strings.t("history." + modelData)
          bordered: true
          selected: tab.historyWindow === modelData
          foreground: tab.widget.popupText
          fontSize: Style.font.caption
          horizontalPadding: Style.space(6)
          verticalPadding: Style.space(2)
          onClicked: tab.historyWindow = modelData
        }
      }
    }
    Row {
      readonly property var span: History.range(tab.points)
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(8)
      PlainText {
        visible: parent.span.cpu !== null
        text: visible ? tab.strings.t("history.cpu").arg(Commons.I18n.formatNumber(Math.round(parent.span.cpu[0])))
          .arg(Commons.I18n.formatNumber(Math.round(parent.span.cpu[1]))) : ""
      }
      PlainText {
        visible: parent.span.gpu !== null
        color: Commons.Color.warning
        text: visible ? tab.strings.t("history.gpu").arg(Commons.I18n.formatNumber(Math.round(parent.span.gpu[0])))
          .arg(Commons.I18n.formatNumber(Math.round(parent.span.gpu[1]))) : ""
      }
    }
  }

  PanelSeparator { foreground: tab.widget.popupText }

  SectionHeader {
    icon: "󰏘"
    text: tab.strings.t("section.palette")
    value: tab.widget.service ? tab.widget.service.casePalette : ""
  }

  // Palette colour scale with Case (bar) and GPU (dot) markers
  Item {
    id: paletteScale
    width: parent.width
    height: Style.space(10)
    readonly property real casePos: Math.max(0, Math.min(1, tab.widget.service ? tab.widget.service.progress : 0))
    readonly property real gpuPos: Math.max(0, Math.min(1, tab.widget.service ? tab.widget.service.gpuProgress : 0))

    Row {
      anchors.fill: parent
      Repeater {
        model: 48
        Rectangle {
          required property int index
          width: paletteScale.width / 48
          height: paletteScale.height
          color: tab.widget.paletteAt((index + 0.5) / 48)
        }
      }
    }
    Rectangle {
      width: Style.space(2)
      height: paletteScale.height + Style.space(4)
      y: -Style.space(2)
      color: tab.widget.popupText
      x: (LayoutMirroring.enabled ? 1 - paletteScale.casePos : paletteScale.casePos) * (paletteScale.width - width)
      Behavior on x { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }
    }
    Rectangle {
      visible: tab.widget.service !== null && (tab.widget.service.caseSource !== tab.widget.service.gpuSource || tab.widget.service.gpuPalette !== "")
      width: Style.space(6)
      height: Style.space(6)
      radius: width / 2
      y: paletteScale.height - height / 2
      color: tab.widget.service && tab.widget.service.gpuColor !== "" ? tab.widget.service.gpuColor : tab.widget.popupText
      border.color: tab.widget.popupText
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
      color: tab.widget.service && !tab.widget.service.dark && tab.widget.service.caseColor !== "" ? tab.widget.service.caseColor : "transparent"
      border.color: tab.widget.popupText
      border.width: 1
    }
    PlainText {
      anchors.verticalCenter: parent.verticalCenter
      font.pixelSize: Style.font.bodySmall
      text: tab.strings.t("popup.case_source").arg(tab.strings.t("source." + (tab.widget.service ? tab.widget.service.caseSource : "fans")))
    }
    Rectangle {
      anchors.verticalCenter: parent.verticalCenter
      width: Style.space(10)
      height: Style.space(10)
      radius: width / 2
      color: tab.widget.service && !tab.widget.service.dark && tab.widget.service.gpuColor !== "" ? tab.widget.service.gpuColor : "transparent"
      border.color: tab.widget.popupText
      border.width: 1
    }
    PlainText {
      anchors.verticalCenter: parent.verticalCenter
      font.pixelSize: Style.font.bodySmall
      text: tab.strings.t("popup.gpu_source").arg(tab.strings.t("source." + (tab.widget.service ? tab.widget.service.gpuSource : "gpu-curve")))
    }
  }

  // Palette picker chips
  Flow {
    width: parent.width
    spacing: Style.space(6)
    Repeater {
      model: tab.widget.paletteNames
      Rectangle {
        id: chip
        required property string modelData
        readonly property bool current: tab.widget.service && tab.widget.service.casePalette === modelData
        width: Style.space(104)
        height: chipLabel.implicitHeight + Style.space(14)
        radius: Style.cornerRadius
        color: "transparent"
        border.width: current ? 2 : 1
        border.color: current ? tab.widget.popupText : Qt.darker(tab.widget.popupText, 2)
        Row {
          x: Style.space(3)
          y: Style.space(3)
          Repeater {
            model: 18
            Rectangle {
              required property int index
              width: (Style.space(104) - Style.space(6)) / 18
              height: Style.space(6)
              color: Colour.sample(tab.widget.palettes[chip.modelData], index / 17)
            }
          }
        }
        PlainText {
          id: chipLabel
          anchors.horizontalCenter: parent.horizontalCenter
          y: Style.space(10)
          text: chip.modelData
        }
        MouseArea {
          anchors.fill: parent
          cursorShape: Qt.PointingHandCursor
          onClicked: tab.widget.saveSettings({ palette: chip.modelData })
        }
      }
    }
  }

  PanelSeparator { foreground: tab.widget.popupText }

  // Scenes: a chip per saved scene (the one that is on, outlined); the field names the scene to save or delete.
  SectionHeader {
    icon: "󱉓"
    text: tab.strings.t("section.scenes")
    value: tab.strings.t("scenes.count").arg(Commons.I18n.formatNumber(tab.widget.sceneNames.length))
      .arg(Commons.I18n.formatNumber(tab.widget.lists.max_scenes))
  }
  Flow {
    visible: tab.widget.sceneNames.length > 0
    width: parent.width
    spacing: Style.space(4)
    Repeater {
      model: tab.widget.sceneNames
      Button {
        required property string modelData
        text: modelData
        bordered: true
        foreground: tab.widget.popupText
        selected: tab.widget.sceneIsOn(modelData)
        onClicked: { tab.widget.applyScene(modelData); sceneField.text = modelData; tab.sceneError = "" }
      }
    }
  }
  Row {
    width: parent.width
    spacing: Style.space(6)
    TextField {
      id: sceneField
      width: parent.width - sceneSave.width - (sceneDelete.visible ? sceneDelete.width + parent.spacing : 0) - parent.spacing
      placeholderText: tab.strings.t("scenes.name")
      foreground: tab.widget.popupText
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
      onTextEdited: tab.sceneError = ""
      onAccepted: sceneSave.clicked()
    }
    Button {
      id: sceneSave
      anchors.verticalCenter: parent.verticalCenter
      text: tab.strings.t("scenes.save")
      iconText: "󰆓"
      bordered: true
      foreground: tab.widget.popupText
      enabled: sceneField.text.trim() !== ""
      onClicked: {
        tab.sceneError = tab.widget.saveScene(sceneField.text.trim())
        if (tab.sceneError === "") tab.widget.refocus()
      }
    }
    Button {
      id: sceneDelete
      anchors.verticalCenter: parent.verticalCenter
      visible: tab.widget.scenes[sceneField.text.trim()] !== undefined
      text: tab.strings.t("scenes.delete")
      iconText: "󰆴"
      foreground: tab.widget.popupText
      onClicked: { tab.widget.deleteScene(sceneField.text.trim()); sceneField.text = ""; tab.widget.refocus() }
    }
  }
  PlainText {
    visible: text !== ""
    width: parent.width
    wrapMode: Text.WordWrap
    color: tab.widget.alertColor
    text: tab.sceneError
  }

  PanelSeparator { foreground: tab.widget.popupText }

  SectionHeader {
    icon: "󰃟"
    text: tab.strings.t("section.brightness")
    // An ambient dim tells why the LEDs are dimmer than the slider, except while it is dragged.
    value: brightnessSlider.dragging || !tab.widget.service || tab.widget.service.ambientDim === ""
      ? tab.strings.t("popup.percent").arg(Commons.I18n.formatNumber(Math.round(brightnessSlider.liveValue)))
      : tab.strings.t("popup.ambient." + tab.widget.service.ambientDim)
  }

  Row {
    width: parent.width
    spacing: Style.space(8)
    PanelSlider {
      id: brightnessSlider
      anchors.verticalCenter: parent.verticalCenter
      width: parent.width - lightsBtn.width - parent.spacing
      height: Style.space(24)
      bar: tab.widget.bar
      trackColor: tab.widget.sliderTrackColor
      fillColor: tab.widget.popupText
      knobColor: tab.widget.popupText
      minimum: 0
      maximum: 100
      step: 5
      integer: true
      value: tab.widget.service ? tab.widget.service.brightness : 100
      onReleased: function(v) { tab.widget.saveSettings({ brightness: Math.round(v) }) }
    }
    Button {
      id: lightsBtn
      anchors.verticalCenter: parent.verticalCenter
      text: tab.widget.service && tab.widget.service.lightsOff ? tab.strings.t("popup.lights_on") : tab.strings.t("popup.lights_off")
      iconText: tab.widget.service && tab.widget.service.lightsOff ? "󰛨" : "󰌶"
      bordered: true
      foreground: tab.widget.popupText
      onClicked: tab.widget.saveSettings({ lightsOff: !(tab.widget.service && tab.widget.service.lightsOff) })
    }
  }

  PanelSeparator { foreground: tab.widget.popupText }

  SectionHeader {
    icon: "󰈐"
    text: tab.strings.t("section.fans")
    value: tab.widget.service && tab.widget.service.fans.length > 2 && tab.widget.service.fans[2].duty !== null
      ? tab.strings.t("popup.intake").arg(Commons.I18n.formatNumber(tab.widget.service.fans[2].duty)) : ""
  }

  // Fans with horizontal duty bars
  Column {
    width: parent.width
    spacing: Style.space(3)
    Repeater {
      model: tab.fanLabels
      Item {
        id: fanRow
        required property string modelData
        readonly property var fan: tab.widget.fanByLabel(modelData) || ({ label: modelData, rpm: null, duty: null })
        width: parent.width
        height: fanText.implicitHeight + Style.space(4)
        Rectangle {
          anchors.fill: parent
          radius: 2
          color: Qt.rgba(tab.widget.popupText.r, tab.widget.popupText.g, tab.widget.popupText.b, 0.05)
        }
        Rectangle {
          anchors.left: parent.left
          anchors.top: parent.top
          anchors.bottom: parent.bottom
          radius: 2
          width: parent.width * Math.max(0, Math.min(1, (fanRow.fan.duty === null ? 0 : fanRow.fan.duty) / 100))
            * (tab.widget.opened ? 1 : 0)
          color: tab.widget.subtleFill
          Behavior on width { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }
        }
        PlainText {
          id: fanText
          anchors.left: parent.left
          anchors.leftMargin: Style.space(4)
          anchors.verticalCenter: parent.verticalCenter
          color: fanRow.fan.stalled ? tab.widget.alertColor : tab.widget.popupText
          font.pixelSize: Style.font.bodySmall
          text: tab.strings.t("popup.fan")
            .arg(fanRow.fan.label)
            .arg(Commons.I18n.formatNumber(fanRow.fan.rpm === null ? 0 : fanRow.fan.rpm))
            .arg(Commons.I18n.formatNumber(fanRow.fan.duty === null ? 0 : fanRow.fan.duty))
        }
        Rectangle {          // badged in its row, as storage-drives badges a drive
          visible: fanRow.fan.stalled === true
          anchors.right: parent.right
          anchors.rightMargin: Style.space(4)
          anchors.verticalCenter: parent.verticalCenter
          width: stallLabel.implicitWidth + Style.space(8)
          height: stallLabel.implicitHeight + Style.space(2)
          radius: Style.cornerRadius
          color: "transparent"
          border.width: 1
          border.color: tab.widget.alertColor
          PlainText {
            id: stallLabel
            anchors.centerIn: parent
            color: tab.widget.alertColor
            font.bold: true
            text: tab.strings.t("popup.fan.stalled")
          }
        }
      }
    }
  }

  // Health warnings
  Column {
    visible: tab.widget.problems.length > 0
    width: parent.width
    spacing: Style.space(2)
    Repeater {
      model: tab.widget.problems
      PlainText {
        required property var modelData
        width: parent.width
        wrapMode: Text.WordWrap
        color: tab.widget.alertColor
        font.pixelSize: Style.font.bodySmall
        text: modelData
      }
    }
  }

  PanelSeparator { foreground: tab.widget.popupText }

  Row {
    spacing: Style.space(8)
    Button {
      text: tab.strings.t("popup.curves")
      iconText: "󰏌"
      foreground: tab.widget.popupText
      onClicked: tab.widget.bar.run("xdg-open http://127.0.0.1:11987")
    }
    Button {
      text: tab.strings.t("popup.reset")
      iconText: "󰑐"
      foreground: tab.widget.popupText
      enabled: tab.widget.service && tab.widget.service.engineRunning
      onClicked: if (tab.widget.service) tab.widget.service.resetLeds()
    }
  }
}
