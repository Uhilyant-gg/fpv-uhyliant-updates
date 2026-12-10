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
 // The assigned switches' positions now (controllerActions.live) and the controller's own use of each channel.
 readonly property var live: controllerActions.live || ({})
 readonly property var fcCh: controllerActions.channelFc || []
 // «К5 = ARM · К6 = режими польоту»: the controller's switches the station never takes.
 readonly property string fcBlocked: {
  var out = [], list = controllerActions.fcSwitches || []
  for (var i = 0; i < list.length; i++) if (list[i].block) out.push("К" + (list[i].channel + 1) + " = " + list[i].name)
  return out.join(" · ")
 }
 // The one line on top (controller_actions.status_line).
 readonly property var status: (root.ch, controllerActions.conflicts, controllerActions.sticksKnown,
  controllerActions.statusLine({present: hasAgent, enabled: hasAgent && cameraAgent.enabled,
                                link: hasAgent ? cameraAgent.link : ({}), takes: hasAgent ? cameraAgent.takes : null}))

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

    // One line on top (owner 2026-12-10, «Пульт» item 3): how the radio comes, its channels, the drone's controls over
    // IP and how fresh they are; when something is wrong — what, and what to do.
    Rectangle {
     objectName: "controllerStatusCard"
     Layout.fillWidth: true
     implicitHeight: statusColumn.implicitHeight + 20
     radius: 10
     readonly property string level: root.status.level || "bad"
     color: level === "ok" ? theme.okTint : (level === "warn" ? theme.warnTint : theme.badTint)
     border.color: level === "ok" ? root.green : (level === "warn" ? root.amber : root.red)
     ColumnLayout {
      id: statusColumn
      anchors.fill: parent
      anchors.margins: 10
      spacing: 4
      Text {
       objectName: "controllerStatusLine"
       text: root.status.text || ""
       color: root.fg; font.pixelSize: 15; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Text {
       objectName: "controllerSummary"
       visible: root.via !== "script" && text !== ""
       text: root.via === "joystick" ? (controllerRuntime.controllerName ? controllerRuntime.controllerName + ". " : "") + "Як джойстик видно лише частину каналів. Щоб станція бачила всі, поставте наш скрипт — один раз, близько 2 хвилин. " + controllerRuntime.summary
           : controllerRuntime.controllerName ? controllerRuntime.summary
           : "На пульті має стояти наш скрипт uhpult."
       color: root.sub; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12
      }
      Text {
       objectName: "controllerOldScript"
       visible: root.via === "script" && !controllerActions.sticksKnown
       text: "На пульті старий скрипт: станція вважає канали AETR. Підключіть пульт як флешку («USB Storage (SD)»): станція сама запише новий скрипт — тоді станція сама побачить, який канал від якого стіка."
       color: root.amber; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12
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

    // The main thing first (owner 2026-12-10, item 4): the drone's controls over IP (radio → station → our agent on
    // the camera → the flight controller) with what happens when the link is gone. On and off only on the ground.
    Rectangle {
     objectName: "controllerDrone"
     visible: root.hasAgent
     Layout.fillWidth: true
     implicitHeight: droneColumn.implicitHeight + 20
     radius: 10; color: theme.surface2; border.color: root.hasAgent && cameraAgent.enabled ? root.green : theme.line
     ColumnLayout {
      id: droneColumn
      anchors.fill: parent; anchors.margins: 10; spacing: 6
      RowLayout {
       Layout.fillWidth: true
       spacing: 6
       Text { text: "Керування дроном через станцію"; color: root.fg; font.bold: true; font.pixelSize: 16 }
       Text { objectName: "agentOnText"; text: root.hasAgent ? "· " + (cameraAgent.enabled ? "увімкнено" : "вимкнено") : ""; color: root.hasAgent && cameraAgent.enabled ? root.green : root.sub; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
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
       visible: root.hasAgent && cameraAgent.enabled
       text: root.hasAgent ? "Стан: " + cameraAgent.text : ""
       color: root.hasAgent && cameraAgent.takes === true ? root.green : (root.hasAgent && cameraAgent.takes === false ? root.amber : root.fg)
       font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Text { objectName: "agentFix"; visible: text !== ""; text: root.hasAgent ? cameraAgent.fixHint : ""; color: root.amber; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      // The failsafe, always in sight (item 4: no fold).
      ColumnLayout {
       objectName: "agentDetails"
       Layout.fillWidth: true
       spacing: 6
       Text { text: "Якщо зв’язок зі станцією зник (0,5 с):"; color: root.fg; font.pixelSize: 13; font.bold: true; Layout.topMargin: 4 }
       Flow {
        Layout.fillWidth: true
        spacing: 6
        Repeater {
         model: [
          {key: "stop", label: "Без сигналу (рекомендовано)"},
          {key: "hold", label: "Тримати " + root.holdText + " с, далі без сигналу"}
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
              : "Коротка втрата не смикає дрон; довша — failsafe польотника."
        color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
       }
      }
      // Messages: a refusal must be seen.
      Text { objectName: "agentMessage"; visible: text !== ""; text: root.hasAgent ? cameraAgent.message : ""; color: root.amber; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     }
    }

    // What the switches do in flight.
    Text { text: "Тумблери пульта"; color: root.fg; font.pixelSize: 16; font.bold: true; Layout.topMargin: 6 }
    Text {
     text: "«Призначити» — і перемкніть потрібний тумблер. Діє лише в польоті. Стіки станція не дасть."
     color: root.sub; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12
    }
    // The flight controller's own ARM / mode switches (owner 2026-12-10, item 2): read from it; never taken.
    Text {
     objectName: "controllerFcSwitches"
     text: !controllerActions.fcKnown ? "Польотник ще не сказав, які тумблери в нього ARM і режими: не беріть їх для станції."
         : root.fcBlocked === "" ? "Польотник: тумблерів ARM і режимів на каналах пульта не знайдено."
         : "Польотник: " + root.fcBlocked + " — ці тумблери станція не бере."
     color: controllerActions.fcKnown ? root.sub : root.amber
     wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12
     HoverHint { text: "Станція читає налаштування польотника сама (Betaflight / INAV: «Modes»; ArduPilot: FLTMODE_CH і RCn_OPTION). Тумблер ARM чи режимів разом з дією станції армив би дрон чи міняв режим." }
    }
    // One switch on two actions (item 8): which, and a fix in one click.
    Repeater {
     model: controllerActions.conflicts
     Rectangle {
      required property var modelData
      objectName: "controllerConflict_" + modelData.channel
      Layout.fillWidth: true
      implicitHeight: conflictRow.implicitHeight + 12
      radius: 6; color: theme.warnTint; border.color: root.amber
      RowLayout {
       id: conflictRow
       anchors.fill: parent; anchors.margins: 6; spacing: 8
       Text {
        text: "⚠ Тумблер К" + (modelData.channel + 1) + " одразу на " + modelData.names.length + " діях: «" + modelData.names.join("», «") + "»"
        color: root.fg; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
       }
       Button {
        objectName: "controllerFixConflict_" + modelData.channel
        text: "Залишити лише «" + modelData.names[0] + "»"
        font.pixelSize: 12
        onClicked: controllerActions.fixConflict(modelData.channel)
       }
      }
     }
    }
    // «Призначити» met a switch another action has: move it here in one click.
    Rectangle {
     objectName: "controllerOffer"
     visible: (controllerActions.offer.key || "") !== ""
     Layout.fillWidth: true
     implicitHeight: offerRow.implicitHeight + 12
     radius: 6; color: theme.warnTint; border.color: root.amber
     RowLayout {
      id: offerRow
      anchors.fill: parent; anchors.margins: 6; spacing: 8
      Text {
       text: visible ? "Тумблер К" + (controllerActions.offer.channel + 1) + " уже керує «" + controllerActions.offer.other + "». Віддати його «" + controllerActions.offer.name + "»?" : ""
       color: root.fg; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Button { objectName: "controllerOfferYes"; text: "Так, перенести"; highlighted: true; font.pixelSize: 12; onClicked: controllerActions.acceptOffer() }
      Button { text: "Ні"; flat: true; font.pixelSize: 12; onClicked: controllerActions.declineOffer() }
     }
    }
    Repeater {
     model: controllerActions.actions
     Rectangle {
      required property var modelData
      readonly property string key: modelData.key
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
        HoverHint { text: modelData.hint + (key === "ircut" ? ". Перемкнути вручну — у ⚙ камери." : "") }
       }
       Text {
        objectName: key === "swap" ? "swapChannel" : "controllerActionChannel_" + key
        text: (key === "swap" ? controllerActions.swapText : modelData.text) + (modelData.assigned && !modelData.learning && modelData.fc ? " · " + modelData.fc : "")
        // «не призначено» is said by the «Призначити» button itself (keeps the row short, audit 2026-12-04).
        visible: modelData.assigned || modelData.learning
        color: modelData.assigned ? root.fg : root.sub; font.pixelSize: 12
        horizontalAlignment: Text.AlignRight; wrapMode: Text.WordWrap
        Layout.preferredWidth: modelData.learning ? 170 : 90
       }
       // The switch's position now and what it does (item 7).
       Text {
        objectName: "controllerActionPos_" + key
        visible: modelData.assigned && !modelData.learning && text !== ""
        text: modelData.assigned ? (root.live[key] || "") : ""
        color: root.blue; font.pixelSize: 12; font.features: { "tnum": 1 }
        horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 120; elide: Text.ElideRight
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
    Text { objectName: "swapMessage"; visible: text !== ""; text: controllerActions.message; color: root.amber; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12 }

    // The channels, live (below the main things, item 4). Sticks (mode 2: throttle and yaw on the left).
    Text { visible: root.ch.length > 0; text: "Канали пульта"; color: root.fg; font.pixelSize: 16; font.bold: true; Layout.topMargin: 6 }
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
       readonly property bool fcOwn: (root.fcCh[index] || "") !== ""
       visible: root.allChannels || !root.anyRole || (root.roles[index] || "") !== ""
       Layout.fillWidth: true
       spacing: 6
       Text { text: "К" + (index + 1); color: root.fg; font.pixelSize: 12; font.bold: true; Layout.preferredWidth: 26 }
       Rectangle {
        Layout.fillWidth: true; height: 14; radius: 3; color: theme.surface2; border.color: root.line
        Rectangle {
         height: parent.height - 4; y: 2; x: 2; radius: 2
         width: Math.max(2, (parent.width - 4) * Math.max(0, Math.min(1, (root.ch[index] - 1000) / 1000)))
         color: parent.parent.fcOwn ? root.amber : (root.roles[index] ? root.blue : root.sub)
        }
        Text { anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter; text: root.ch[index]; color: root.fg; font.pixelSize: 10; font.features: { "tnum": 1 } }
       }
       Text { text: root.roles[index] || ""; color: parent.fcOwn ? root.amber : root.sub; font.pixelSize: 11; elide: Text.ElideRight; Layout.preferredWidth: 110 }
      }
     }
    }
    Button {
     objectName: "controllerAllChannels"
     visible: root.ch.length > 0 && root.anyRole
     flat: true; font.pixelSize: 12
     text: (root.allChannels ? "Лише ті, що щось роблять ▴" : "Усі канали (" + root.ch.length + ") ▸")
     onClicked: root.allChannels = !root.allChannels
     HoverHint { text: "Звичайно видно стіки, тумблери польотника й канали призначених тумблерів; тут — усі канали, як їх видає пульт." }
    }
    // The stick setup wizard (a radio as a joystick only, item 6).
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
   }
  }

  // The stick setup (joystick era). Through our script the sticks are the radios' usual AETR (owner,
  // 2026-12-03): nothing to set up; the channel list above names each stick. Only for a radio as a joystick (owner
  // 2026-12-10, item 6).
  RowLayout {
   objectName: "controllerWizardRow"
   visible: root.via === "joystick" || controllerRuntime.wizardActive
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
