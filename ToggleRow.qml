pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Item {
  id: toggleRow
  property string label
  property bool checked
  property bool active: true
  signal flipped(bool to)
  width: parent.width
  height: Math.max(toggleLabel.implicitHeight, toggleSwitch.implicitHeight)
  PlainText {
    id: toggleLabel
    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    width: parent.width - toggleSwitch.width - Style.space(6)
    elide: Text.ElideRight
    font.pixelSize: Style.font.bodySmall
    text: toggleRow.label
  }
  ToggleSwitch {
    id: toggleSwitch
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    enabled: toggleRow.active
    checked: toggleRow.checked
    onToggled: toggleRow.flipped(!checked)
  }
}
