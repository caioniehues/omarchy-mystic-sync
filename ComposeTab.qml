pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Colour.js" as Colour

// Compose: a palette's name, blend space and stops, the range its source maps over, and a sweep test on the LEDs.
Column {
  id: composer
  // The bar widget that owns this (Panel.qml): its state, settings, strings and actions.
  required property var widget
  readonly property var strings: widget.tr
  property alias nameInput: nameField   // Panel.qml sets these when a palette loads or a stop is picked
  property alias hexInput: hexField
  spacing: Style.space(8)

  SectionHeader {
    icon: "󰏫"
    text: composer.strings.t("section.name")
  }
  TextField {
    id: nameField
    width: parent.width
    text: composer.widget.cName
    placeholderText: composer.strings.t("composer.name")
    foreground: composer.widget.popupText
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    onTextEdited: composer.widget.cName = text
  }

  PanelSeparator { foreground: composer.widget.popupText }

  SectionHeader {
    icon: "󰚠"
    text: composer.strings.t("section.blend")
  }
  ButtonGroup {
    width: parent.width
    options: [
      { value: "oklch", label: "OKLCH" },
      { value: "hsv", label: "HSV" },
      { value: "rgb", label: "RGB" }
    ]
    value: composer.widget.cSpace
    foreground: composer.widget.popupText
    fontFamily: Style.font.family
    onChanged: function(v) { composer.widget.cSpace = v }
  }

  PanelSeparator { foreground: composer.widget.popupText }

  SectionHeader {
    icon: "󰢵"
    text: composer.strings.t("section.stops")
    value: composer.strings.t("composer.stops_count").arg(Commons.I18n.formatNumber(composer.widget.cStops.length))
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
          color: Colour.sample({ space: composer.widget.cSpace, stops: composer.widget.cStops }, index / 63)
        }
      }
    }
    MouseArea {
      anchors.fill: parent
      cursorShape: composer.widget.cStops.length < 8 ? Qt.CrossCursor : Qt.ArrowCursor
      onClicked: function(mouse) {
        var frac = mouse.x / Math.max(1, gradBar.width)
        if (LayoutMirroring.enabled) frac = 1 - frac
        composer.widget.addStopAt(frac)
      }
    }
  }

  // Draggable stops track: click to select, drag middle stops, right-click to delete
  Item {
    id: stopsTrack
    width: parent.width
    height: Style.space(22)
    Repeater {
      model: composer.widget.cStops
      Rectangle {
        id: stopHandle
        required property var modelData
        required property int index
        readonly property bool isMiddle: index > 0 && index < composer.widget.cStops.length - 1
        x: (LayoutMirroring.enabled ? 1 - modelData[0] : modelData[0]) * (stopsTrack.width - width)
        width: Style.space(18)
        height: Style.space(18)
        radius: Style.space(3)
        color: modelData[1]
        border.width: index === composer.widget.cSel ? 3 : 1
        border.color: index === composer.widget.cSel ? composer.widget.popupText : Qt.darker(composer.widget.popupText, 2)

        MouseArea {
          anchors.fill: parent
          acceptedButtons: Qt.LeftButton | Qt.RightButton
          cursorShape: stopHandle.isMiddle ? Qt.SizeHorCursor : Qt.PointingHandCursor
          property bool dragged: false
          onPressed: function(mouse) {
            dragged = false
            if (mouse.button === Qt.RightButton) {
              if (stopHandle.isMiddle) composer.widget.removeStopAt(stopHandle.index)
            } else {
              composer.widget.select(stopHandle.index)
            }
          }
          onPositionChanged: function(mouse) {
            if (!(mouse.buttons & Qt.LeftButton) || !stopHandle.isMiddle) return
            dragged = true
            var pt = mapToItem(stopsTrack, mouse.x, 0)
            var usable = Math.max(1, stopsTrack.width - stopHandle.width)
            var frac = Math.max(0, Math.min(1, (pt.x - stopHandle.width / 2) / usable))
            if (LayoutMirroring.enabled) frac = 1 - frac
            var lo = composer.widget.cStops[stopHandle.index - 1][0] + 0.01
            var hi = composer.widget.cStops[stopHandle.index + 1][0] - 0.01
            if (lo <= hi) {
              const clamped = Math.round(Math.max(lo, Math.min(hi, frac)) * 100) / 100
              if (clamped !== composer.widget.cStops[stopHandle.index][0])
                composer.widget.editStop(stopHandle.index, clamped, composer.widget.cStops[stopHandle.index][1])
            }
          }
        }
      }
    }
  }

  Item {                     // the range ends, in the previewed LED's units
    width: parent.width
    height: lowEnd.implicitHeight
    PlainText {
      id: lowEnd
      anchors.left: parent.left
      color: Qt.rgba(composer.widget.popupText.r, composer.widget.popupText.g, composer.widget.popupText.b, 0.7)
      text: composer.widget.posLabel(0)
    }
    PlainText {
      anchors.right: parent.right
      color: Qt.rgba(composer.widget.popupText.r, composer.widget.popupText.g, composer.widget.popupText.b, 0.7)
      text: composer.widget.posLabel(1)
    }
  }

  PlainText {
    width: parent.width
    color: Qt.rgba(composer.widget.popupText.r, composer.widget.popupText.g, composer.widget.popupText.b, 0.7)
    text: composer.strings.t("composer.hint")
  }

  // Selected stop HSV editor + hex + fan-matched swatches
  Column {
    id: stopEditor
    visible: composer.widget.cSel >= 0 && composer.widget.cSel < composer.widget.cStops.length
    width: parent.width
    spacing: Style.space(6)
    readonly property var stop: visible ? composer.widget.cStops[composer.widget.cSel] : [0, "#000000"]

    Row {
      width: parent.width
      spacing: Style.space(8)
      PlainText {
        anchors.verticalCenter: parent.verticalCenter
        font.pixelSize: Style.font.bodySmall
        text: composer.strings.t("composer.stop")
          .arg(Commons.I18n.formatNumber(composer.widget.cSel + 1))
          .arg(composer.widget.posLabel(stopEditor.stop[0]))
      }
      ButtonGroup {
        options: [
          { value: "case", label: composer.strings.t("popup.case") },
          { value: "gpu", label: composer.strings.t("popup.gpu_led") },
          { value: "both", label: composer.strings.t("popup.both") }
        ]
        value: composer.widget.cLed
        foreground: composer.widget.popupText
        fontFamily: Style.font.family
        onChanged: function(v) { if (composer.widget.service) composer.widget.service.preview(composer.widget.cLed, ""); composer.widget.cLed = v; composer.widget.pushPreview() }
      }
    }

    // H / S / V sliders
    HsvSlider {
      width: composer.width
      label: composer.strings.t("composer.hue")
      range: 360
      value: composer.widget.cHsv[0]
      onMoved: function(v) { composer.widget.setHsv(v, composer.widget.cHsv[1], composer.widget.cHsv[2]) }
    }
    HsvSlider {
      width: composer.width
      label: composer.strings.t("composer.sat")
      value: composer.widget.cHsv[1]
      onMoved: function(v) { composer.widget.setHsv(composer.widget.cHsv[0], v, composer.widget.cHsv[2]) }
    }
    HsvSlider {
      width: composer.width
      label: composer.strings.t("composer.val")
      value: composer.widget.cHsv[2]
      onMoved: function(v) { composer.widget.setHsv(composer.widget.cHsv[0], composer.widget.cHsv[1], v) }
    }

    Row {
      spacing: Style.space(6)
      TextField {
        id: hexField
        width: Style.space(96)
        text: stopEditor.stop[1]
        foreground: composer.widget.popupText
        font.family: Style.font.family
        font.pixelSize: Style.font.body
        onTextEdited: {
          if (/^#[0-9a-fA-F]{6}$/.test(text)) {
            composer.widget.cError = ""
            composer.widget.editStop(composer.widget.cSel, composer.widget.cStops[composer.widget.cSel][0], text.toLowerCase(), "hex")
          }
        }
        onEditingFinished: {
          if (!/^#[0-9a-fA-F]{6}$/.test(text)) {
            composer.widget.cError = composer.strings.t("composer.bad_hex")
            composer.widget.syncHexField()
          }
        }
      }
      Repeater {           // known to match on both fan models
        model: composer.widget.matchedColors
        Rectangle {
          id: swatch
          required property string modelData
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(20)
          height: Style.space(20)
          radius: Style.space(2)
          color: modelData
          border.width: 1
          border.color: Qt.darker(composer.widget.popupText, 2)
          MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: composer.widget.editStop(composer.widget.cSel, composer.widget.cStops[composer.widget.cSel][0], swatch.modelData)
          }
        }
      }
    }
  }

  PanelSeparator { foreground: composer.widget.popupText }

  SectionHeader {
    icon: "󰡎"
    text: composer.strings.t("section.range")
    value: composer.widget.cSource !== "" ? composer.strings.t("source." + composer.widget.cSource) : ""
  }

  Flow {                     // the previewed LED's source range, shared by both LEDs on that source
    visible: composer.widget.cRange !== null
    width: parent.width
    spacing: Style.space(12)
    NumberField {
      label: composer.strings.t("composer.low")
      from: 0
      to: composer.widget.cRange ? Math.round(composer.widget.cRange[1]) - 1 : 100
      value: composer.widget.cRange ? Math.round(composer.widget.cRange[0]) : 0
      foreground: composer.widget.popupText
      onModified: function(v) { composer.widget.saveRange(v, composer.widget.cRange[1]) }
    }
    NumberField {
      label: composer.strings.t("composer.high")
      from: composer.widget.cRange ? Math.round(composer.widget.cRange[0]) + 1 : 1
      to: composer.widget.cUnit === "temp" ? 125 : 100
      value: composer.widget.cRange ? Math.round(composer.widget.cRange[1]) : 100
      foreground: composer.widget.popupText
      onModified: function(v) { composer.widget.saveRange(composer.widget.cRange[0], v) }
    }
  }
  Row {
    visible: composer.widget.cSeen !== null
    spacing: Style.space(8)
    PlainText {
      anchors.verticalCenter: parent.verticalCenter
      color: Qt.rgba(composer.widget.popupText.r, composer.widget.popupText.g, composer.widget.popupText.b, 0.7)
      text: composer.widget.cSeen ? composer.strings.t("composer.seen").arg(composer.widget.valueLabel(composer.widget.cSeen[0])).arg(composer.widget.valueLabel(composer.widget.cSeen[1])) : ""
    }
    Button {
      anchors.verticalCenter: parent.verticalCenter
      text: composer.strings.t("composer.use_seen")
      iconText: "󰄬"
      bordered: true
      foreground: composer.widget.popupText
      onClicked: {
        const lo = Math.floor(composer.widget.cSeen[0])
        composer.widget.saveRange(lo, Math.max(lo + 1, Math.ceil(composer.widget.cSeen[1])))
      }
    }
  }
  PlainText {
    visible: composer.widget.cRange === null
    width: parent.width
    wrapMode: Text.WordWrap
    color: Qt.rgba(composer.widget.popupText.r, composer.widget.popupText.g, composer.widget.popupText.b, 0.7)
    text: composer.widget.cUnit === "duty"
      ? composer.strings.t("composer.note.duty").arg(Commons.I18n.formatNumber(Math.round(composer.widget.cSpan[0])))
          .arg(Commons.I18n.formatNumber(Math.round(composer.widget.cSpan[1])))
      : composer.strings.t("composer.note.range")
  }

  PanelSeparator { foreground: composer.widget.popupText }

  Flow {
    width: parent.width
    spacing: Style.space(6)
    Button {
      text: composer.strings.t("composer.sweep")
      iconText: "󰐊"
      enabled: composer.widget.service && composer.widget.service.engineRunning && composer.widget.cStops.length >= 2
      bordered: true
      foreground: composer.widget.popupText
      onClicked: if (composer.widget.service) composer.widget.service.sweep(composer.widget.cLed, composer.widget.cStops, composer.widget.cSpace)
    }
    Button {
      text: composer.strings.t("composer.duplicate")
      iconText: "󰆏"
      bordered: true
      foreground: composer.widget.popupText
      onClicked: if (composer.widget.service) composer.widget.loadPalette(composer.widget.service.casePalette, true)
    }
    Button {
      text: composer.strings.t("composer.save")
      iconText: "󰆓"
      bordered: true
      foreground: composer.widget.popupText
      onClicked: composer.widget.savePalette()
    }
    Button {
      text: composer.strings.t("composer.delete")
      iconText: "󰆴"
      visible: composer.widget.settings.palettes !== undefined && composer.widget.settings.palettes !== null
        && composer.widget.settings.palettes[composer.widget.cName] !== undefined
      bordered: true
      foreground: composer.widget.popupText
      onClicked: composer.widget.deletePalette()
    }
  }
  PlainText {
    visible: composer.widget.cError !== ""
    width: parent.width
    wrapMode: Text.WordWrap
    color: composer.widget.alertColor
    font.pixelSize: Style.font.bodySmall
    text: composer.widget.cError
  }

  // One of the composer's hue, saturation and value rows: its label, then a slider over 0..range for a 0..1 value.
  component HsvSlider: Row {
    id: hsvRow
    property string label
    property int range: 100
    property real value
    signal moved(real v)
    spacing: Style.space(8)
    PlainText {
      width: Style.space(22)
      anchors.verticalCenter: parent.verticalCenter
      font.pixelSize: Style.font.bodySmall
      text: hsvRow.label
    }
    PanelSlider {
      width: hsvRow.width - Style.space(30)
      height: Style.space(24)
      bar: composer.widget.bar
      trackColor: composer.widget.sliderTrackColor
      fillColor: composer.widget.popupText
      knobColor: composer.widget.popupText
      minimum: 0
      maximum: hsvRow.range
      step: 1
      integer: true
      value: Math.round(hsvRow.value * hsvRow.range)
      onMoved: function(v) { hsvRow.moved(v / hsvRow.range) }
    }
  }
}
