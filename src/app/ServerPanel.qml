import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The current server of the account: its group (owner: invitation code, requests, pilots, stations,
// handing the server over; member: the state), and leaving it.
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()
 property string message: ""
 property string nameMessage: ""
 readonly property var cameras: groupServer.cameras || []
 // The window is only as tall as what it shows (owner, 2026-12-10: no empty space).
 readonly property real wantedHeight: header.implicitHeight + 12 + body.implicitHeight
 // Closed by a click outside or Esc (CenterPopup.saveEdits): a typed station name is saved first, like «Зберегти».
 function saveBeforeClose() {
  if (stationField.text === account.stationName) return true
  var ok = account.saveStationName(stationField.text)
  root.nameMessage = ok ? "" : "Не вдалося зберегти назву станції."
  return ok
 }
 // A group being made or joined, or a «…?» question asked: only the explicit buttons.
 readonly property bool closeBlocked: leave.asking || groupServer.leaving || local.asking || invite.asking || ["creating", "joining", "moving"].indexOf(groupServer.status) >= 0

 // The question at the very bottom is read whole, also in a window lower than its content.
 function showBottom() { scroll.contentY = Math.max(0, scroll.contentHeight - scroll.height) }
 // The title and «Закрити» stand still; only the rest scrolls under them (owner 2.1.14).
 RowLayout {
  id: header
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  PlainText { text: "Налаштування сервера"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
  Button { text: "✕"; flat: true; onClicked: root.closeRequested() }
 }
 Flickable {
  id: scroll
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 12
  contentHeight: body.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: scroll.contentHeight > scroll.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
 ColumnLayout {
  id: body
  width: scroll.width - theme.scrollGutter
  spacing: 12
  // The name of this station: the pilots of the group see it in the list of stations.
  ColumnLayout {
   visible: groupServer.role !== ""
   Layout.fillWidth: true
   spacing: 4
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    PlainText { text: "Назва цієї станції"; color: theme.textDim; font.pixelSize: 14 }
    TextField { id: stationField; objectName: "stationName"; text: account.stationName; placeholderText: "Наприклад, Станція 1"; maximumLength: 40; Layout.fillWidth: true; Layout.preferredHeight: theme.target }
    Button {
     objectName: "stationNameSave"
     visible: stationField.text !== account.stationName
     text: "Зберегти"
     Layout.preferredHeight: theme.target
     onClicked: root.nameMessage = account.saveStationName(stationField.text) ? "" : "Не вдалося зберегти назву станції."
    }
   }
   PlainText { text: root.nameMessage || "Її бачать пілоти групи у списку станцій."; color: root.nameMessage ? theme.bad : theme.textFaint; font.pixelSize: 12 }
  }
  // The group server of this account: the owner's controls, or the member's state.
  ColumnLayout {
   objectName: "accountGroup"
   Layout.fillWidth: true
   spacing: 8
   PlainText { text: groupServer.role === "" ? ((account.servers.filter(function(x) { return x.active })[0] || {name: "Сервер"}).name) : "Група «" + (groupServer.serverName || (account.servers.filter(function(x) { return x.active })[0] || {name: ""}).name) + "»"; color: theme.text; font.pixelSize: 16; font.bold: true }
   PlainText {
    visible: groupServer.role === "" && !account.hasServer
    text: "У цього акаунта ще немає сервера. Додайте його у «Сервери»."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   // The local server: making it the group server in place (cameras stay).
   ColumnLayout {
    id: local
    objectName: "localServer"
    visible: groupServer.role === "" && account.hasServer && account.mode === "local"
    Layout.fillWidth: true
    spacing: 8
    property bool asking: false
    property string error: ""
    // The group's network is WireGuard (this PC is its hub): the station sets it up by itself.
    function create() {
     error = groupServer.makeGroup(groupName.text)
     if (error === "") asking = false
    }
    RowLayout {
     visible: !local.asking
     Layout.fillWidth: true
     Button { objectName: "makeGroupStart"; text: "Зробити сервером групи"; enabled: !account.inFlight; Layout.preferredHeight: theme.target; onClicked: { local.error = ""; local.asking = true } }
    }
    GroupReach { objectName: "makeGroupReach"; visible: local.asking; Layout.fillWidth: true }
    RowLayout {
     visible: local.asking
     Layout.fillWidth: true
     TextField { id: groupName; objectName: "makeGroupName"; placeholderText: "Назва групи (необов’язково)"; Layout.fillWidth: true; Layout.preferredHeight: theme.target }
     Button { text: "Скасувати"; flat: true; onClicked: local.asking = false }
     Button {
      objectName: "makeGroupConfirm"
      text: "Створити групу"
      enabled: !account.inFlight
      Layout.preferredHeight: theme.target
      onClicked: local.create()
     }
    }
    PlainText { visible: local.error !== ""; text: local.error; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   }
   // Progress or a problem of the group itself (creating, joining, failed); «працює» is said by the line below.
   RowLayout {
    visible: groupServer.role !== "" && groupServer.status !== "ready" && groupServer.status !== "approved" && groupServer.message !== ""
    Layout.fillWidth: true
    PlainText { text: groupServer.message; color: groupServer.status === "failed" || groupServer.status === "declined" ? theme.bad : theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Button {
     visible: groupServer.status === "failed" || groupServer.status === "declined"
     text: "Спробувати ще"
     onClicked: { if (groupServer.role === "owner") groupServer.retryCreate(""); else groupServer.retryJoin("") }
    }
   }
   // ONE line on top (owner, 2026-12-10): can the drones reach the group over the internet — checked from outside
   // (wireguard_hub.reachability + hub_probe), never a green «працює» next to a red error.
   ColumnLayout {
    id: net
    objectName: "groupNet"
    visible: groupServer.role !== "" && (groupServer.status === "ready" || groupServer.status === "approved")
    Layout.fillWidth: true
    spacing: 6
    readonly property bool hubKnown: typeof wireguardHub !== "undefined" && wireguardHub !== null
    readonly property var reach: hubKnown ? (wireguardHub.reach || ({})) : ({})
    readonly property bool hubDown: !hubKnown || wireguardHub.state !== "ready"
    readonly property bool memberDown: groupServer.role === "member" && groupServer.wireguardState === "bad"
    readonly property string level: hubDown || memberDown ? "bad" : (!reach.state ? "checking" : (reach.ok === true ? "ok" : "warn"))
    readonly property var steps: groupServer.role === "owner" ? (reach.steps || []) : []
    property bool howOpen: false
    PlainText {
     objectName: "groupNetStatus"
     text: net.level === "bad" ? (net.hubDown ? "⚠ Мережа групи не працює: " + (net.hubKnown ? wireguardHub.message : "хаба немає")
                                              : "⚠ Сервер групи не відповідає — перевірте інтернет на обох ПК")
       : net.level === "checking" ? "⏳ Перевіряю, чи дістануться дрони з інтернету…"
       : net.level === "ok" ? "✓ Дрони з’єднуються через інтернет"
       : "⚠ Лише локальна мережа: " + (net.reach.message || "")
     color: net.level === "ok" ? theme.ok : (net.level === "bad" ? theme.bad : (net.level === "warn" ? theme.warn : theme.textDim))
     font.pixelSize: 15; font.bold: net.level !== "checking"; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    PlainText {
     objectName: "groupNetDetail"
     visible: net.level === "ok" && !!net.reach.message
     text: net.reach.message || ""
     color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    // The relay for flights with CGNAT on both ends needs the rendezvous' TURN key (one step of the owner's).
    RowLayout {
     objectName: "groupNetTurn"
     visible: groupServer.role === "owner" && net.hubKnown && wireguardHub.turnKey === "missing"
     Layout.fillWidth: true
     spacing: 8
     PlainText {
      text: "Ретранслятора немає: у довіднику не поставлено ключ TURN. Без нього дрон за сірою адресою (Starlink, SIM) не з’єднається з ПК, який теж за сірою адресою (роздача з телефона)."
      color: theme.warn; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     Button {
      objectName: "turnHow"
      text: "Як поставити ключ"
      Layout.preferredHeight: theme.target
      onClicked: Qt.openUrlExternally(wireguardHub.turnHelpUrl)
     }
    }
    PlainText {
     objectName: "groupNetCgnat"
     visible: net.level === "warn" && !!net.reach.cgnatHelp
     text: net.reach.cgnatHelp || ""
     color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    RowLayout {
     visible: net.level === "warn" && net.steps.length > 0 || (groupServer.role === "owner" && net.hubKnown && (wireguardHub.state === "absent" || wireguardHub.state === "failed") && wireguardHub.canInstall)
     spacing: 8
     Button {
      objectName: "openRouter"
      visible: net.level === "warn" && net.steps.length > 0 && !!net.reach.gateway
      text: "Відкрити налаштування роутера"
      Layout.preferredHeight: theme.target
      onClicked: Qt.openUrlExternally("http://" + net.reach.gateway + "/")
     }
     Button {
      objectName: "routerHow"
      visible: net.level === "warn" && net.steps.length > 0
      flat: true
      text: (net.howOpen ? "▾" : "▸") + " Як це зробити"
      onClicked: net.howOpen = !net.howOpen
     }
     Button {
      visible: groupServer.role === "owner" && net.hubKnown && (wireguardHub.state === "absent" || wireguardHub.state === "failed") && wireguardHub.canInstall
      text: "Налаштувати WireGuard"
      onClicked: wireguardHub.install()
     }
    }
    ColumnLayout {
     objectName: "routerSteps"
     visible: net.howOpen && net.level === "warn" && net.steps.length > 0
     Layout.fillWidth: true
     Layout.leftMargin: 12
     spacing: 3
     Repeater {
      model: net.steps
      delegate: PlainText { required property var modelData; required property int index; text: (index + 1) + ". " + modelData; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     }
     PlainText { text: "Порт: UDP " + (net.reach.port || 51847) + " · адреса цього ПК: " + (net.reach.lan || "—") + (net.reach.publicIp ? " · біла адреса: " + net.reach.publicIp : ""); color: theme.textFaint; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
   }
   // The invitation code: copy it; «Новий код» right beside it, asks first (the old one stops working).
   ColumnLayout {
    id: invite
    visible: groupServer.canManage && groupServer.inviteCode !== ""
    Layout.fillWidth: true
    Layout.topMargin: 4
    spacing: 6
    property bool asking: false
    InviteCodeRow {
     Layout.fillWidth: true
     Button {
      objectName: "inviteNew"
      visible: !invite.asking
      text: "↻ Новий код"
      flat: true
      Layout.preferredHeight: 44
      onClicked: invite.asking = true
      ToolTip.visible: hovered; ToolTip.text: "Старий код перестане діяти"
     }
     PlainText { visible: !invite.asking; text: "старий код перестане діяти"; color: theme.textFaint; font.pixelSize: 11 }
    }
    RowLayout {
     objectName: "inviteNewAsk"
     visible: invite.asking
     Layout.fillWidth: true
     spacing: 8
     PlainText { text: "Зробити новий код? Старий код перестане діяти: хто його ще не використав, попросить новий."; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Button { text: "Скасувати"; flat: true; onClicked: invite.asking = false }
     Button { objectName: "inviteNewConfirm"; text: "Новий код"; onClicked: { invite.asking = false; groupServer.newInviteCode() } }
    }
   }
   // The group in the cloud (plan step 3): no internet = the copy on this PC, said in one line.
   PlainText { objectName: "cloudGroupMessage"; visible: groupServer.cloudMessage !== ""; text: groupServer.cloudMessage; color: theme.warn; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   PlainText { visible: groupServer.requests.length > 0; text: "Запити на приєднання"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.requests
    delegate: RowLayout {
     required property var modelData
     Layout.fillWidth: true
     PlainText { text: modelData.callsign + (modelData.email ? " · " + modelData.email : "") + (modelData.stationName ? " · " + modelData.stationName : ""); color: theme.text; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
     Button { objectName: "requestDecline"; text: "Відхилити"; flat: true; onClicked: groupServer.decline(modelData.requestId) }
     Button { objectName: "requestApprove"; text: "Погодити"; onClicked: groupServer.approve(modelData.requestId) }
    }
   }
   PlainText { visible: groupServer.pilots.length > 0; text: "Пілоти групи (" + groupServer.pilots.length + ")"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   // Who is in the group: its owner and its members, no other roles (owner 2026-12-23). The owner takes a person's
   // access away (asked once) and hands the group over (asked twice).
   Repeater {
    model: groupServer.pilots
    delegate: ColumnLayout {
     id: pilotRow
     required property var modelData
     property bool asking: false
     property int handing: 0
     Layout.fillWidth: true
     spacing: 4
     readonly property bool cloud: groupServer.inCloud
     readonly property bool canRemove: cloud ? !!modelData.removable : !modelData.owner
     RowLayout {
      Layout.fillWidth: true
      PlainText {
       objectName: "pilotRow"
       text: modelData.callsign + (modelData.owner ? " · власник" : "") + (pilotRow.cloud && modelData.me ? " (ви)" : "") + " · " + modelData.email + " · станцій: " + modelData.stations
       color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight
      }
      Button {
       objectName: "pilotHandOver"
       visible: pilotRow.cloud && !!modelData.canHandOver && pilotRow.handing === 0
       text: "Передати групу"
       flat: true
       onClicked: pilotRow.handing = 1
      }
      Button { objectName: "pilotRemove"; visible: pilotRow.canRemove && !pilotRow.asking && pilotRow.handing === 0; text: "Забрати доступ"; flat: true; onClicked: pilotRow.asking = true
       ToolTip.visible: hovered; ToolTip.text: "Людина і всі її ПК виходять із групи одразу, навіть якщо хтось летить" }
     }
     RowLayout {
      visible: pilotRow.asking
      Layout.fillWidth: true
      PlainText { text: "Забрати доступ у " + modelData.callsign + "? Усі його ПК вийдуть із групи одразу. Кожна камера сама забере доступ на землі; хто зараз летить, долетить до посадки. Повернутися він зможе лише за новим кодом запрошення."; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      Button { text: "Скасувати"; flat: true; onClicked: pilotRow.asking = false }
      Button { objectName: "pilotRemoveConfirm"; text: "Забрати доступ"; onClicked: { pilotRow.asking = false; groupServer.removePilot(modelData.email) } }
     }
     // Handing the group over: asked twice (spec «Етап 2»).
     RowLayout {
      visible: pilotRow.handing > 0
      Layout.fillWidth: true
      PlainText {
       text: pilotRow.handing === 1
         ? "Передати групу " + modelData.callsign + "? Він стане власником, ви — учасником групи."
         : "Точно передати? Повернути групу зможе лише новий власник. Мережа групи поки лишається на " + (account.mode === "owner" ? "цьому ПК" : "ПК-сервері групи") + "."
       color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
      }
      Button { text: "Скасувати"; flat: true; onClicked: pilotRow.handing = 0 }
      Button {
       objectName: "pilotHandOverConfirm"
       text: pilotRow.handing === 1 ? "Так, передати" : "Передати остаточно"
       onClicked: { if (pilotRow.handing === 1) pilotRow.handing = 2; else { pilotRow.handing = 0; groupServer.handOver(modelData.id) } }
      }
     }
    }
   }
   PlainText { visible: groupServer.members.length > 0; text: "Станції групи (" + groupServer.members.length + ")"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.members
    delegate: RowLayout {
     required property var modelData
     Layout.fillWidth: true
     PlainText { objectName: "memberStation"; text: (modelData.stationName || "Станція без назви") + (modelData.callsign ? " · " + modelData.callsign : "") + (modelData.role === "owner" ? " · сервер" : "") + (modelData.old ? " · стара версія" : ""); color: modelData.old ? theme.warn : theme.textDim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
     // One button: the owner takes any PC's access away; a member can only disconnect a PC of his own.
     Button { objectName: "stationRemove"; visible: groupServer.inCloud ? (modelData.role !== "owner" && !!modelData.removable) : modelData.role !== "owner"; text: groupServer.inCloud && !!modelData.own ? "Відключити станцію" : "Забрати доступ"; flat: true; onClicked: groupServer.removeMember(modelData.nodeId)
      ToolTip.visible: hovered; ToolTip.text: "Цей ПК виходить із групи одразу (наприклад, якщо ноутбук загублено). Кожна камера сама забере в нього доступ на землі" }
    }
   }
   // The cameras are reached the way before until every PC that works in the group is updated: which ones.
   PlainText { objectName: "directNote"; visible: !!groupServer.directNote; text: groupServer.directNote || ""; color: theme.warn; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   // A new PC of a member whose PC the owner took off waits for the owner's word once.
   PlainText { visible: (groupServer.waitingStations || []).length > 0; text: "Нові ПК чекають дозволу"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.waitingStations || []
    delegate: RowLayout {
     required property var modelData
     Layout.fillWidth: true
     PlainText { objectName: "waitingStation"; text: modelData.title || "ПК без назви"; color: theme.text; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
     Button { objectName: "waitingDecline"; text: "Відхилити"; flat: true; onClicked: groupServer.allowStation(modelData.node, false)
      ToolTip.visible: hovered; ToolTip.text: "Цей ПК не увійде в групу, доки ви не повернете йому доступ («Доступ забрано»)" }
     Button { objectName: "waitingAllow"; text: "Дозволити"; onClicked: groupServer.allowStation(modelData.node, true) }
    }
   }
   // «Доступ забрано»: where each PC taken out of the group is still let in, until every camera has said it is done.
   PlainText { visible: (groupServer.accessTaken || []).length > 0; text: "Доступ забрано"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.accessTaken || []
    delegate: ColumnLayout {
     id: takenRow
     required property var modelData
     Layout.fillWidth: true
     spacing: 2
     RowLayout {
      Layout.fillWidth: true
      PlainText { objectName: "takenStation"; text: takenRow.modelData.title; color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
      Button { objectName: "takenReturn"; visible: !!takenRow.modelData.barred; text: "Повернути доступ"; flat: true; onClicked: groupServer.allowStation(takenRow.modelData.node, true)
       ToolTip.visible: hovered; ToolTip.text: "Цей ПК повернеться в групу сам, на ньому нічого вводити не треба" }
     }
     Repeater {
      model: takenRow.modelData.lines
      delegate: PlainText { required property var modelData; objectName: "takenLine"; text: "   " + modelData.text; color: modelData.done ? theme.ok : theme.warn; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
     }
    }
   }
   // The group's cameras in the cloud and whose each is: every member sees them. The station adds and takes them out by
   // itself (cloud_cameras); a camera the cloud refused is said in one line.
   PlainText { visible: root.cameras.length > 0; text: "Камери групи (" + root.cameras.length + ")"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: root.cameras
    delegate: PlainText {
     required property var modelData
     objectName: "groupCamera"
     text: modelData.name + (modelData.callsign ? " · " + modelData.callsign : "") + (modelData.me ? " (ви)" : "")
     color: theme.textDim; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true
    }
   }
   Repeater {
    model: groupServer.cameraNotes || []
    delegate: PlainText { required property var modelData; objectName: "groupCameraNote"; text: modelData; color: theme.warn; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   }
  }
  // Leaving the current server, deleting the own group (its owner in the cloud) or removing the local
  // server: asked first, the station then restarts on the account's next server.
  // Set apart at the very bottom (owner, 2026-12-10): a dangerous action, always asked first.
  Rectangle { visible: account.hasServer; Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 18 }
  ColumnLayout {
   id: leave
   objectName: "accountLeave"
   visible: account.hasServer
   Layout.fillWidth: true
   spacing: 8
   property bool asking: false
   // What leaving does comes from the station, by whose the group is in the cloud (GroupRuntime.leaveView): never from
   // account.mode alone, a group is handed over and its owner has other PCs.
   readonly property var info: groupServer.leaveView || ({})
   // «Видалити групу для всіх»: the owner's own second choice, asked apart.
   property bool forAll: false
   readonly property string action: forAll ? (info.everyone ? "delete" : "") : (info.action || "")
   property string askedAction: ""
   readonly property string what: forAll ? "Видалити групу для всіх" : (info.title || "")
   function ask(all) { root.message = ""; asking = false; forAll = all; askedAction = action; asking = true; groupServer.askLeave(""); Qt.callLater(root.showBottom) }
   // The cloud's answer changed what the button does (the group was handed over meanwhile): asked anew.
   onActionChanged: { if (asking && askedAction !== "" && action !== askedAction) asking = false; else askedAction = action }
   RowLayout {
    visible: !leave.asking && !groupServer.leaving
    Layout.fillWidth: true
    spacing: 10
    Button {
     objectName: "accountLeaveStart"
     text: (leave.info.title || "") + "…"
     flat: true
     enabled: !account.inFlight
     Layout.preferredHeight: theme.target
     onClicked: leave.ask(false)
     contentItem: PlainText { text: parent.text; color: parent.enabled ? theme.bad : theme.textFaint; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
    Button {
     objectName: "groupDeleteStart"
     visible: !!leave.info.everyone
     text: "Видалити групу для всіх…"
     flat: true
     enabled: !account.inFlight
     Layout.preferredHeight: theme.target
     onClicked: leave.ask(true)
     contentItem: PlainText { text: parent.text; color: parent.enabled ? theme.bad : theme.textFaint; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
    PlainText { text: account.inFlight ? "Під час польоту недоступно." : "Спершу спитаю підтвердження."; color: theme.textFaint; font.pixelSize: 12; Layout.fillWidth: true }
   }
   PlainText { visible: leave.asking; text: leave.what + "?"; color: theme.bad; font.pixelSize: 16; font.bold: true }
   PlainText { objectName: "accountLeaveText"; visible: leave.asking; text: (leave.forAll ? leave.info.everyone : leave.info.text) + (leave.action === "" ? "" : " Станція перезапуститься."); color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    visible: leave.asking
    Layout.alignment: Qt.AlignRight
    Button { text: "Скасувати"; flat: true; onClicked: leave.asking = false }
    Button {
     objectName: "accountLeaveConfirm"
     text: leave.what
     enabled: leave.action !== "" && !account.inFlight
     onClicked: {
      var started = leave.forAll ? groupServer.deleteGroupForAll() : groupServer.leaveServer()
      leave.asking = false
      root.message = started ? "" : "Не вдалося. Спробуйте ще раз."
     }
     contentItem: PlainText { text: parent.text; color: parent.enabled ? theme.bad : theme.textFaint; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
   PlainText { visible: groupServer.leaving; text: "Зачекайте: прибираю сервер…"; color: theme.textDim; font.pixelSize: 13 }
   PlainText { objectName: "accountLeaveError"; visible: text !== "" && !leave.asking; text: groupServer.leaveError || ""; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   PlainText { visible: root.message !== ""; text: root.message; color: theme.bad; font.pixelSize: 13 }
  }
 }
 }
}
