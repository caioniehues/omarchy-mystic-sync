pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The wide fan view: what editing needs or what went wrong, and a card per fan.
Column {
  id: view
  // The bar widget that owns this (Panel.qml): its state, settings, strings and actions.
  required property var widget
  readonly property var strings: widget.tr
  spacing: Style.space(8)

  Column {                 // the wide view's line about CoolerControl: what editing needs, what went wrong
    visible: view.widget.expanded && (view.widget.cc.auth !== "ok" || view.widget.cc.error !== "" || view.widget.planError !== "" || view.widget.cc.snapshot)
    width: parent.width
    spacing: Style.space(6)
    PlainText {
      visible: view.widget.cc.auth !== "ok"
      width: parent.width
      wrapMode: Text.WordWrap
      color: view.widget.cc.auth === "invalid" || view.widget.cc.auth === "read-only" ? view.widget.alertColor : Qt.darker(view.widget.popupText, 1.4)
      text: view.strings.t("cc.hint." + view.widget.cc.auth)
    }
    PlainText {
      visible: text !== ""
      width: parent.width
      wrapMode: Text.WordWrap
      color: view.widget.alertColor
      text: view.widget.cc.error !== "" ? view.widget.cc.error : view.widget.planError
    }
    Item {
      visible: view.widget.cc.snapshot
      width: parent.width
      height: restoreWide.implicitHeight
      PlainText {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        text: view.strings.t("cc.changed")
      }
      Button {
        id: restoreWide
        anchors.right: parent.right
        text: view.strings.t("cc.restore")
        iconText: "󰑐"
        bordered: true
        foreground: view.widget.popupText
        enabled: view.widget.canEdit
        onClicked: view.widget.askRestore()
      }
    }
  }

  Flow {                 // the wide view
    visible: view.widget.expanded
    width: parent.width
    spacing: view.widget.cardGap
    Repeater {
      model: view.widget.cardKeys
      FanCard { widget: view.widget }
    }
  }
}
