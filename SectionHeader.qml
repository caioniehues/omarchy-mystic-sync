pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// A section's first row, as omarchy.monitor draws them: glyph and small-caps label left, its value right.
Item {
  id: sectionHeader
  property string icon
  property string text
  property string value
  default property alias trailing: trailingRow.data
  width: parent.width
  implicitHeight: Math.max(headerLabel.implicitHeight, trailingRow.implicitHeight)
  Row {
    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.space(6)
    PlainText {
      anchors.verticalCenter: parent.verticalCenter
      color: Qt.darker(Commons.Color.popups.text, 1.4)
      text: sectionHeader.icon
    }
    PanelSectionHeader {
      id: headerLabel
      anchors.verticalCenter: parent.verticalCenter
      text: sectionHeader.text
      foreground: Commons.Color.popups.text
      fontFamily: Style.font.family
    }
  }
  Row {
    id: trailingRow
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.space(8)
    PlainText {
      visible: sectionHeader.value !== ""
      color: Qt.darker(Commons.Color.popups.text, 1.4)
      font.bold: true
      text: sectionHeader.value
    }
  }
}
