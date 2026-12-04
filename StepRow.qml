pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// A setting stepped with − and + (right-click: a bigger step), its value between them.
Item {
  id: stepRow
  property string label
  property string value
  property bool active: true
  signal stepped(int dir, bool big)
  width: parent.width
  height: Math.max(stepLabel.implicitHeight, stepButtons.implicitHeight)
  PlainText {
    id: stepLabel
    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    width: parent.width - stepButtons.width - Style.space(6)
    elide: Text.ElideRight
    font.pixelSize: Style.font.bodySmall
    text: stepRow.label
  }
  Row {
    id: stepButtons
    anchors.right: parent.right
    spacing: Style.space(4)
    Button {
      text: "−"
      bordered: true
      foreground: Commons.Color.popups.text
      enabled: stepRow.active
      onClicked: stepRow.stepped(-1, false)
      onRightClicked: stepRow.stepped(-1, true)
    }
    PlainText {
      anchors.verticalCenter: parent.verticalCenter
      width: Style.space(84)
      horizontalAlignment: Text.AlignHCenter
      elide: Text.ElideRight
      font.pixelSize: Style.font.bodySmall
      font.bold: true
      text: stepRow.value
    }
    Button {
      text: "+"
      bordered: true
      foreground: Commons.Color.popups.text
      enabled: stepRow.active
      onClicked: stepRow.stepped(1, false)
      onRightClicked: stepRow.stepped(1, true)
    }
  }
}
