pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Setup: the lighting. What each LED follows, the GPU palette, the case effect and the resting looks; fan control is
// in the fan view (FansView.qml).
Column {
  id: tab
  // The bar widget that owns this (Panel.qml): its state, settings, strings and actions.
  required property var widget
  readonly property var strings: widget.tr
  spacing: Style.space(8)

  SectionHeader {
    icon: "󰈐"
    text: tab.strings.t("setup.case_source")
  }
  ChoiceGrid {
    strings: tab.strings
    columns: 3
    values: tab.widget.sourceList
    labelPrefix: "source."
    current: tab.widget.service ? tab.widget.service.caseSource : ""
    onPicked: function(v) { tab.widget.saveSettings({ caseSource: v }) }
  }

  PanelSeparator { foreground: tab.widget.popupText }

  SectionHeader {
    icon: "󰌨"
    text: tab.strings.t("setup.gpu_source")
  }
  ChoiceGrid {
    strings: tab.strings
    columns: 3
    values: tab.widget.sourceList
    labelPrefix: "source."
    current: tab.widget.service ? tab.widget.service.gpuSource : ""
    onPicked: function(v) { tab.widget.saveSettings({ gpuSource: v }) }
  }

  PanelSeparator { foreground: tab.widget.popupText }

  SectionHeader {
    icon: "󰏘"
    text: tab.strings.t("setup.gpu_palette")
  }
  Flow {
    width: parent.width
    spacing: Style.space(4)
    Button {
      text: tab.strings.t("setup.same_as_case")
      bordered: true
      foreground: tab.widget.popupText
      selected: !tab.widget.service || tab.widget.service.gpuPalette === ""
      onClicked: tab.widget.saveSettings({ gpuPalette: "" })
    }
    Repeater {
      model: tab.widget.paletteNames
      Button {
        required property string modelData
        text: modelData
        bordered: true
        foreground: tab.widget.popupText
        selected: tab.widget.service && tab.widget.service.gpuPalette === modelData
        onClicked: tab.widget.saveSettings({ gpuPalette: modelData })
      }
    }
  }

  PanelSeparator { foreground: tab.widget.popupText }

  SectionHeader {
    icon: "󰥛"
    text: tab.strings.t("setup.effect")
  }
  ChoiceGrid {
    strings: tab.strings
    columns: 2
    values: tab.widget.effectList
    labelPrefix: "setup.effect."
    current: tab.widget.service ? tab.widget.service.effect : "solid"
    onPicked: function(v) { tab.widget.saveSettings({ effect: v }) }
  }
  PlainText {
    width: parent.width
    wrapMode: Text.WordWrap
    color: Qt.rgba(tab.widget.popupText.r, tab.widget.popupText.g, tab.widget.popupText.b, 0.7)
    text: tab.strings.t("setup.effect_note." + (tab.widget.service ? tab.widget.service.effect : "solid"))
  }

  PanelSeparator { foreground: tab.widget.popupText }

  SectionHeader {
    icon: "󰏤"
    text: tab.strings.t("setup.rest_board")
  }
  ChoiceGrid {
    strings: tab.strings
    columns: 2
    values: tab.widget.boardRests
    labelPrefix: "setup.rest.board."
    current: tab.widget.service ? tab.widget.service.restBoard : ""
    onPicked: function(v) { tab.widget.saveSettings({ restBoard: v }) }
  }
  SectionHeader {
    icon: "󰏤"
    text: tab.strings.t("setup.rest_gpu")
  }
  ChoiceGrid {
    strings: tab.strings
    columns: 2
    values: tab.widget.gpuRests
    labelPrefix: "setup.rest.gpu."
    current: tab.widget.service ? tab.widget.service.restGpu : ""
    onPicked: function(v) { tab.widget.saveSettings({ restGpu: v }) }
  }
  PlainText {
    width: parent.width
    wrapMode: Text.WordWrap
    color: Qt.rgba(tab.widget.popupText.r, tab.widget.popupText.g, tab.widget.popupText.b, 0.7)
    text: tab.strings.t("setup.rest_note")
  }

  PlainText {
    visible: tab.widget.service !== null && tab.widget.service.boardInfo !== ""
    width: parent.width
    horizontalAlignment: Text.AlignHCenter
    color: Qt.rgba(tab.widget.popupText.r, tab.widget.popupText.g, tab.widget.popupText.b, 0.55)
    text: tab.widget.service ? tab.widget.service.boardInfo : ""
  }
}
