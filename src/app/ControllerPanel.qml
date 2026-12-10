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
 // Inside «Налаштування станції» the hub has the one «Закрити».
 property bool inHub: false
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
 // Why the controls cannot go on now ("" = they can); re-read with the agent's state line (it changes 2×/s).
 readonly property string agentBlock: hasAgent && !cameraAgent.enabled ? (cameraAgent.text, cameraAgent.blockReason || "") : ""
 function secondsText(v) { return Number(v).toLocaleString(Qt.locale("uk_UA"), "f", Number(v) % 1 === 0 ? 0 : 1) }
 readonly property string holdText: hasAgent ? secondsText(cameraAgent.holdSeconds) : "3"
 property bool confirmAgent: false
 property bool confirmAgentOff: false
 // Owner, 2026-12-04 (option 1): the main things on top, the rare ones folded.
 property bool allChannels: false
 // Nothing known about the channels yet (a joystick without its stick setup): show them all.
 readonly property bool anyRole: { for (var i = 0; i < roles.length; i++) if (roles[i]) return true; return false }
 property bool droneOpen: false
 // A channel's position in words, for the switches' rows.
 function posText(us) { return us === undefined ? "" : (us < 1300 ? "внизу" : (us > 1700 ? "вгорі" : "посередині")) }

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
   Text { text: "Пульт"; color: root.fg; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
   Button { visible: !root.inHub; text: "Закрити"; onClicked: root.closeRequested() }
  }

  ScrollView {
   id: scroll
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   contentWidth: availableWidth

   ColumnLayout {
    width: scroll.availableWidth - theme.scrollGutter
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
      Text {
       objectName: "controllerOldScript"
       visible: root.via === "script" && !controllerActions.sticksKnown
       text: "На пульті старий скрипт: станція вважає канали AETR. Запишіть новий скрипт (пульт як флешка → «Записати скрипт на пульт») — тоді станція сама побачить, який канал від якого стіка."
       color: root.amber; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Button {
       objectName: "controllerInstructions"
       visible: root.via !== "script" || !controllerActions.sticksKnown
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
       visible: root.allChannels || !root.anyRole || (root.roles[index] || "") !== ""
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
    Button {
     objectName: "controllerAllChannels"
     visible: root.ch.length > 0 && root.anyRole
     flat: true; font.pixelSize: 12
     text: (root.allChannels ? "Лише ті, що щось роблять ▴" : "Усі канали (" + root.ch.length + ") ▸")
     onClicked: root.allChannels = !root.allChannels
     HoverHint { text: "Звичайно видно стіки й канали призначених тумблерів; тут — усі канали, як їх видає пульт." }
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
      readonly property int chan: modelData.channel === undefined ? -1 : modelData.channel
      objectName: key === "swap" ? "swapSwitchSection" : "controllerAction_" + key
      Layout.fillWidth: true
      implicitHeight: actionRow.implicitHeight + 8
      radius: 6
      color: theme.surface2
      border.color: modelData.learning ? root.blue : theme.line
      RowLayout {
       id: actionRow
       anchors.fill: parent
       anchors.leftMargin: 10; anchors.rightMargin: 6; anchors.topMargin: 4; anchors.bottomMargin: 4
       spacing: 8
       Text {
        text: modelData.name; color: root.fg; font.bold: true; font.pixelSize: 13
        elide: Text.ElideRight; Layout.fillWidth: true
        Layout.minimumWidth: Math.min(implicitWidth, 150)
        HoverHint { text: modelData.hint }
       }
       // The IR-cut filter by hand, in its own row (no separate block).
       Row {
        visible: key === "ircut" && root.hasNight
        spacing: 4
        Button { objectName: "nightDay"; leftPadding: 8; rightPadding: 8; implicitWidth: implicitContentWidth + 16; text: "День"; flat: true; font.pixelSize: 12; implicitHeight: 28; topPadding: 2; bottomPadding: 2; enabled: root.hasNight && !cameraNight.busy; highlighted: root.hasNight && cameraNight.mode === "day"; onClicked: cameraNight.setNight(false) }
        Button { objectName: "nightNight"; leftPadding: 8; rightPadding: 8; implicitWidth: implicitContentWidth + 16; text: "Ніч"; flat: true; font.pixelSize: 12; implicitHeight: 28; topPadding: 2; bottomPadding: 2; enabled: root.hasNight && !cameraNight.busy; highlighted: root.hasNight && cameraNight.mode === "night"; onClicked: cameraNight.setNight(true) }
        Button {
         objectName: "nightUnstick"; leftPadding: 8; rightPadding: 8; implicitWidth: implicitContentWidth + 16; text: "Клацнути"; flat: true; font.pixelSize: 12; implicitHeight: 28; topPadding: 2; bottomPadding: 2; enabled: root.hasNight && !cameraNight.busy; onClicked: cameraNight.unstick()
         HoverHint { text: "Якщо вдень картинка чорно-біла — шторка запала: станція клацне нею кілька разів." }
        }
       }
       Text {
        objectName: key === "swap" ? "swapChannel" : "controllerActionChannel_" + key
        text: key === "swap" ? controllerActions.swapText : modelData.text
        // «не призначено» is said by the «Призначити» button itself (keeps the row short, audit 2026-12-04).
        visible: modelData.assigned || modelData.learning
        color: modelData.assigned ? root.fg : root.sub; font.pixelSize: 12
        horizontalAlignment: Text.AlignRight; wrapMode: Text.WordWrap
        Layout.preferredWidth: modelData.learning ? 170 : 90
       }
       Text {
        objectName: "controllerActionPos_" + key
        visible: modelData.assigned && !modelData.learning && chan >= 0 && chan < root.ch.length
        text: visible ? (modelData.kind === "axis" ? root.ch[chan] : root.posText(root.ch[chan])) : ""
        color: root.blue; font.pixelSize: 12; font.features: { "tnum": 1 }
        horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 70
       }
       Button {
        objectName: key === "swap" ? "assignSwap" : "controllerAssign_" + key
        text: modelData.learning ? "Скасувати" : (modelData.assigned ? "Змінити" : "Призначити")
        flat: true; font.pixelSize: 12; implicitHeight: 28; topPadding: 2; bottomPadding: 2
        // Without a radio there is nothing to flip: assigning waits for it (audit 2026-12-04).
        enabled: modelData.learning || (!controllerActions.learning && controllerActions.via !== "")
        onClicked: modelData.learning ? controllerActions.cancelLearning() : controllerActions.learn(key)
       }
       Button {
        objectName: key === "swap" ? "clearSwap" : "controllerClear_" + key
        text: "✕"; flat: true; font.pixelSize: 12; implicitHeight: 28; topPadding: 2; bottomPadding: 2
        visible: modelData.assigned && !modelData.learning
        onClicked: controllerActions.clear(key)
        HoverHint { text: "Прибрати тумблер з цієї дії." }
       }
      }
     }
    }
    Text { objectName: "nightMessage"; visible: text !== ""; text: root.hasNight ? cameraNight.message : ""; color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Text { objectName: "swapMessage"; visible: text !== ""; text: controllerActions.message; color: root.amber; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12 }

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
       Button {
        objectName: "agentToggle"
        flat: true; Layout.fillWidth: true
        onClicked: root.droneOpen = !root.droneOpen
        contentItem: RowLayout {
         spacing: 6
         Text { text: "Керування дроном через станцію"; color: root.fg; font.bold: true; font.pixelSize: 13 }
         Text { text: root.hasAgent ? "· " + (cameraAgent.enabled ? "працює" : "вимкнено") : ""; color: root.hasAgent && cameraAgent.enabled ? root.green : root.sub; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
         Text { text: root.droneOpen || root.confirmAgent || root.confirmAgentOff ? "▾" : "▸"; color: root.sub; font.pixelSize: 13 }
        }
        background: Item {}
       }
       Switch {
        objectName: "agentSwitch"
        palette.dark: theme.accent  // on looked like off (Basic style, our theme's greys)
        checked: root.hasAgent && cameraAgent.enabled
        // Off and it cannot go on: greyed, the reason under it («Тести 2.1.3»: it stayed off without a word).
        enabled: root.hasAgent && !cameraAgent.busy && !root.confirmAgent && !root.confirmAgentOff
                 && (cameraAgent.enabled || root.agentBlock === "")
        // Both ways only after «Так»: switching off by a stray click would hand the drone to its failsafe. The switch
        // always shows the agent's real state (owner's recording 2026-12-08: a broken binding showed «вимкнено» and
        // asked «Вимкнути?»): the click only asks, by what is running now, and the binding is put back.
        onToggled: {
         var on = root.hasAgent && cameraAgent.enabled
         checked = Qt.binding(function() { return root.hasAgent && cameraAgent.enabled })
         if (on) root.confirmAgentOff = true
         else root.confirmAgent = true
        }
       }
      }
      Text {
       objectName: "agentBlock"
       visible: text !== ""
       text: root.agentBlock !== "" ? "Не вмикається: " + root.agentBlock : ""
       color: root.amber; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      ColumnLayout {
       objectName: "agentDetails"
       visible: root.droneOpen || root.confirmAgent || root.confirmAgentOff
       Layout.fillWidth: true
       spacing: 6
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
      RowLayout {
       objectName: "agentConfirmOff"
       visible: root.confirmAgentOff
       spacing: 6
       Text { text: "Пульт більше не керуватиме дроном через станцію. Вимкнути?"; color: root.amber; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
       Button { objectName: "agentConfirmOffYes"; text: "Так, вимкнути"; onClicked: { root.confirmAgentOff = false; cameraAgent.setEnabled(false) } }
       Button { text: "Скасувати"; flat: true; onClicked: root.confirmAgentOff = false }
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
         {key: "hold", label: "Тримати " + root.holdText + " с, далі без сигналу"},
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
      // «Тримати останні команди» in seconds (owner, 2026-12-10): typed by hand, 3 s recommended, «Як із заводу» back.
      RowLayout {
       objectName: "agentHold"
       visible: root.hasAgent && cameraAgent.failsafe === "hold"
       Layout.fillWidth: true
       spacing: 6
       Text { text: "Тримати останні команди пульта"; color: root.fg; font.pixelSize: 12 }
       TextField {
        id: holdField
        objectName: "agentHoldField"
        text: root.holdText
        implicitWidth: 56
        horizontalAlignment: TextInput.AlignHCenter
        inputMethodHints: Qt.ImhFormattedNumbersOnly
        validator: RegularExpressionValidator { regularExpression: /^[0-9]{0,2}([.,][0-9])?$/ }
        onEditingFinished: { cameraAgent.setHoldSeconds(text); text = Qt.binding(function() { return root.holdText }) }
        HoverHint { text: "Скільки секунд після втрати зв’язку (і ще 0,5 с очікування) камера шле польотнику останні положення стіків, далі — failsafe польотника. Від " + root.secondsText(cameraAgent.holdMin) + " до " + root.secondsText(cameraAgent.holdMax) + " с." }
       }
       Text { text: "с"; color: root.fg; font.pixelSize: 12 }
       Button {
        objectName: "agentHoldReset"
        text: "↺ Як із заводу"
        flat: true
        enabled: cameraAgent.holdSeconds !== cameraAgent.holdDefault
        onClicked: cameraAgent.resetHold()
        HoverHint { text: "Повернути рекомендовані " + root.secondsText(cameraAgent.holdDefault) + " с." }
       }
       Text {
        text: cameraAgent.holdSeconds === cameraAgent.holdDefault ? "· рекомендовано" : "· рекомендовано " + root.secondsText(cameraAgent.holdDefault) + " с"
        color: cameraAgent.holdSeconds === cameraAgent.holdDefault ? root.green : root.sub; font.pixelSize: 11
        Layout.fillWidth: true; elide: Text.ElideRight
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
      }
      // Messages show even when folded: a refusal must be seen.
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
