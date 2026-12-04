pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Setup: what each LED follows, the GPU palette, the resting looks, and fan control through CoolerControl.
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

  PanelSeparator { foreground: tab.widget.popupText; visible: tab.widget.cc.auth === "ok" }

  Column {                   // FANS: CoolerControl's presets, then one role's tuning
    visible: tab.widget.cc.auth === "ok"
    width: parent.width
    spacing: Style.space(8)

    SectionHeader {
      icon: "󰈐"
      text: tab.strings.t("fans.presets")
      value: tab.widget.modeName === "" ? tab.strings.t("fans.no_mode") : tab.widget.modeName.replace("Thermal RGB · ", "")
    }
    PlainText {
      color: Qt.darker(tab.widget.popupText, 1.4)
      text: tab.strings.t("role.cpu")
    }
    ChoiceGrid {
      strings: tab.strings
      columns: 3
      values: tab.widget.presetNames
      labelPrefix: "preset."
      current: tab.widget.activePresets.cpu
      onPicked: function(v) { if (tab.widget.canEdit) tab.widget.askPreset(v, tab.widget.activePresets.case || v) }
    }
    PlainText {
      color: Qt.darker(tab.widget.popupText, 1.4)
      text: tab.strings.t("fans.case")
    }
    ChoiceGrid {
      strings: tab.strings
      columns: 3
      values: tab.widget.presetNames
      labelPrefix: "preset."
      current: tab.widget.activePresets.case
      onPicked: function(v) { if (tab.widget.canEdit) tab.widget.askPreset(tab.widget.activePresets.cpu || v, v) }
    }
    ToggleRow {
      label: tab.strings.t("fans.palette_per_preset")
      checked: Boolean(tab.widget.settings.presetPalette)
      onFlipped: function(to) { tab.widget.saveSettings({ presetPalette: to }) }
    }

    PanelSeparator { foreground: tab.widget.popupText }

    SectionHeader {
      icon: "󰒓"
      text: tab.strings.t("fans.tuning")
      value: tab.widget.roleNow ? tab.widget.roleNow.profile : ""
    }
    ChoiceGrid {
      strings: tab.strings
      columns: 3
      values: tab.widget.roleNames
      labelPrefix: "role."
      current: tab.widget.tuneRole
      onPicked: function(v) { tab.widget.tuneRole = v }
    }
    StepRow {
      label: tab.strings.t("tune.response_delay")
      value: tab.widget.tuneLabel("response_delay", tab.widget.tuneValue("response_delay"))
      active: tab.widget.canEdit
      onStepped: function(dir, big) { tab.widget.stepTune("response_delay", dir, big, 1, 0, 60) }
    }
    StepRow {
      label: tab.strings.t("tune.deviance")
      value: tab.widget.tuneLabel("deviance", tab.widget.tuneValue("deviance"))
      active: tab.widget.canEdit
      onStepped: function(dir, big) { tab.widget.stepTune("deviance", dir, big, 0.5, 0, 10) }
    }
    ToggleRow {
      label: tab.strings.t("tune.only_downward")
      checked: tab.widget.tuneValue("only_downward") === true
      active: tab.widget.canEdit
      onFlipped: function(to) { tab.widget.setTune("only_downward", to) }
    }
    StepRow {
      label: tab.strings.t("tune.duty_maximum")
      value: tab.widget.tuneLabel("duty_maximum", tab.widget.tuneValue("duty_maximum"))
      active: tab.widget.canEdit
      onStepped: function(dir, big) { tab.widget.stepTune("duty_maximum", dir, big, 5, 5, 100) }
    }
    StepRow {
      label: tab.strings.t("tune.step_size_max_decreasing")
      value: tab.widget.tuneLabel("step_size_max_decreasing", tab.widget.tuneValue("step_size_max_decreasing"))
      active: tab.widget.canEdit
      onStepped: function(dir, big) { tab.widget.stepDown(dir, big) }
    }
    ToggleRow {
      label: tab.strings.t("tune.bypass_min_at_extremes")
      checked: tab.widget.tuneValue("bypass_min_at_extremes") === true
      active: tab.widget.canEdit
      onFlipped: function(to) { tab.widget.setTune("bypass_min_at_extremes", to) }
    }
    StepRow {
      label: tab.strings.t("tune.smoothing")
      value: tab.widget.smoothingLabel(tab.widget.smoothingNow)
      active: tab.widget.canEdit
      onStepped: function(dir, big) { tab.widget.stepSmoothing(dir) }
    }
    StepRow {
      visible: tab.widget.tuneRole === "exhaust"
      label: tab.strings.t("tune.pressure")
      value: tab.widget.pressureLabel(tab.widget.pressureNow)
      active: tab.widget.canEdit
      onStepped: function(dir, big) { tab.widget.stepPressure(dir, big) }
    }
    PlainText {
      width: parent.width
      wrapMode: Text.WordWrap
      color: Qt.darker(tab.widget.popupText, 1.4)
      text: tab.strings.t("fans.tuning_note." + tab.widget.tuneRole)
    }
    Row {
      visible: tab.widget.tuneEdited
      spacing: Style.space(6)
      Button {
        text: tab.strings.t("cards.apply")
        iconText: "󰄬"
        bordered: true
        foreground: tab.widget.popupText
        enabled: tab.widget.canEdit
        onClicked: tab.widget.askTune()
      }
      Button {
        text: tab.strings.t("cards.discard")
        iconText: "󰑐"
        foreground: tab.widget.popupText
        onClicked: tab.widget.tuneDraft = ({ fields: {}, smoothing: undefined, pressure: undefined })
      }
    }

    PanelSeparator { foreground: tab.widget.popupText }

    SectionHeader {
      icon: "󰏤"
      text: tab.strings.t("fans.hold")
      value: tab.widget.cc.hold && tab.widget.cc.hold[tab.widget.tuneRole] !== undefined
        ? tab.strings.t("fans.held_at").arg(Commons.I18n.formatNumber(tab.widget.cc.hold[tab.widget.tuneRole])) : ""
    }
    StepRow {
      label: tab.strings.t("fans.hold_at").arg(tab.strings.t("role." + tab.widget.tuneRole))
      value: tab.strings.t("popup.percent").arg(Commons.I18n.formatNumber(tab.widget.holdDuty))
      onStepped: function(dir, big) { tab.widget.holdDuty = Math.max(20, Math.min(100, tab.widget.holdDuty + dir * (big ? 20 : 5))) }
    }
    Row {
      spacing: Style.space(6)
      Button {
        text: tab.strings.t("fans.hold_button")
        iconText: "󰏤"
        bordered: true
        foreground: tab.widget.popupText
        enabled: tab.widget.canEdit
        onClicked: tab.widget.askHold()
      }
      Button {
        visible: tab.widget.cc.hold && tab.widget.cc.hold[tab.widget.tuneRole] !== undefined
        text: tab.strings.t("fans.release")
        iconText: "󰐊"
        foreground: tab.widget.popupText
        enabled: !tab.widget.cc.busy
        onClicked: tab.widget.service.ccSend({ cmd: "cc_release", role: tab.widget.tuneRole })
      }
    }
  }

  PanelSeparator { foreground: tab.widget.popupText }

  SectionHeader {
    icon: "󰌆"
    text: tab.strings.t("setup.coolercontrol")
    value: tab.strings.t("cc.auth." + tab.widget.cc.auth)
  }
  PlainText {
    width: parent.width
    wrapMode: Text.WordWrap
    color: Qt.rgba(tab.widget.popupText.r, tab.widget.popupText.g, tab.widget.popupText.b, 0.7)
    text: tab.strings.t("cc.hint." + tab.widget.cc.auth)
  }
  Row {
    width: parent.width
    spacing: Style.space(8)
    TextField {
      id: tokenField
      width: parent.width - connectButton.width - parent.spacing
      password: true
      placeholderText: tab.strings.t("cc.token_placeholder")
      foreground: tab.widget.popupText
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
      onAccepted: connectButton.clicked()
    }
    Button {
      id: connectButton
      anchors.verticalCenter: parent.verticalCenter
      text: tab.strings.t("cc.connect")
      iconText: "󰌷"
      bordered: true
      foreground: tab.widget.popupText
      enabled: tokenField.text.trim() !== "" && !tab.widget.cc.busy
      onClicked: {
        tab.widget.service.ccSend({ cmd: "cc_token", token: tokenField.text.trim() })
        tokenField.text = ""
        tab.widget.refocus()
      }
    }
  }
  PlainText {
    visible: tab.widget.cc.error !== ""
    width: parent.width
    wrapMode: Text.WordWrap
    color: tab.widget.alertColor
    text: tab.widget.cc.error
  }
  Button {
    visible: tab.widget.cc.snapshot
    text: tab.strings.t("cc.restore")
    iconText: "󰑐"
    bordered: true
    foreground: tab.widget.popupText
    enabled: tab.widget.canEdit
    onClicked: tab.widget.askRestore()
  }

  PlainText {
    visible: tab.widget.service !== null && tab.widget.service.boardInfo !== ""
    width: parent.width
    horizontalAlignment: Text.AlignHCenter
    color: Qt.rgba(tab.widget.popupText.r, tab.widget.popupText.g, tab.widget.popupText.b, 0.55)
    text: tab.widget.service ? tab.widget.service.boardInfo : ""
  }
}
