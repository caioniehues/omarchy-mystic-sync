pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// One fan in the wide view, after the fork's FanCard: duty, rpm and what CoolerControl drives it by, its rpm over the
// last minute, and its curves, editable with a token; an edit stays a draft here until Apply.
Rectangle {
  id: card
  // The bar widget that owns this (Panel.qml): its state, settings, strings and actions.
  required property var widget
  readonly property var strings: widget.tr
  required property string modelData
  readonly property var fan: card.widget.fanByLabel(modelData) || ({ label: modelData, rpm: null, duty: null })
  readonly property bool firmware: fan.graphs === undefined   // the GPU fan follows the card's own curve
  readonly property bool isEdited: !firmware && card.widget.edited(fan)
  readonly property bool hasCursor: !firmware && card.widget.cursor !== null && card.widget.cursor.channel === fan.channel
  readonly property var draft: firmware ? null : card.widget.draftOf(fan)
  readonly property var history: card.widget.service && card.widget.service.rpmHistory[modelData] ? card.widget.service.rpmHistory[modelData] : []
  readonly property color dim: Qt.darker(card.widget.popupText, 1.4)
  // Fills from 0 each time the panel opens, as battle-station's rings do.
  property real grow: card.widget.opened ? 1 : 0
  Behavior on grow { NumberAnimation { duration: Style.duration(400); easing.type: Easing.OutCubic } }
  onHistoryChanged: rpmLine.requestPaint()
  onHasCursorChanged: if (hasCursor) card.widget.reveal(card)
  width: card.widget.cardWidth
  height: cardBody.implicitHeight + Style.space(20)
  radius: Style.cornerRadius
  color: Qt.rgba(card.widget.popupText.r, card.widget.popupText.g, card.widget.popupText.b, 0.04)
  border.width: hasCursor || isEdited ? 2 : 1
  border.color: fan.stalled ? card.widget.alertColor : fan.lagging || fan.held !== undefined ? Commons.Color.warning
    : hasCursor || isEdited ? Commons.Color.accent : Qt.rgba(card.widget.popupText.r, card.widget.popupText.g, card.widget.popupText.b, 0.15)

  Column {
    id: cardBody
    x: Style.space(10)
    y: Style.space(10)
    width: parent.width - Style.space(20)
    spacing: Style.space(6)

    Item {
      width: parent.width
      height: Math.max(nameText.implicitHeight, dutyText.implicitHeight)
      PlainText {
        id: nameText
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        width: parent.width - dutyText.implicitWidth - Style.space(6)
        elide: Text.ElideRight
        font.pixelSize: Style.font.bodySmall
        font.bold: true
        text: card.fan.label
      }
      PlainText {
        id: dutyText
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        font.pixelSize: Style.font.subtitle
        font.bold: true
        text: card.fan.duty === null ? "--"
          : card.strings.t("popup.percent").arg(Commons.I18n.formatNumber(Math.round(card.fan.duty * card.grow)))
      }
    }

    Rectangle {
      width: parent.width
      height: Style.space(3)
      radius: height / 2
      color: card.widget.subtleFill
      Rectangle {
        height: parent.height
        radius: parent.radius
        width: parent.width * Math.max(0, Math.min(1, (card.fan.duty === null ? 0 : card.fan.duty) / 100)) * card.grow
        color: card.fan.stalled ? card.widget.alertColor : card.widget.popupText
      }
    }

    PlainText {
      width: parent.width
      elide: Text.ElideRight
      color: card.dim
      readonly property string rpm: Commons.I18n.formatNumber(card.fan.rpm === null ? 0 : card.fan.rpm)
      text: card.fan.target === undefined || card.fan.target === null ? card.strings.t("cards.rpm").arg(rpm)
        : card.strings.t("cards.rpm_target").arg(rpm).arg(Commons.I18n.formatNumber(card.fan.target))
    }

    PlainText {
      width: parent.width
      wrapMode: Text.WordWrap
      color: card.fan.stalled ? card.widget.alertColor : card.fan.lagging || card.fan.held !== undefined ? Commons.Color.warning
        : card.isEdited || card.widget.cc.identify === card.fan.channel ? Commons.Color.accent : card.dim
      font.bold: card.fan.stalled === true || card.fan.lagging === true || card.fan.held !== undefined || card.isEdited
      text: card.fan.stalled ? card.strings.t("popup.fan.stalled")
        : card.fan.held !== undefined ? card.strings.t("cards.held").arg(Commons.I18n.formatNumber(card.fan.held))
        : card.fan.lagging ? card.strings.t("cards.lagging")
        : card.widget.cc.identify === card.fan.channel ? card.strings.t("cards.identifying")
        : card.isEdited ? card.strings.t("cards.edited")
        : card.firmware ? card.strings.t("cards.firmware") : card.fan.profile
    }

    PlainText {
      visible: !card.firmware && card.fan.shared_with.length > 0
      width: parent.width
      wrapMode: Text.WordWrap
      color: card.dim
      text: visible ? card.strings.t("cards.shared").arg(card.fan.shared_with.join(", ")) : ""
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
        ctx.strokeStyle = Qt.rgba(card.widget.popupText.r, card.widget.popupText.g, card.widget.popupText.b, 0.7)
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
    widget: card.widget
      visible: !card.firmware
      width: parent.width
      height: Style.space(84)
      graphs: card.firmware ? [] : card.widget.shownGraphs(card.fan)
      offset: card.draft ? card.draft.offset : null
      grow: card.grow
      editable: card.widget.canEdit && !card.firmware
      cursorGraph: card.hasCursor ? card.widget.cursor.graph : -1
      cursorPoint: card.hasCursor ? card.widget.cursor.point : -1
      onPointPicked: function(graph, point) { card.widget.cursor = { channel: card.fan.channel, graph: graph, point: point } }
      onPointMoved: function(graph, point, temp, duty) { card.widget.movePoint(card.fan.channel, graph, point, temp, duty) }
    }

    Item {                   // an overlay's fixed offset, in steps of 1 (right-click: 5)
      visible: !card.firmware && card.draft !== null && card.draft.offset !== null && card.draft.offset.length === 1
      width: parent.width
      height: offsetRow.implicitHeight
      PlainText {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        width: parent.width - offsetRow.width - Style.space(6)
        elide: Text.ElideRight
        color: card.dim
        text: card.strings.t("cards.offset_label")
      }
      Row {
        id: offsetRow
        anchors.right: parent.right
        spacing: Style.space(4)
        Button {
          text: "−"
          bordered: true
          foreground: card.widget.popupText
          enabled: card.widget.canEdit
          onClicked: card.widget.stepOffset(card.fan, -1)
          onRightClicked: card.widget.stepOffset(card.fan, -5)
        }
        PlainText {
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(44)
          horizontalAlignment: Text.AlignHCenter
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          text: card.draft && card.draft.offset && card.draft.offset.length === 1
            ? card.strings.t("popup.percent").arg(Commons.I18n.formatNumber(card.draft.offset[0][1])) : ""
        }
        Button {
          text: "+"
          bordered: true
          foreground: card.widget.popupText
          enabled: card.widget.canEdit
          onClicked: card.widget.stepOffset(card.fan, 1)
          onRightClicked: card.widget.stepOffset(card.fan, 5)
        }
      }
    }

    Flow {
      visible: !card.firmware && card.widget.cc.auth === "ok"
      width: parent.width
      spacing: Style.space(4)
      Button {
        visible: card.isEdited
        text: card.strings.t("cards.apply")
        iconText: "󰄬"
        bordered: true
        foreground: card.widget.popupText
        enabled: card.widget.canEdit
        onClicked: card.widget.askApply(card.fan)
      }
      Button {
        visible: card.isEdited
        text: card.strings.t("cards.discard")
        iconText: "󰑐"
        foreground: card.widget.popupText
        onClicked: card.widget.discard(card.fan.channel)
      }
      Button {
        text: card.strings.t("cards.identify")
        iconText: "󰈐"
        foreground: card.widget.popupText
        enabled: card.widget.canEdit && card.widget.cc.identify === ""
        onClicked: card.widget.service.ccSend({ cmd: "cc_identify", fan: card.fan.channel })
      }
    }
  }
}
