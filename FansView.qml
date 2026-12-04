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

  PanelSeparator { foreground: view.widget.popupText }

  // Fan control, as two columns of the tabs' width: CoolerControl's presets and token; one role's tuning and hold.
  Row {
    width: parent.width
    spacing: view.widget.cardGap
    Column {
      width: (parent.width - parent.spacing) / 2
      spacing: Style.space(8)
      Column {                   // CoolerControl's presets
        visible: view.widget.cc.auth === "ok"
        width: parent.width
        spacing: Style.space(8)

        SectionHeader {
          icon: "󰈐"
          text: view.strings.t("fans.presets")
          value: view.widget.modeName === "" ? view.strings.t("fans.no_mode") : view.widget.modeName.replace("Thermal RGB · ", "")
        }
        PlainText {
          color: Qt.darker(view.widget.popupText, 1.4)
          text: view.strings.t("role.cpu")
        }
        ChoiceGrid {
          strings: view.strings
          columns: 3
          values: view.widget.presetNames
          labelPrefix: "preset."
          current: view.widget.activePresets.cpu
          onPicked: function(v) { if (view.widget.canEdit) view.widget.askPreset(v, view.widget.activePresets.case || v) }
        }
        PlainText {
          color: Qt.darker(view.widget.popupText, 1.4)
          text: view.strings.t("fans.case")
        }
        ChoiceGrid {
          strings: view.strings
          columns: 3
          values: view.widget.presetNames
          labelPrefix: "preset."
          current: view.widget.activePresets.case
          onPicked: function(v) { if (view.widget.canEdit) view.widget.askPreset(view.widget.activePresets.cpu || v, v) }
        }
        ToggleRow {
          label: view.strings.t("fans.palette_per_preset")
          checked: Boolean(view.widget.settings.presetPalette)
          onFlipped: function(to) { view.widget.saveSettings({ presetPalette: to }) }
        }

        PanelSeparator { foreground: view.widget.popupText }

        // The Mode for games: on while a window tagged game is open (Omarchy's games.lua), back 30 s after the last.
        SectionHeader {
          icon: "󰊗"
          text: view.strings.t("fans.game")
          value: view.widget.service && view.widget.service.gaming ? view.strings.t("fans.game_on") : ""
        }
        Flow {
          width: parent.width
          spacing: Style.space(4)
          Button {
            text: view.strings.t("fans.game_off")
            bordered: true
            foreground: view.widget.popupText
            selected: !view.widget.settings.gameMode
            onClicked: view.widget.saveSettings({ gameMode: undefined })
          }
          Repeater {
            model: view.widget.service ? view.widget.service.modes : []
            Button {
              required property var modelData
              text: modelData.name.replace("Thermal RGB · ", "")
              bordered: true
              foreground: view.widget.popupText
              selected: view.widget.settings.gameMode === modelData.uid
              onClicked: view.widget.saveSettings({ gameMode: modelData.uid })
            }
          }
        }
        PlainText {
          width: parent.width
          wrapMode: Text.WordWrap
          color: Qt.darker(view.widget.popupText, 1.4)
          text: view.strings.t("fans.game_note")
        }
      }

      PanelSeparator { foreground: view.widget.popupText; visible: view.widget.cc.auth === "ok" }

      SectionHeader {
        icon: "󰌆"
        text: view.strings.t("setup.coolercontrol")
        value: view.strings.t("cc.auth." + view.widget.cc.auth)
      }
      Row {
        width: parent.width
        spacing: Style.space(8)
        TextField {
          id: tokenField
          width: parent.width - connectButton.width - parent.spacing
          password: true
          placeholderText: view.strings.t("cc.token_placeholder")
          foreground: view.widget.popupText
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
          onAccepted: connectButton.clicked()
        }
        Button {
          id: connectButton
          anchors.verticalCenter: parent.verticalCenter
          text: view.strings.t("cc.connect")
          iconText: "󰌷"
          bordered: true
          foreground: view.widget.popupText
          enabled: tokenField.text.trim() !== "" && !view.widget.cc.busy
          onClicked: {
            view.widget.service.ccSend({ cmd: "cc_token", token: tokenField.text.trim() })
            tokenField.text = ""
            view.widget.refocus()
          }
        }
      }
    }
    Column {                   // one role's tuning, then holding it at a speed
      visible: view.widget.cc.auth === "ok"
      width: (parent.width - parent.spacing) / 2
      spacing: Style.space(8)

      SectionHeader {
        icon: "󰒓"
        text: view.strings.t("fans.tuning")
        value: view.widget.roleNow ? view.widget.roleNow.profile : ""
      }
      ChoiceGrid {
        strings: view.strings
        columns: 3
        values: view.widget.roleNames
        labelPrefix: "role."
        current: view.widget.tuneRole
        onPicked: function(v) { view.widget.tuneRole = v }
      }
      StepRow {
        label: view.strings.t("tune.response_delay")
        value: view.widget.tuneLabel("response_delay", view.widget.tuneValue("response_delay"))
        active: view.widget.canEdit
        onStepped: function(dir, big) { view.widget.stepTune("response_delay", dir, big, 1, 0, 60) }
      }
      StepRow {
        label: view.strings.t("tune.deviance")
        value: view.widget.tuneLabel("deviance", view.widget.tuneValue("deviance"))
        active: view.widget.canEdit
        onStepped: function(dir, big) { view.widget.stepTune("deviance", dir, big, 0.5, 0, 10) }
      }
      ToggleRow {
        label: view.strings.t("tune.only_downward")
        checked: view.widget.tuneValue("only_downward") === true
        active: view.widget.canEdit
        onFlipped: function(to) { view.widget.setTune("only_downward", to) }
      }
      StepRow {
        label: view.strings.t("tune.duty_maximum")
        value: view.widget.tuneLabel("duty_maximum", view.widget.tuneValue("duty_maximum"))
        active: view.widget.canEdit
        onStepped: function(dir, big) { view.widget.stepTune("duty_maximum", dir, big, 5, 5, 100) }
      }
      StepRow {
        label: view.strings.t("tune.step_size_max_decreasing")
        value: view.widget.tuneLabel("step_size_max_decreasing", view.widget.tuneValue("step_size_max_decreasing"))
        active: view.widget.canEdit
        onStepped: function(dir, big) { view.widget.stepDown(dir, big) }
      }
      ToggleRow {
        label: view.strings.t("tune.bypass_min_at_extremes")
        checked: view.widget.tuneValue("bypass_min_at_extremes") === true
        active: view.widget.canEdit
        onFlipped: function(to) { view.widget.setTune("bypass_min_at_extremes", to) }
      }
      StepRow {
        label: view.strings.t("tune.smoothing")
        value: view.widget.smoothingLabel(view.widget.smoothingNow)
        active: view.widget.canEdit
        onStepped: function(dir, big) { view.widget.stepSmoothing(dir) }
      }
      StepRow {
        visible: view.widget.tuneRole === "exhaust"
        label: view.strings.t("tune.pressure")
        value: view.widget.pressureLabel(view.widget.pressureNow)
        active: view.widget.canEdit
        onStepped: function(dir, big) { view.widget.stepPressure(dir, big) }
      }
      PlainText {
        width: parent.width
        wrapMode: Text.WordWrap
        color: Qt.darker(view.widget.popupText, 1.4)
        text: view.strings.t("fans.tuning_note." + view.widget.tuneRole)
      }
      Row {
        visible: view.widget.tuneEdited
        spacing: Style.space(6)
        Button {
          text: view.strings.t("cards.apply")
          iconText: "󰄬"
          bordered: true
          foreground: view.widget.popupText
          enabled: view.widget.canEdit
          onClicked: view.widget.askTune()
        }
        Button {
          text: view.strings.t("cards.discard")
          iconText: "󰑐"
          foreground: view.widget.popupText
          onClicked: view.widget.tuneDraft = ({ fields: {}, smoothing: undefined, pressure: undefined })
        }
      }

      PanelSeparator { foreground: view.widget.popupText }

      SectionHeader {
        icon: "󰏤"
        text: view.strings.t("fans.hold")
        value: view.widget.cc.hold && view.widget.cc.hold[view.widget.tuneRole] !== undefined
          ? view.strings.t("fans.held_at").arg(Commons.I18n.formatNumber(view.widget.cc.hold[view.widget.tuneRole])) : ""
      }
      StepRow {
        label: view.strings.t("fans.hold_at").arg(view.strings.t("role." + view.widget.tuneRole))
        value: view.strings.t("popup.percent").arg(Commons.I18n.formatNumber(view.widget.holdDuty))
        onStepped: function(dir, big) { view.widget.holdDuty = Math.max(20, Math.min(100, view.widget.holdDuty + dir * (big ? 20 : 5))) }
      }
      Row {
        spacing: Style.space(6)
        Button {
          text: view.strings.t("fans.hold_button")
          iconText: "󰏤"
          bordered: true
          foreground: view.widget.popupText
          enabled: view.widget.canEdit
          onClicked: view.widget.askHold()
        }
        Button {
          visible: view.widget.cc.hold && view.widget.cc.hold[view.widget.tuneRole] !== undefined
          text: view.strings.t("fans.release")
          iconText: "󰐊"
          foreground: view.widget.popupText
          enabled: !view.widget.cc.busy
          onClicked: view.widget.service.ccSend({ cmd: "cc_release", role: view.widget.tuneRole })
        }
      }
    }
  }
}
