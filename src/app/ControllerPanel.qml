import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Пульт» (owner, 2026-12-03): the radio's sticks and channels live, and which switch does what on the
// station (streams, «картинка в картинці», the IR-cut filter, the preset, recording, zoom). A switch is
// assigned by flipping it; a stick channel is refused. Opened from the flight bar and from the settings.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal instructionsRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color line: theme.line
 property color blue: theme.accent
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 readonly property var ch: controllerActions.channels || []
 // How the radio comes in (owner, 2026-12-03): "script" = our uhpult over USB Serial (VCP), every channel as
 // the radio gives it; "joystick" = the old way, a few channels only; "" = not seen.
 readonly property string via: controllerActions.via || ""
 readonly property var roles: controllerActions.channelRoles || []
 readonly property var sticks: controllerActions.sticks || ({})
 readonly property bool hasNight: typeof cameraNight !== "undefined" && cameraNight !== null
 readonly property bool hasAgent: typeof cameraAgent !== "undefined" && cameraAgent !== null
 property bool confirmAgent: false

 function healthColor(health) {
  return health === "ready" ? green : (health === "problem" ? red : (health === "attention" ? amber : sub))
 }
 // A stick's position −1…1 from its channel (1000…2000).
 function stick(name) {
  var i = sticks[name]
  if (i === undefined || i >= ch.length) return 0
  return Math.max(-1, Math.min(1, (ch[i] - 1500) / 500))
 }

 Component.onCompleted: { controllerRuntime.activate(); controllerActions.setWatching(true) }
 Component.onDestruction: { controllerRuntime.deactivate(); controllerActions.setWatching(false); if (controllerActions.learning) controllerActions.cancelLearning() }

 component StickBox: Rectangle {
  property real sx: 0
  property real sy: 0
  property string label: ""
  width: 110; height: 110; radius: 10
  color: theme.surface2; border.color: root.line
  Rectangle { anchors.centerIn: parent; width: 1; height: parent.height - 16; color: root.line }
  Rectangle { anchors.centerIn: parent; height: 1; width: parent.width - 16; color: root.line }
  Rectangle {
   width: 16; height: 16; radius: 8; color: root.blue
   x: (parent.width - width) / 2 + parent.sx * (parent.width - width - 12) / 2
   y: (parent.height - height) / 2 - parent.sy * (parent.height - height - 12) / 2
  }
  Text { anchors.top: parent.bottom; anchors.topMargin: 3; anchors.horizontalCenter: parent.horizontalCenter; text: parent.label; color: root.sub; font.pixelSize: 11 }
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 10

  RowLayout {
   Layout.fillWidth: true
   Text { text: "ПУЛЬТ"; color: root.fg; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { text: "Закрити"; onClicked: root.closeRequested() }
  }

  ScrollView {
   id: scroll
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   contentWidth: availableWidth

   ColumnLayout {
    width: scroll.availableWidth
    spacing: 12

    Rectangle {
     objectName: "controllerStatusCard"
     Layout.fillWidth: true
     implicitHeight: statusColumn.implicitHeight + 24
     radius: 12
     color: theme.surface2
     border.color: root.via === "script" ? root.green : (root.via === "joystick" ? root.amber : root.healthColor(controllerRuntime.health))
     ColumnLayout {
      id: statusColumn
      anchors.fill: parent
      anchors.margins: 12
      spacing: 4
      Text {
       objectName: "controllerName"
       text: root.via === "script" ? "✓ Пульт: усі " + root.ch.length + " каналів"
           : (controllerRuntime.controllerName || (root.via === "joystick" ? "Пульт як джойстик" : "Пульт не підключено"))
       color: root.via === "script" ? root.green : root.fg; font.pixelSize: 17; font.bold: true
      }
      Text {
       objectName: "controllerSummary"
       text: root.via === "script" ? "Станція бачить кожен канал так, як його видає сам пульт (наш скрипт uhpult через USB Serial (VCP))."
           : root.via === "joystick" ? "Пульт підключено як джойстик: видно лише " + root.ch.length + " каналів. Щоб станція бачила всі канали так, як їх видає пульт, поставте наш скрипт — це один раз, близько 2 хвилин. " + controllerRuntime.summary
           : controllerRuntime.controllerName ? controllerRuntime.summary
           : "Підключіть пульт USB-кабелем і виберіть на ньому «USB Serial (VCP)». На пульті має стояти наш скрипт uhpult."
       color: root.sub; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Button {
       objectName: "controllerInstructions"
       visible: root.via !== "script"
       text: "Як поставити скрипт на пульт ›"
       flat: true
       onClicked: root.instructionsRequested()
      }
     }
    }

    // Sticks (mode 2: throttle and yaw on the left) and every channel, live.
    RowLayout {
     objectName: "controllerSticks"
     visible: root.ch.length > 0 && !controllerRuntime.wizardActive
     Layout.fillWidth: true
     Layout.bottomMargin: 16
     spacing: 16
     StickBox { label: "газ · рискання"; sx: root.stick("рискання"); sy: root.stick("газ") }
     StickBox { label: "тангаж · крен"; sx: root.stick("крен"); sy: root.stick("тангаж") }
     Item { Layout.fillWidth: true }
    }
    GridLayout {
     objectName: "controllerChannels"
     visible: root.ch.length > 0
     Layout.fillWidth: true
     columns: 2
     columnSpacing: 12
     rowSpacing: 4
     Repeater {
      model: root.ch.length
      RowLayout {
       required property int index
       Layout.fillWidth: true
       spacing: 6
       Text { text: "К" + (index + 1); color: root.fg; font.pixelSize: 12; font.bold: true; Layout.preferredWidth: 26 }
       Rectangle {
        Layout.fillWidth: true; height: 14; radius: 3; color: theme.surface2; border.color: root.line
        Rectangle {
         height: parent.height - 4; y: 2; x: 2; radius: 2
         width: Math.max(2, (parent.width - 4) * Math.max(0, Math.min(1, (root.ch[index] - 1000) / 1000)))
         color: root.roles[index] ? root.blue : root.sub
        }
        Text { anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter; text: root.ch[index]; color: root.fg; font.pixelSize: 10; font.features: { "tnum": 1 } }
       }
       Text { text: root.roles[index] || ""; color: root.sub; font.pixelSize: 11; elide: Text.ElideRight; Layout.preferredWidth: 110 }
      }
     }
    }
    // Setup wizard.
    ColumnLayout {
     visible: controllerRuntime.wizardActive
     Layout.fillWidth: true
     spacing: 8
     Text {
      objectName: "wizardPrompt"
      text: controllerRuntime.wizardPrompt
      color: root.fg; font.pixelSize: 16; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     Flow {
      Layout.fillWidth: true
      spacing: 6
      Repeater {
       model: controllerRuntime.channels
       Rectangle {
        required property var modelData
        required property int index
        width: 86; height: 34; radius: 8; color: theme.surface2; border.color: root.line
        Text { anchors.centerIn: parent; text: "К" + (index + 1) + ": " + Math.round(modelData); color: root.sub; font.pixelSize: 12 }
       }
      }
     }
    }

    Text {
     objectName: "stepError"
     visible: controllerRuntime.stepError !== ""
     text: controllerRuntime.stepError
     color: root.amber; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }

    // What the switches do in flight.
    Text { text: "Тумблери пульта"; color: root.fg; font.pixelSize: 16; font.bold: true; Layout.topMargin: 4 }
    Text {
     text: "«Призначити» — і перемкніть потрібний тумблер. Діє лише в польоті. Не беріть тумблер ARM чи режимів польотника: стіки станція не дасть."
     color: root.sub; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12
    }
    Repeater {
     model: controllerActions.actions
     Rectangle {
      required property var modelData
      readonly property string key: modelData.key
      objectName: key === "swap" ? "swapSwitchSection" : "controllerAction_" + key
      Layout.fillWidth: true
      implicitHeight: actionRow.implicitHeight + 16
      radius: 8
      color: theme.surface2
      border.color: modelData.learning ? root.blue : theme.line
      RowLayout {
       id: actionRow
       anchors.fill: parent
       anchors.margins: 8
       spacing: 8
       ColumnLayout {
        Layout.fillWidth: true
        spacing: 1
        Text { text: modelData.name; color: root.fg; font.bold: true; font.pixelSize: 13 }
        Text { text: modelData.hint; color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
       }
       Text {
        objectName: key === "swap" ? "swapChannel" : "controllerActionChannel_" + key
        text: key === "swap" ? controllerActions.swapText : modelData.text
        color: modelData.assigned ? root.fg : root.sub; font.pixelSize: 13
        horizontalAlignment: Text.AlignRight; wrapMode: Text.WordWrap
        Layout.preferredWidth: modelData.learning ? 170 : 100
       }
       Button {
        objectName: key === "swap" ? "assignSwap" : "controllerAssign_" + key
        text: modelData.learning ? "Скасувати" : "Призначити"
        enabled: !controllerActions.learning || modelData.learning
        onClicked: modelData.learning ? controllerActions.cancelLearning() : controllerActions.learn(key)
       }
       Button {
        objectName: key === "swap" ? "clearSwap" : "controllerClear_" + key
        text: "Прибрати"; flat: true
        visible: modelData.assigned && !modelData.learning
        onClicked: controllerActions.clear(key)
       }
      }
     }
    }
    Text { objectName: "swapMessage"; visible: text !== ""; text: controllerActions.message; color: root.amber; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12 }

    // The IR-cut filter by hand: a stuck one leaves the picture black-and-white in daylight.
    Rectangle {
     objectName: "controllerNight"
     visible: root.hasNight
     Layout.fillWidth: true
     implicitHeight: nightColumn.implicitHeight + 16
     radius: 8; color: theme.surface2; border.color: theme.line
     ColumnLayout {
      id: nightColumn
      anchors.fill: parent; anchors.margins: 8; spacing: 6
      Text { text: "Шторка камери"; color: root.fg; font.bold: true; font.pixelSize: 13 }
      Text {
       text: "Якщо вдень картинка чорно-біла — шторка запала: натисніть «Клацнути»."
       color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      RowLayout {
       spacing: 6
       Button { objectName: "nightDay"; text: "День"; enabled: root.hasNight && !cameraNight.busy; highlighted: root.hasNight && cameraNight.mode === "day"; onClicked: cameraNight.setNight(false) }
       Button { objectName: "nightNight"; text: "Ніч"; enabled: root.hasNight && !cameraNight.busy; highlighted: root.hasNight && cameraNight.mode === "night"; onClicked: cameraNight.setNight(true) }
       Button { objectName: "nightUnstick"; text: "Клацнути"; enabled: root.hasNight && !cameraNight.busy; onClicked: cameraNight.unstick() }
      }
      Text { visible: text !== ""; text: root.hasNight ? cameraNight.message : ""; color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     }
    }

    // The drone's controls over IP (owner, 2026-12-03): radio → station → our agent on the camera → the
    // flight controller. On and off only on the ground; the failsafe like a receiver's.
    Rectangle {
     objectName: "controllerDrone"
     visible: root.hasAgent
     Layout.fillWidth: true
     implicitHeight: droneColumn.implicitHeight + 16
     radius: 8; color: theme.surface2; border.color: root.hasAgent && cameraAgent.enabled ? root.green : theme.line
     ColumnLayout {
      id: droneColumn
      anchors.fill: parent; anchors.margins: 8; spacing: 6
      RowLayout {
       Layout.fillWidth: true
       Text { text: "Керування дроном через станцію"; color: root.fg; font.bold: true; font.pixelSize: 13; Layout.fillWidth: true }
       Switch {
        objectName: "agentSwitch"
        checked: root.hasAgent && cameraAgent.enabled
        enabled: root.hasAgent && !cameraAgent.busy && !root.confirmAgent
        onToggled: {
         if (checked) { checked = false; root.confirmAgent = true }
         else cameraAgent.setEnabled(false)
        }
       }
      }
      Text {
       text: "Канали пульта йдуть через станцію й камеру в польотник — як з приймача. Вмикається й вимикається лише на землі."
       color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      RowLayout {
       objectName: "agentConfirm"
       visible: root.confirmAgent
       spacing: 6
       Text { text: "Перший раз — без пропелерів. Увімкнути?"; color: root.amber; font.pixelSize: 12 }
       Button { objectName: "agentConfirmYes"; text: "Так, увімкнути"; highlighted: true; onClicked: { root.confirmAgent = false; cameraAgent.setEnabled(true) } }
       Button { text: "Скасувати"; flat: true; onClicked: root.confirmAgent = false }
      }
      Text {
       objectName: "agentState"
       text: root.hasAgent ? "Стан: " + cameraAgent.text : ""
       color: root.hasAgent && cameraAgent.takes === true ? root.green : (root.hasAgent && cameraAgent.takes === false ? root.amber : root.fg)
       font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Text { objectName: "agentFix"; visible: text !== ""; text: root.hasAgent ? cameraAgent.fixHint : ""; color: root.amber; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      Text { text: "Якщо зв’язок зі станцією зник (0,5 с):"; color: root.fg; font.pixelSize: 12 }
      Flow {
       Layout.fillWidth: true
       spacing: 6
       Repeater {
        model: [
         {key: "stop", label: "Без сигналу (рекомендовано)"},
         {key: "hold", label: "Тримати 1 с, далі без сигналу"},
         {key: "values", label: "Задані положення"}
        ]
        Button {
         objectName: "agentFailsafe_" + modelData.key
         text: modelData.label
         checkable: true
         checked: root.hasAgent && cameraAgent.failsafe === modelData.key
         highlighted: checked
         onClicked: cameraAgent.setFailsafe(modelData.key)
        }
       }
      }
      Text {
       text: !root.hasAgent ? "" : cameraAgent.failsafe === "stop" ? "Камера перестає слати канали — спрацьовує failsafe самого польотника (як при втраті приймача)."
             : cameraAgent.failsafe === "hold" ? "Коротка втрата не смикає дрон; довша — failsafe польотника."
             : (cameraAgent.failsafeValues.length ? "Камера шле збережені положення (" + cameraAgent.failsafeValues.slice(0, 4).join(" · ") + " …). Польотник failsafe не побачить — задайте там тумблер failsafe/RTH."
                : "Поставте стіки й тумблери, як треба при втраті зв’язку, і натисніть «Запам’ятати».")
       color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Button {
       objectName: "agentCapture"
       visible: root.hasAgent && cameraAgent.failsafe === "values"
       text: "Запам’ятати поточні положення пульта"
       onClicked: cameraAgent.captureFailsafe()
      }
      Text { objectName: "agentMessage"; visible: text !== ""; text: root.hasAgent ? cameraAgent.message : ""; color: root.amber; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     }
    }
   }
  }

  // The stick setup (joystick era). Through our script the sticks are the radios' usual AETR (owner,
  // 2026-12-03): nothing to set up; the channel list above names each stick.
  RowLayout {
   objectName: "controllerWizardRow"
   visible: root.via !== "script"
   Layout.fillWidth: true
   spacing: 8
   Button {
    objectName: "configureController"
    visible: controllerRuntime.canConfigure || controllerRuntime.canForget
    enabled: !controllerRuntime.wizardActive
    text: controllerRuntime.restored ? "Налаштувати стіки заново" : "Налаштувати стіки"
    highlighted: !controllerRuntime.restored
    onClicked: controllerRuntime.startWizard()
   }
   Button {
    visible: controllerRuntime.wizardActive
    text: controllerRuntime.wizardStep === "sweep" ? "Готово" : "Далі"
    highlighted: true
    onClicked: controllerRuntime.nextStep()
   }
   Button {
    visible: controllerRuntime.wizardActive
    text: "Скасувати"
    flat: true
    onClicked: controllerRuntime.cancelWizard()
   }
   Item { Layout.fillWidth: true }
   Button {
    visible: controllerRuntime.canForget
    text: "Забути налаштування"
    flat: true
    onClicked: controllerRuntime.forgetProfile()
   }
  }
 }
}
