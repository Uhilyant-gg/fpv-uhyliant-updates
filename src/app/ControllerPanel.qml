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
 function secondsText(v) { return Number(v).toLocaleString(Qt.locale("uk_UA"), "f", Number(v) % 1 === 0 ? 0 : 1) }
 readonly property string holdText: hasAgent ? secondsText(cameraAgent.holdSeconds) : "3"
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
 // Owner 2026-12-15: the same window in the settings and on the flight screen — one width (the side windows') and
 // the same content; only «Закрити» differs (the settings hub has its own).
 readonly property real contentWidth: Math.min(width, theme.sideSheet - 32)
 // The ARM / modes of the flight controller, for the hint beside «Тумблери пульта».
 readonly property string fcText: !controllerActions.fcKnown ? "Польотник ще не сказав, які тумблери в нього ARM і режими: не беріть їх для станції."
     : root.fcBlocked === "" ? "Польотник: тумблерів ARM і режимів на каналах пульта не знайдено."
     : "Польотник: " + root.fcBlocked + " — ці тумблери станція не бере."
 readonly property var agentLink: hasAgent ? (cameraAgent.link || ({})) : ({})
 readonly property var agentState: hasAgent ? (cameraAgent.state || ({})) : ({})
 // The one line on top (controller_actions.status_line).
 readonly property var status: (root.ch, controllerActions.conflicts, controllerActions.sticksKnown,
  controllerActions.statusLine({present: hasAgent, state: hasAgent ? cameraAgent.state : ({})}))
 readonly property string radioName: controllerRuntime.controllerName || ""
 // «Пульт <name> · скрипт стоїть · керування через станцію працює · якщо зв’язок зник — без сигналу»; when something is
 // wrong — what it is and what to do (status.problem).
 readonly property string verdict: {
  var st = status
  if (via === "") return st.text || ""
  var head = "Пульт" + (radioName !== "" ? " " + radioName : "")
  var mark = st.level === "ok" ? "✓ " : (st.level === "warn" ? "⚠ " : "✗ ")
  if (st.level !== "ok") return mark + head + " · " + (st.problem || "")
  var parts = [head, via === "script" ? "скрипт стоїть" : "як джойстик"]
  if (hasAgent) {
   var t = agentState.text || ""
   parts.push(t.indexOf("працює") === 0 ? "керування через станцію працює" : "керування через станцію: " + t)
   parts.push("якщо зв’язок зник — " + (cameraAgent.failsafe === "hold" ? "тримати " + holdText + " с" : "без сигналу"))
  }
  return mark + parts.join(" · ")
 }
 property bool channelsOpen: false
 function posText(p) { return p === 0 ? "вниз" : (p === 1 ? "посередині" : "вгору") }

 // A stick's position −1…1 from its channel (1000…2000).
 function stick(name) {
  var i = sticks[name]
  if (i === undefined || i >= ch.length) return 0
  return Math.max(-1, Math.min(1, (ch[i] - 1500) / 500))
 }

 Component.onCompleted: { controllerRuntime.activate(); controllerActions.setWatching(true) }
 Component.onDestruction: { controllerRuntime.deactivate(); controllerActions.setWatching(false); if (controllerActions.learning) controllerActions.cancelLearning() }


 component StickBox: Item {
  property real sx: 0
  property real sy: 0
  property string label: ""
  implicitWidth: 120; implicitHeight: 142
  Rectangle {
   id: pad
   width: 120; height: 120; radius: 10
   color: theme.surface2; border.color: root.line
   Rectangle { anchors.centerIn: parent; width: 1; height: parent.height - 16; color: root.line }
   Rectangle { anchors.centerIn: parent; height: 1; width: parent.width - 16; color: root.line }
   Rectangle {
    width: 16; height: 16; radius: 8; color: root.blue
    x: (pad.width - width) / 2 + sx * (pad.width - width - 12) / 2
    y: (pad.height - height) / 2 - sy * (pad.height - height - 12) / 2
   }
  }
  Text { anchors.top: pad.bottom; anchors.topMargin: 4; anchors.horizontalCenter: pad.horizontalCenter; text: label; color: root.sub; font.pixelSize: 13 }
 }

 // A small number with its caption.
 component Figure: ColumnLayout {
  property string value: ""
  property string caption: ""
  spacing: 0
  Text { text: value; color: root.fg; font.pixelSize: 20; font.bold: true; font.features: { "tnum": 1 } }
  Text { text: caption; color: root.sub; font.pixelSize: 12 }
 }

 // The switch's position: three dots (low / middle / high) or two (low / high).
 component PosDots: Row {
  property int pos: 0
  property bool three: false
  spacing: 5
  Repeater {
   model: three ? 3 : 2
   Rectangle {
    required property int index
    readonly property int at: three ? index : index * 2
    width: 12; height: 12; radius: 6
    color: pos === at ? root.blue : "transparent"
    border.color: pos === at ? root.blue : root.sub
   }
  }
 }

 component Hint: Text {
  property alias tip: tipHint.text
  text: "?"; color: root.sub; font.pixelSize: 14; font.bold: true
  HoverHint { id: tipHint }
 }

 ColumnLayout {
  objectName: "controllerContent"
  anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom
  width: root.contentWidth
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
   contentWidth: width - theme.scrollGutter

   ColumnLayout {
    width: scroll.width - theme.scrollGutter // scroll.width, never availableWidth: the bar showing must not change the width (a wrap → height → bar loop hung 2.1.26)
    spacing: 12

    // 1. The verdict (owner 2026-12-15): one line; when something is wrong — what to do.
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
       text: root.verdict
       color: root.fg; font.pixelSize: 15; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Text {
       objectName: "controllerSummary"
       visible: root.via === "joystick" && text !== ""
       text: (controllerRuntime.controllerName ? controllerRuntime.controllerName + ". " : "") + controllerRuntime.summary
       color: root.sub; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 13
      }
     }
    }

    // 2. The numbers: only what is really known.
    RowLayout {
     objectName: "controllerNumbers"
     visible: root.ch.length > 0
     Layout.fillWidth: true
     spacing: 28
     Figure { objectName: "controllerHz"; visible: controllerActions.updateHz > 0; value: controllerActions.updateHz + " Гц"; caption: "оновлення каналів" }
     Figure {
      objectName: "controllerLatency"
      visible: root.agentLink.on === true && root.agentLink.ageMs !== null && root.agentLink.ageMs !== undefined
      value: Math.round(root.agentLink.ageMs || 0) + " мс"; caption: "затримка до дрона"
     }
     Figure { objectName: "controllerChannelCount"; value: String(root.ch.length); caption: "каналів видно" }
     Item { Layout.fillWidth: true }
    }

    // 3. The sticks, side by side (mode 2: throttle and yaw on the left).
    RowLayout {
     objectName: "controllerSticks"
     visible: root.ch.length > 0 && !controllerRuntime.wizardActive
     Layout.fillWidth: true
     spacing: 24
     Item { Layout.fillWidth: true }
     StickBox { label: "газ · рискання"; sx: root.stick("рискання"); sy: root.stick("газ") }
     StickBox { label: "тангаж · крен"; sx: root.stick("крен"); sy: root.stick("тангаж") }
     Item { Layout.fillWidth: true }
    }

    // The stick setup wizard (a radio as a joystick only).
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
        Text { anchors.centerIn: parent; text: "К" + (index + 1) + ": " + Math.round(modelData); color: root.sub; font.pixelSize: 13 }
       }
      }
     }
     RowLayout {
      spacing: 8
      Button {
       text: controllerRuntime.wizardStep === "sweep" ? "Готово" : "Далі"
       highlighted: true
       onClicked: controllerRuntime.nextStep()
      }
      Button { text: "Скасувати"; flat: true; onClicked: controllerRuntime.cancelWizard() }
     }
    }
    Text {
     objectName: "stepError"
     visible: controllerRuntime.stepError !== ""
     text: controllerRuntime.stepError
     color: root.amber; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 14
    }

    // 4. The drone's controls over IP, compact: the state and what happens when the link is gone, one row.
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
       spacing: 6
       Text { text: "Керування через станцію"; color: root.fg; font.bold: true; font.pixelSize: 16 }
       Hint {
        objectName: "agentHelp"
        tip: "Канали пульта йдуть через станцію й камеру в польотник — як з приймача. Вмикається само, щойно пульт (наш скрипт), камера й польотник на місці, а дрон точно на землі; якщо польотник чує свій приймач — не вмикається. Зв’язок зник на 0,5 с — спрацьовує вибране тут: «Без сигналу» — failsafe самого польотника, як при втраті приймача; «Тримати» — коротка втрата не смикає дрон, довша — failsafe польотника."
       }
      }
      RowLayout {
       objectName: "agentDetails"
       Layout.fillWidth: true
       spacing: 6
       Rectangle {
        Layout.fillWidth: true
        Layout.minimumWidth: 100
        implicitHeight: Math.max(32, chipText.implicitHeight + 10)
        radius: 6; color: "transparent"
        border.color: stateColor
        readonly property color stateColor: {
         var l = root.agentState.level
         return l === "ok" ? root.green : (l === "bad" ? root.red : (l === "warn" ? root.amber : root.line))
        }
        Text {
         id: chipText
         objectName: "agentState"
         anchors.fill: parent; anchors.margins: 5
         text: root.agentState.text || "—"
         color: parent.stateColor === root.line ? root.sub : parent.stateColor
         font.pixelSize: 14; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
         verticalAlignment: Text.AlignVCenter
         HoverHint { text: parent.text }
        }
       }
       Button {
        objectName: "agentFailsafe_stop"
        text: "Без сигналу (рекомендовано)"
        checkable: true
        checked: root.hasAgent && cameraAgent.failsafe === "stop"
        highlighted: checked
        onClicked: cameraAgent.setFailsafe("stop")
       }
       Button {
        objectName: "agentFailsafe_hold"
        text: "Тримати"
        checkable: true
        checked: root.hasAgent && cameraAgent.failsafe === "hold"
        highlighted: checked
        onClicked: cameraAgent.setFailsafe("hold")
       }
       TextField {
        id: holdField
        objectName: "agentHoldField"
        visible: root.hasAgent && cameraAgent.failsafe === "hold"
        text: root.holdText
        implicitWidth: 52
        horizontalAlignment: TextInput.AlignHCenter
        inputMethodHints: Qt.ImhFormattedNumbersOnly
        validator: RegularExpressionValidator { regularExpression: /^[0-9]{0,2}([.,][0-9])?$/ }
        onEditingFinished: { cameraAgent.setHoldSeconds(text); text = Qt.binding(function() { return root.holdText }) }
        HoverHint { text: "Скільки секунд (після 0,5 с очікування) камера шле польотнику останні положення стіків, далі — failsafe польотника. Від " + root.secondsText(cameraAgent.holdMin) + " до " + root.secondsText(cameraAgent.holdMax) + " с; радимо " + root.secondsText(cameraAgent.holdDefault) + " с." }
       }
       Text { visible: holdField.visible; text: "с"; color: root.fg; font.pixelSize: 14 }
      }
      // Messages: a refusal must be seen.
      Text { objectName: "agentMessage"; visible: text !== ""; text: root.hasAgent ? cameraAgent.message : ""; color: root.amber; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     }
    }

    // 5. What the switches do in flight, as a table: action · channel · position now · change / remove.
    RowLayout {
     Layout.topMargin: 4
     spacing: 6
     Text { text: "Тумблери пульта"; color: root.fg; font.pixelSize: 16; font.bold: true }
     Hint {
      objectName: "controllerFcSwitches"
      tip: "«Призначити» — і перемкніть потрібний тумблер (чекає, поки ви його перемкнете). Діє лише в польоті. Стіки станція не дасть. " + root.fcText + " Станція читає налаштування польотника сама (Betaflight / INAV: «Modes»; ArduPilot: FLTMODE_CH і RCn_OPTION). Тумблер ARM чи режимів разом з дією станції армив би дрон чи міняв режим."
      color: controllerActions.fcKnown ? root.sub : root.amber
     }
     Text {
      visible: !controllerActions.fcKnown || root.fcBlocked !== ""
      text: !controllerActions.fcKnown ? "польотник ще не назвав свої ARM і режими" : root.fcBlocked + " — не беремо"
      color: controllerActions.fcKnown ? root.sub : root.amber; font.pixelSize: 13
      elide: Text.ElideRight; Layout.fillWidth: true
     }
     Item { Layout.fillWidth: true }
    }
    ColumnLayout {
     objectName: "controllerTable"
     Layout.fillWidth: true
     spacing: 4
     Repeater {
      model: controllerActions.actions
      Rectangle {
       id: row
       required property var modelData
       readonly property string key: modelData.key
       readonly property var clash: {
        var list = controllerActions.conflicts
        for (var i = 0; i < list.length; i++) if (list[i].channel === modelData.channel) return list[i]
        return null
       }
       readonly property bool offered: (controllerActions.offer.key || "") === key
       objectName: key === "swap" ? "swapSwitchSection" : "controllerAction_" + key
       Layout.fillWidth: true
       implicitHeight: rowColumn.implicitHeight + 10
       radius: 6
       color: theme.surface2
       border.color: modelData.learning ? root.blue : ((clash || offered) ? root.amber : theme.line)
       ColumnLayout {
        id: rowColumn
        anchors.fill: parent
        anchors.leftMargin: 10; anchors.rightMargin: 6; anchors.topMargin: 5; anchors.bottomMargin: 5
        spacing: 4
        RowLayout {
         Layout.fillWidth: true
         spacing: 8
         Text {
          text: modelData.name; color: root.fg; font.bold: true; font.pixelSize: 14
          elide: Text.ElideRight; Layout.fillWidth: true
          Layout.minimumWidth: 110
          HoverHint { text: modelData.hint + (modelData.assigned && modelData.fc ? ". Польотник на цьому каналі: " + modelData.fc : "") + (key === "ircut" ? ". Перемкнути вручну — у ⚙ камери." : "") }
         }
         Text {
          objectName: key === "swap" ? "swapChannel" : "controllerActionChannel_" + key
          text: modelData.learning ? (key === "swap" ? controllerActions.swapText : modelData.text)
              : (modelData.assigned ? "К" + (modelData.channel + 1) : "—")
          color: modelData.learning ? root.blue : (modelData.assigned ? root.fg : root.sub); font.pixelSize: 14
          horizontalAlignment: modelData.learning ? Text.AlignLeft : Text.AlignHCenter; wrapMode: Text.WordWrap
          Layout.preferredWidth: modelData.learning ? 230 : 38
         }
         RowLayout {
          visible: modelData.assigned && !modelData.learning
          spacing: 6
          PosDots {
           visible: key !== "zoom" && key !== "zoneZoom"
           pos: controllerActions.livePos[key] === undefined ? 0 : controllerActions.livePos[key]
           three: key === "preset" || key === "target"
          }
          Text {
           objectName: "controllerActionPos_" + key
           visible: text !== ""
           text: modelData.assigned ? (root.live[key] || "") : ""
           color: root.blue; font.pixelSize: 13; font.features: { "tnum": 1 }
           elide: Text.ElideRight; Layout.preferredWidth: 128
          }
         }
         Button {
          objectName: key === "swap" ? "assignSwap" : "controllerAssign_" + key
          text: modelData.learning ? "Скасувати" : (modelData.assigned ? "Змінити" : "Призначити")
          flat: true; font.pixelSize: 13; implicitHeight: 30; topPadding: 2; bottomPadding: 2
          // Without a radio there is nothing to flip: assigning waits for it (audit 2026-12-04).
          enabled: modelData.learning || (!controllerActions.learning && controllerActions.via !== "")
          onClicked: modelData.learning ? controllerActions.cancelLearning() : controllerActions.learn(key)
         }
         Button {
          objectName: key === "swap" ? "clearSwap" : "controllerClear_" + key
          text: "✕"; flat: true; font.pixelSize: 13; implicitHeight: 30; implicitWidth: 30; topPadding: 2; bottomPadding: 2
          visible: modelData.assigned && !modelData.learning
          onClicked: controllerActions.clear(key)
          HoverHint { text: "Прибрати тумблер з цієї дії." }
         }
        }
        // One switch on two actions: said in the row, the fix on the first of them.
        RowLayout {
         objectName: row.clash && row.clash.keys[0] === key ? "controllerConflict_" + row.clash.channel : "controllerConflictNote_" + key
         visible: row.clash !== null && !modelData.learning
         Layout.fillWidth: true
         spacing: 8
         Text {
          text: row.clash ? "⚠ Тумблер на двох діях: «" + row.clash.names.join("», «") + "»" : ""
          color: root.amber; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
         }
         Button {
          objectName: row.clash ? "controllerFixConflict_" + row.clash.channel : "controllerFixConflictNone_" + key
          visible: row.clash !== null && row.clash.keys[0] === key
          text: row.clash ? "Залишити лише «" + row.clash.names[0] + "»" : ""
          font.pixelSize: 13
          onClicked: controllerActions.fixConflict(row.clash.channel)
         }
        }
        // «Призначити» met a switch another action has: move it here in one click.
        RowLayout {
         objectName: row.offered ? "controllerOffer" : "controllerOfferNone_" + key
         visible: row.offered
         Layout.fillWidth: true
         spacing: 8
         Text {
          text: row.offered ? "Тумблер К" + (controllerActions.offer.channel + 1) + " уже керує «" + controllerActions.offer.other + "». Віддати його сюди?" : ""
          color: root.amber; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
         }
         Button { objectName: row.offered ? "controllerOfferYes" : "controllerOfferYesNone_" + key; text: "Так, перенести"; highlighted: true; font.pixelSize: 13; onClicked: controllerActions.acceptOffer() }
         Button { text: "Ні"; flat: true; font.pixelSize: 13; onClicked: controllerActions.declineOffer() }
        }
       }
      }
     }
    }
    Text { objectName: "swapMessage"; visible: text !== ""; text: controllerActions.message; color: root.amber; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 14 }

    // 6. The channels, folded: those that do something; all of them one more click away.
    Button {
     objectName: "controllerChannelsToggle"
     visible: root.ch.length > 0
     flat: true; font.pixelSize: 16; font.bold: true
     text: "Канали пульта " + (root.channelsOpen ? "▾" : "▸")
     onClicked: root.channelsOpen = !root.channelsOpen
    }
    GridLayout {
     objectName: "controllerChannels"
     visible: root.channelsOpen && root.ch.length > 0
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
       Layout.preferredWidth: 1
       spacing: 6
       Text { text: "К" + (index + 1); color: root.fg; font.pixelSize: 13; font.bold: true; Layout.preferredWidth: 30 }
       Rectangle {
        Layout.fillWidth: true; height: 16; radius: 3; color: theme.surface2; border.color: root.line
        Rectangle {
         height: parent.height - 4; y: 2; x: 2; radius: 2
         width: Math.max(2, (parent.width - 4) * Math.max(0, Math.min(1, (root.ch[index] - 1000) / 1000)))
         color: parent.parent.fcOwn ? root.amber : (root.roles[index] ? root.blue : root.sub)
        }
        Text { anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter; text: root.ch[index]; color: root.fg; font.pixelSize: 11; font.features: { "tnum": 1 } }
       }
       Text { text: root.roles[index] || ""; color: parent.fcOwn ? root.amber : root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.preferredWidth: 96 }
      }
     }
    }
    Button {
     objectName: "controllerAllChannels"
     visible: root.channelsOpen && root.ch.length > 0 && root.anyRole
     flat: true; font.pixelSize: 13
     text: (root.allChannels ? "Лише ті, що щось роблять ▴" : "Усі канали (" + root.ch.length + ") ▸")
     onClicked: root.allChannels = !root.allChannels
     HoverHint { text: "Звичайно видно стіки, тумблери польотника й канали призначених тумблерів; тут — усі канали, як їх видає пульт." }
    }
   }
  }

  // 7. The buttons at the bottom. The stick setup is only for a radio as a joystick (through our script the sticks
  // are the radio's usual AETR, or it tells them itself).
  Flow {
   objectName: "controllerBottomRow"
   Layout.fillWidth: true
   spacing: 8
   Button {
    objectName: "configureController"
    visible: (root.via === "joystick" || controllerRuntime.wizardActive) && (controllerRuntime.canConfigure || controllerRuntime.canForget)
    enabled: !controllerRuntime.wizardActive
    text: controllerRuntime.restored ? "Налаштувати стіки заново" : "Налаштувати стіки"
    highlighted: !controllerRuntime.restored
    onClicked: controllerRuntime.startWizard()
   }
   Button {
    objectName: "controllerInstructions"
    text: "Як поставити скрипт"
    flat: true
    onClicked: root.instructionsRequested()
   }
   Button {
    objectName: "controllerForget"
    visible: controllerRuntime.canForget
    text: "Забути налаштування"
    flat: true
    onClicked: controllerRuntime.forgetProfile()
   }
  }
 }
}
