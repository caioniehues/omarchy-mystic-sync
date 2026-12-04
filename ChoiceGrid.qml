pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Equal-width choices, as omarchy.monitor's scale and refresh rate grids.
Grid {
  id: choices
  required property var strings   // the owner's, for the labels
  property var values: []
  property string labelPrefix
  property string current
  signal picked(string value)
  readonly property real cellWidth: (width - spacing * (columns - 1)) / columns
  width: parent.width
  spacing: Style.spacing.xs
  Repeater {
    model: choices.values
    Button {
      required property string modelData
      width: choices.cellWidth
      text: choices.strings.t(choices.labelPrefix + modelData)
      bordered: true
      foreground: Commons.Color.popups.text
      selected: choices.current === modelData
      onClicked: choices.picked(modelData)
    }
  }
}
