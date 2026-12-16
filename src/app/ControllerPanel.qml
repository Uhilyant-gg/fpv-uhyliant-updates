import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Пульт» in the approved design (owner 2026-12-15, docs/design/windows-concept/1-windows-compact.html): the header with the
// radio's name, the verdict, six numbers, the age of the commands at the drone over 15 minutes, the two sticks live,
// the switch rows (capture, zone, zoom, the flight controller's mode, what happens when the link is gone) and
// «› Усі канали · Налаштувати стіки» folded: the other switches, every channel, the stick setup and the instructions.
// A switch is assigned by flipping it (a row's click unfolds «Призначити»); a stick channel is refused.
// The channels are read only while this panel exists (setWatching), the age history comes from controllerActions.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 // Inside «Налаштування станції» the hub has the one «Закрити».
 property bool inHub: false
 signal instructionsRequested()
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
 // The ARM / modes of the flight controller, for the hint beside the switches.
 readonly property string fcText: !controllerActions.fcKnown ? "Польотник ще не сказав, які тумблери в нього ARM і режими: не беріть їх для станції."
     : root.fcBlocked === "" ? "Польотник: тумблерів ARM і режимів на каналах пульта не знайдено."
     : "Польотник: " + root.fcBlocked + " — ці тумблери станція не бере."
 readonly property var agentLink: hasAgent ? (cameraAgent.link || ({})) : ({})
 readonly property var agentState: hasAgent ? (cameraAgent.state || ({})) : ({})
 // The one line on top (controller_actions.status_line).
 readonly property var status: (root.ch, controllerActions.conflicts, controllerActions.sticksKnown,
  controllerActions.statusLine({present: hasAgent, state: hasAgent ? cameraAgent.state : ({})}))
 readonly property string radioName: controllerRuntime.controllerName || ""
 readonly property string level: status.level || "bad"
 // «Пульт готовий / скрипт стоїть · керування через станцію»; when something is wrong — what it is and what to do.
 readonly property string verdictTitle: {
  if (via === "") return "Пульт не видно"
  if (level === "ok") return "Пульт готовий"
  return level === "warn" ? "Пульт: потрібна увага" : "Проблема з пультом"
 }
 readonly property string verdictLine: {
  if (via === "") return status.problem || ""
  if (level !== "ok") return status.problem || ""
  var parts = [via === "script" ? "Скрипт стоїть" : "Як джойстик"]
  if (hasAgent) {
   var t = agentState.text || ""
   parts.push(t.indexOf("працює") === 0 ? "керування через станцію" : "керування через станцію: " + t)
  }
  return parts.join(" · ")
 }
 property bool channelsOpen: false
 // The sheet is as tall as its content (the sheet adds its own margins).
 readonly property real fitHeight: header.height + 8 + content.implicitHeight

 // A stick's position −1…1 from its channel (1000…2000).
 function stick(name) {
  var i = sticks[name]
  if (i === undefined || i >= ch.length) return 0
  return Math.max(-1, Math.min(1, (ch[i] - 1500) / 500))
 }
 function actionOf(key) {
  var list = controllerActions.actions || []
  for (var i = 0; i < list.length; i++) if (list[i].key === key) return list[i]
  return ({})
 }
 // A switch's position dots: three (low / middle / high) or two (low / high).
 function dotsFor(key, three) {
  var p = controllerActions.livePos[key]
  if (p === undefined) return []
  if (three) return [p === 0 ? "ok" : "off", p === 1 ? "ok" : "off", p === 2 ? "ok" : "off"]
  return [p === 0 ? "ok" : "off", p === 2 ? "ok" : "off"]
 }
 readonly property var fcMode: {
  var list = controllerActions.fcSwitches || []
  for (var i = 0; i < list.length; i++) if (list[i].kind === "mode") return list[i]
  return null
 }
 readonly property string armText: controllerActions.armState === "armed" ? "увімк." : (controllerActions.armState === "disarmed" ? "вимк." : "—")
 readonly property bool ageKnown: hasAgent && agentLink.on === true && agentLink.ageMs !== null && agentLink.ageMs !== undefined
 readonly property var ageHist: controllerActions.ageHistory || ({})

 Component.onCompleted: { controllerRuntime.activate(); controllerActions.setWatching(true) }
 Component.onDestruction: { controllerRuntime.deactivate(); controllerActions.setWatching(false); if (controllerActions.learning) controllerActions.cancelLearning() }
 onViaChanged: if (via === "joystick") more.open = true
 // The age of the commands at the drone: one reading a second while the window is open (cheap; the history lives in Python).
 // The commands' age history is noted once a second by Main.qml all the time (not only while this window is open).

 // A live stick square of the mockup: 64 px, the cross, the blue dot.
 component StickSquare: Item {
  property real sx: 0
  property real sy: 0
  implicitWidth: 64; implicitHeight: 64
  Rectangle {
   anchors.fill: parent; radius: 8; color: "transparent"; border.color: theme.winBorderStrong
   Rectangle { anchors.centerIn: parent; width: 1; height: parent.height - 8; color: theme.winBorder }
   Rectangle { anchors.centerIn: parent; height: 1; width: parent.width - 8; color: theme.winBorder }
   Rectangle {
    width: 10; height: 10; radius: 5; color: theme.winAccentFill
    x: (parent.width - width) / 2 + sx * (parent.width - width - 8) / 2
    y: (parent.height - height) / 2 - sy * (parent.height - height - 8) / 2
   }
  }
 }
 component Note: Text {
  color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
 }
 component Warn: Text {
  color: theme.winWarnText; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
 }

 // One action of the station on a switch: «Захват цілі · К9 ● ● ●»; a click unfolds the assigning.
 component ActionRow: ListRow {
  id: ar
  property string key: ""
  property bool three: false
  property bool showPos: true
  readonly property var info: root.actionOf(key)
  readonly property bool assigned: info.assigned === true
  readonly property bool learning: info.learning === true
  readonly property var clash: {
   var list = controllerActions.conflicts
   for (var i = 0; i < list.length; i++) if (list[i].channel === info.channel) return list[i]
   return null
  }
  readonly property bool offered: (controllerActions.offer.key || "") === key
  readonly property bool needs: learning || clash !== null || offered
  readonly property string posText: assigned ? (root.live[key] || "") : ""
  objectName: key === "swap" ? "swapSwitchSection" : "controllerAction_" + key
  valueName: key === "swap" ? "swapChannel" : "controllerActionChannel_" + key
  name: info.name || ""
  value: learning ? "слухаю…" : (assigned ? "К" + (info.channel + 1) + (showPos && (key === "zoom" || key === "zoneZoom") && posText !== "" ? " · ×" + posText.replace("×", "").replace(",0", "") : "") : "—")
  dots: assigned && showPos && key !== "zoom" && key !== "zoneZoom" ? root.dotsFor(key, three) : []
  hint: (info.hint || "") + (assigned && info.fc ? ". Польотник на цьому каналі: " + info.fc : "")
  showChevron: expanded
  onNeedsChanged: if (needs) expanded = true
  Component.onCompleted: if (needs) expanded = true
  Note {
   objectName: "controllerActionPos_" + ar.key
   visible: text !== ""
   text: ar.learning ? (ar.key === "swap" ? controllerActions.swapText : (ar.info.text || "")) : ar.posText
   color: ar.learning ? theme.winAccentText : theme.winText2
  }
  Flow {
   Layout.fillWidth: true
   spacing: 6
   WindowButton {
    objectName: ar.key === "swap" ? "assignSwap" : "controllerAssign_" + ar.key
    primary: !ar.assigned && !ar.learning
    text: ar.learning ? "Скасувати" : (ar.assigned ? "Змінити" : "Призначити")
    // Without a radio there is nothing to flip: assigning waits for it (audit 2026-12-04).
    enabled: ar.learning || (!controllerActions.learning && controllerActions.via !== "")
    onClicked: ar.learning ? controllerActions.cancelLearning() : controllerActions.learn(ar.key)
   }
   WindowButton {
    objectName: ar.key === "swap" ? "clearSwap" : "controllerClear_" + ar.key
    visible: ar.assigned && !ar.learning
    text: "Прибрати"
    hint: "Прибрати тумблер з цієї дії."
    onClicked: controllerActions.clear(ar.key)
   }
  }
  // One switch on two actions: said in the row, the fix on the first of them.
  Warn {
   objectName: ar.clash && ar.clash.keys[0] === ar.key ? "controllerConflict_" + ar.clash.channel : "controllerConflictNote_" + ar.key
   visible: ar.clash !== null && !ar.learning
   text: ar.clash ? "Тумблер на двох діях: «" + ar.clash.names.join("», «") + "»" : ""
  }
  WindowButton {
   objectName: ar.clash ? "controllerFixConflict_" + ar.clash.channel : "controllerFixConflictNone_" + ar.key
   visible: ar.clash !== null && ar.clash.keys[0] === ar.key && !ar.learning
   text: ar.clash ? "Залишити лише «" + ar.clash.names[0] + "»" : ""
   onClicked: controllerActions.fixConflict(ar.clash.channel)
  }
  // «Призначити» met a switch another action has: move it here in one click.
  Warn {
   objectName: ar.offered ? "controllerOffer" : "controllerOfferNone_" + ar.key
   visible: ar.offered
   text: ar.offered ? "Тумблер К" + (controllerActions.offer.channel + 1) + " уже керує «" + controllerActions.offer.other + "». Віддати його сюди?" : ""
  }
  Flow {
   visible: ar.offered
   Layout.fillWidth: true
   spacing: 6
   WindowButton { objectName: ar.offered ? "controllerOfferYes" : "controllerOfferYesNone_" + ar.key; primary: true; text: "Так, перенести"; onClicked: controllerActions.acceptOffer() }
   WindowButton { text: "Ні"; onClicked: controllerActions.declineOffer() }
  }
 }

 WindowHeader {
  id: header
  objectName: "controllerHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  icon: "device-gamepad-2"
  title: "Пульт"
  titleName: "controllerTitle"
  subtitle: root.radioName
  closable: !root.inHub
  closeName: "closeController"
  onCloseRequested: root.closeRequested()
 }

 ScrollView {
  id: scroll
  objectName: "controllerScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 8
  contentWidth: width - theme.scrollGutter
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
  ColumnLayout {
   id: content
   width: scroll.width - theme.scrollGutter // scroll.width, never availableWidth: the bar showing must not change the width (a wrap → height → bar loop hung 2.1.26)
   spacing: 8

   // 1. The verdict (owner 2026-12-15): one line; when something is wrong — what to do.
   VerdictCard {
    objectName: "controllerStatusCard"
    level: root.level
    title: root.verdictTitle
    text: root.verdictLine
    titleName: "controllerStatusLine"
    textName: "controllerStatusText"
    Text {
     objectName: "controllerSummary"
     visible: root.via === "joystick" && text !== ""
     text: (controllerRuntime.controllerName ? controllerRuntime.controllerName + ". " : "") + controllerRuntime.summary
     color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }

   // 2. The numbers: only what is really known, «—» for the rest.
   MetricTiles {
    objectName: "controllerNumbers"
    cols: 3
    items: [
     {obj: "controllerChannelCount", valueObj: "controllerChannelCountValue", label: "Канали", value: root.ch.length > 0 ? String(root.ch.length) : "—", unit: ""},
     {obj: "controllerHz", label: "Оновлення", value: controllerActions.updateHz > 0 ? String(controllerActions.updateHz) : "—", unit: "Гц"},
     {obj: "controllerLatency", label: "До дрона", value: root.ageKnown ? String(Math.round(root.agentLink.ageMs)) : "—", unit: "мс",
      level: root.ageKnown && root.agentLink.ageMs >= 250 ? "bad" : "",
      hint: "Скільки мілісекунд тому дрон отримав останню команду пульта."},
     {obj: "controllerLoss", label: "Втрачено",
      value: root.hasAgent && root.agentLink.lossPct !== null && root.agentLink.lossPct !== undefined ? theme.winNum(root.agentLink.lossPct, 1) : "—", unit: "%",
      hint: "Кадри керування, що не дійшли до камери, за останні відповіді."},
     {obj: "controllerFailsafe", label: "Failsafe", value: root.hasAgent ? String(controllerActions.failsafeCount) : "—", unit: "разів",
      level: controllerActions.failsafeCount > 0 ? "bad" : "", hint: "Скільки разів дрон ішов у failsafe, поки станція працює."},
     {obj: "controllerArm", label: "ARM", value: root.armText, unit: ""}]
   }
   UnifiedChart {
    objectName: "controllerAgeChart"
    visible: root.hasAgent
    title: "Вік команд пульта на дроні"
    unit: "мс"
    values: root.ageHist.values || []
    lost: root.ageHist.lost || []
    capacity: root.ageHist.span && root.ageHist.step ? root.ageHist.span / root.ageHist.step : 180
    threshold: 100
    low: 0
   }

   // 3. The sticks, side by side (mode 2: throttle and yaw on the left).
   RowLayout {
    objectName: "controllerSticks"
    visible: root.ch.length > 0 && !controllerRuntime.wizardActive
    Layout.fillWidth: true
    spacing: 12
    Item { Layout.fillWidth: true }
    StickSquare { sx: root.stick("рискання"); sy: root.stick("газ") }
    StickSquare { sx: root.stick("крен"); sy: root.stick("тангаж") }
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
     color: theme.winText; font.family: theme.font; font.pixelSize: 15; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Flow {
     Layout.fillWidth: true
     spacing: 5
     Repeater {
      model: controllerRuntime.channels
      Rectangle {
       required property var modelData
       required property int index
       width: 76; height: 26; radius: 8; color: theme.winTile
       Text { anchors.centerIn: parent; text: "К" + (index + 1) + ": " + Math.round(modelData); color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
      }
     }
    }
    Flow {
     spacing: 6
     WindowButton { primary: true; text: controllerRuntime.wizardStep === "sweep" ? "Готово" : "Далі"; onClicked: controllerRuntime.nextStep() }
     WindowButton { text: "Скасувати"; onClicked: controllerRuntime.cancelWizard() }
    }
   }
   Warn { objectName: "stepError"; visible: controllerRuntime.stepError !== ""; text: controllerRuntime.stepError }

   // 4. What the switches do in flight: capture, zone, zoom, the controller's mode, what happens when the link is gone.
   FoldSection {
    objectName: "controllerTable"
    framed: true
    foldable: false
    showTitle: false
    bodySpacing: 0
    ActionRow { key: "target"; three: true; topLine: false }
    ActionRow { key: "zone" }
    ActionRow { key: "zoom" }
    ListRow {
     objectName: "controllerFcMode"
     name: "Режим польотника"
     value: root.fcMode ? "К" + (root.fcMode.channel + 1) + " · " + root.fcMode.name : "—"
     hint: root.fcText
    }
    ListRow {
     id: failRow
     objectName: "controllerFailsafeRow"
     name: "Якщо зв’язок зник"
     value: !root.hasAgent ? "—" : (cameraAgent.failsafe === "hold" ? "Тримати " + root.holdText + " с" : "Без сигналу")
     hint: "Канали пульта йдуть через станцію й камеру в польотник — як з приймача. Зв’язок зник на 0,5 с — спрацьовує вибране тут: «Без сигналу» — failsafe самого польотника, як при втраті приймача; «Тримати» — коротка втрата не смикає дрон, довша — failsafe польотника."
     visible: root.hasAgent
     showChevron: expanded
     Note {
      objectName: "agentState"
      text: root.agentState.text || "—"
      color: root.agentState.level === "ok" ? theme.winOkText : (root.agentState.level === "bad" ? theme.winBadText : (root.agentState.level === "warn" ? theme.winWarnText : theme.winText2))
     }
     RowLayout {
      objectName: "agentDetails"
      Layout.fillWidth: true
      spacing: 6
      WindowButton {
       objectName: "agentFailsafe_stop"
       property bool checked: root.hasAgent && cameraAgent.failsafe === "stop"
       primary: checked
       text: "Без сигналу (рекомендовано)"
       onClicked: cameraAgent.setFailsafe("stop")
      }
      WindowButton {
       objectName: "agentFailsafe_hold"
       property bool checked: root.hasAgent && cameraAgent.failsafe === "hold"
       primary: checked
       text: "Тримати"
       onClicked: cameraAgent.setFailsafe("hold")
      }
      TextField {
       id: holdField
       objectName: "agentHoldField"
       visible: root.hasAgent && cameraAgent.failsafe === "hold"
       text: root.holdText
       implicitWidth: 46; implicitHeight: 32
       font.family: theme.font; font.pixelSize: 13
       color: theme.winText
       horizontalAlignment: TextInput.AlignHCenter
       inputMethodHints: Qt.ImhFormattedNumbersOnly
       validator: RegularExpressionValidator { regularExpression: /^[0-9]{0,2}([.,][0-9])?$/ }
       background: Rectangle { radius: 8; color: "transparent"; border.color: theme.winBorderStrong }
       onEditingFinished: { cameraAgent.setHoldSeconds(text); text = Qt.binding(function() { return root.holdText }) }
       HoverHint { text: "Скільки секунд (після 0,5 с очікування) камера шле польотнику останні положення стіків, далі — failsafe польотника. Від " + root.secondsText(cameraAgent.holdMin) + " до " + root.secondsText(cameraAgent.holdMax) + " с; радимо " + root.secondsText(cameraAgent.holdDefault) + " с." }
      }
      Text { visible: holdField.visible; text: "с"; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
      Item { Layout.fillWidth: true }
     }
     // Messages: a refusal must be seen.
     Warn { objectName: "agentMessage"; visible: text !== ""; text: root.hasAgent ? cameraAgent.message : "" }
    }
   }
   Warn { objectName: "swapMessage"; visible: text !== ""; text: controllerActions.message }

   // 5. Everything else, folded: the other switches, every channel, the stick setup, the instructions.
   FoldSection {
    id: more
    objectName: "controllerMore"
    framed: true
    title: "Усі канали · Налаштувати стіки"
    headerName: "controllerChannelsToggle"
    onOpenChanged: root.channelsOpen = open
    ColumnLayout {
     Layout.fillWidth: true
     spacing: 0
     ActionRow { key: "swap" }
     ActionRow { key: "pip" }
     ActionRow { key: "ircut" }
     ActionRow { key: "preset"; three: true }
     ActionRow { key: "rec" }
     ActionRow { key: "zoneZoom" }
    }
    Note {
     objectName: "controllerFcSwitches"
     text: root.fcText + " Станція читає налаштування польотника сама (Betaflight / INAV: «Modes»; ArduPilot: FLTMODE_CH і RCn_OPTION)."
     color: controllerActions.fcKnown ? theme.winText2 : theme.winWarnText
    }
    GridLayout {
     objectName: "controllerChannels"
     visible: root.ch.length > 0
     Layout.fillWidth: true
     columns: 2
     columnSpacing: 10
     rowSpacing: 3
     Repeater {
      model: root.ch.length
      RowLayout {
       required property int index
       readonly property bool fcOwn: (root.fcCh[index] || "") !== ""
       visible: root.allChannels || !root.anyRole || (root.roles[index] || "") !== ""
       Layout.fillWidth: true
       Layout.preferredWidth: 1
       spacing: 5
       Text { text: "К" + (index + 1); color: theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.preferredWidth: 24 }
       Rectangle {
        Layout.fillWidth: true; height: 14; radius: 3; color: theme.winTile
        Rectangle {
         height: parent.height - 4; y: 2; x: 2; radius: 2
         width: Math.max(2, (parent.width - 4) * Math.max(0, Math.min(1, (root.ch[index] - 1000) / 1000)))
         color: parent.parent.fcOwn ? theme.winWarnFill : (root.roles[index] ? theme.winAccentFill : theme.winMuted)
        }
        Text { anchors.right: parent.right; anchors.rightMargin: 3; anchors.verticalCenter: parent.verticalCenter; text: root.ch[index]; color: theme.winText; font.family: theme.font; font.pixelSize: 12 }
       }
       Text { text: root.roles[index] || ""; color: parent.fcOwn ? theme.winWarnText : theme.winText2; font.family: theme.font; font.pixelSize: 12; elide: Text.ElideRight; Layout.preferredWidth: 60 }
      }
     }
    }
    Flow {
     objectName: "controllerBottomRow"
     Layout.fillWidth: true
     spacing: 6
     WindowButton {
      objectName: "controllerAllChannels"
      visible: root.ch.length > 0 && root.anyRole
      text: root.allChannels ? "Лише ті, що щось роблять" : "Усі канали (" + root.ch.length + ")"
      hint: "Звичайно видно стіки, тумблери польотника й канали призначених тумблерів; тут — усі канали, як їх видає пульт."
      onClicked: root.allChannels = !root.allChannels
     }
     // The stick setup is only for a radio as a joystick (through our script the sticks are the radio's usual AETR).
     WindowButton {
      objectName: "configureController"
      visible: (root.via === "joystick" || controllerRuntime.wizardActive) && (controllerRuntime.canConfigure || controllerRuntime.canForget)
      enabled: !controllerRuntime.wizardActive
      primary: !controllerRuntime.restored
      text: controllerRuntime.restored ? "Налаштувати стіки заново" : "Налаштувати стіки"
      onClicked: controllerRuntime.startWizard()
     }
     WindowButton { objectName: "controllerInstructions"; text: "Як поставити скрипт"; onClicked: root.instructionsRequested() }
     WindowButton { objectName: "controllerForget"; visible: controllerRuntime.canForget; text: "Забути налаштування"; onClicked: controllerRuntime.forgetProfile() }
    }
   }
  }
 }
}
