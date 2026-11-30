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
    return out
  }

  // The same hue curve the engine draws: blue at 0, red at 1, smoothstepped.
  function paletteAt(x) {
    var s = x * x * (3 - 2 * x)
    return Qt.hsva((1 - s) * 2 / 3, 1, 1)
  }

  property bool popupOpen: false
  function close() { popupOpen = false }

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

      Column {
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
        spacing: Style.space(8)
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
