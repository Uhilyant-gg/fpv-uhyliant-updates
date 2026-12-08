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

 Flickable {
  id: scroll
  anchors.fill: parent
  contentHeight: body.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
 ColumnLayout {
  id: body
  width: scroll.width - theme.scrollGutter
  spacing: 12
  RowLayout {
   Layout.fillWidth: true
   Text { text: "Налаштування сервера"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  // The name of this station: the pilots of the group see it in the list of stations.
  ColumnLayout {
   visible: groupServer.role !== ""
   Layout.fillWidth: true
   spacing: 4
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    Text { text: "Назва цієї станції"; color: theme.textDim; font.pixelSize: 14 }
    TextField { id: stationField; objectName: "stationName"; text: account.stationName; placeholderText: "Наприклад, Станція 1"; maximumLength: 40; Layout.fillWidth: true; Layout.preferredHeight: theme.target }
    Button {
     objectName: "stationNameSave"
     visible: stationField.text !== account.stationName
     text: "Зберегти"
     Layout.preferredHeight: theme.target
     onClicked: root.nameMessage = account.saveStationName(stationField.text) ? "" : "Не вдалося зберегти назву станції."
    }
   }
   Text { text: root.nameMessage || "Її бачать пілоти групи у списку станцій."; color: root.nameMessage ? theme.bad : theme.textFaint; font.pixelSize: 12 }
  }
  // The group server of this account: the owner's controls, or the member's state.
  ColumnLayout {
   objectName: "accountGroup"
   Layout.fillWidth: true
   spacing: 8
   Text { text: groupServer.role === "" ? ((account.servers.filter(function(x) { return x.active })[0] || {name: "Сервер"}).name) : "Група «" + (groupServer.serverName || (account.servers.filter(function(x) { return x.active })[0] || {name: ""}).name) + "»"; color: theme.text; font.pixelSize: 16; font.bold: true }
   Text {
    visible: groupServer.role === ""
    text: account.hasServer ? "Цей сервер локальний: пристрої й пресети лише на цій станції." : "У цього акаунта ще немає сервера. Додайте його у «Сервери»."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   // The local server: what it keeps, and making it the group server in place (cameras stay).
   ColumnLayout {
    id: local
    objectName: "localServer"
    visible: groupServer.role === "" && account.hasServer && account.mode === "local"
    Layout.fillWidth: true
    spacing: 8
    property bool asking: false
    property string error: ""
    readonly property var info: account.localSummary
    // The group needs ZeroTier: the station sets it up first and then creates the group by itself.
    property bool waitingZt: false
    readonly property bool ztReady: connectionsRuntime.zerotierState === "ok" || connectionsRuntime.zerotierState === "offline"
    function create() {
     if (makeNetwork.choice === "wireguard") {  // no ZeroTier at all (owner, 2026-12-07)
      error = groupServer.makeGroupWith(groupName.text, "wireguard")
      if (error === "") asking = false
      return
     }
     if (!ztReady && zerotierSetup.canInstall) {
      waitingZt = true
      if (zerotierSetup.state !== "downloading" && zerotierSetup.state !== "installing") zerotierSetup.fix(connectionsRuntime.zerotierState)
      return
     }
     error = groupServer.makeGroupWith(groupName.text, "zerotier")
     if (error === "") asking = false
    }
    onZtReadyChanged: if (ztReady && waitingZt) { waitingZt = false; create() }
    Timer { interval: 3000; repeat: true; running: local.waitingZt; onTriggered: connectionsRuntime.refresh() }
    Text { text: "Що на цьому сервері"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
    Text {
     objectName: "localSummary"
     text: "Пристроїв: " + (local.info.cameras || 0) + (local.info.archived ? " (ще в архіві: " + local.info.archived + ")" : "")
       + " · пресетів дрона: " + (local.info.dronePresets || 0)
     color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    Text { text: "Дані: " + (local.info.folder || ""); color: theme.textDim; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.fillWidth: true }
    Text { text: "Резервна копія — у «Налаштування станції → Станція»."; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 4 }
    RowLayout {
     visible: !local.asking
     Layout.fillWidth: true
     Text { text: "Ця станція стане сервером групи: інші пілоти приєднаються за кодом, пристрої й пресети залишаться."; color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Button { objectName: "makeGroupStart"; text: "Зробити сервером групи"; enabled: !account.inFlight; Layout.preferredHeight: theme.target; onClicked: { local.error = ""; local.asking = true } }
    }
    Text { visible: local.asking; text: "Мережа групи"; color: theme.text; font.pixelSize: 14; font.bold: true }
    GroupNetworkChoice { id: makeNetwork; objectName: "makeGroupNetwork"; visible: local.asking; Layout.fillWidth: true }
    RowLayout {
     visible: local.asking
     Layout.fillWidth: true
     TextField { id: groupName; objectName: "makeGroupName"; placeholderText: "Назва групи (необов’язково)"; Layout.fillWidth: true; Layout.preferredHeight: theme.target }
     Button { text: "Скасувати"; flat: true; onClicked: local.asking = false }
     Button {
      objectName: "makeGroupConfirm"
      text: "Створити групу"
      enabled: !account.inFlight && !(local.waitingZt && zerotierSetup.state !== "failed")
      Layout.preferredHeight: theme.target
      onClicked: local.create()
     }
    }
    Text { visible: local.waitingZt; text: "Спершу налаштовую ZeroTier. " + zerotierSetup.message; color: zerotierSetup.state === "failed" ? theme.bad : theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Text { visible: local.error !== ""; text: local.error; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   }
   RowLayout {
    visible: groupServer.role !== ""
    Text { text: groupServer.message; color: groupServer.status === "failed" || groupServer.status === "declined" ? theme.bad : theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Button {
     visible: groupServer.status === "failed" || groupServer.status === "declined"
     text: "Спробувати ще"
     onClicked: { if (groupServer.role === "owner") groupServer.retryCreate(""); else groupServer.retryJoin("") }
    }
   }
   // The group's network: ZeroTier on this PC, with a fix when the station cannot keep it working; a WireGuard group:
   // its hub works or does not answer (owner, 2026-12-07: WireGuard visible, not silent).
   ZeroTierStatus { objectName: "groupZerotier"; visible: groupServer.role !== "" && groupServer.networkKind !== "wireguard"; Layout.fillWidth: true }
   RowLayout {
    objectName: "groupWireguard"
    visible: groupServer.role !== "" && groupServer.networkKind === "wireguard"
    Layout.fillWidth: true
    spacing: 8
    Rectangle { Layout.preferredWidth: 10; Layout.preferredHeight: 10; radius: 5; color: groupServer.wireguardState === "ok" ? theme.ok : (groupServer.wireguardState === "bad" ? theme.bad : theme.textDim) }
    Text {
     objectName: "groupWireguardText"
     text: "Мережа групи: WireGuard · " + (groupServer.wireguardText || "перевіряю…")
     color: groupServer.wireguardState === "bad" ? theme.bad : theme.textDim
     font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    Button {
     visible: groupServer.role === "owner" && typeof wireguardHub !== "undefined" && (wireguardHub.state === "absent" || wireguardHub.state === "failed") && wireguardHub.canInstall
     text: "Налаштувати WireGuard"
     onClicked: wireguardHub.install()
    }
   }
   // Switching the group's network (owner, 2026-12-07, point 5): every station follows by itself; the old network
   // stays until all have moved. WireGuard only where this PC can be reached (the station checks it first).
   ColumnLayout {
    id: netSwitch
    objectName: "groupNetworkSwitch"
    visible: groupServer.role === "owner" && groupServer.status === "ready"
    Layout.fillWidth: true
    spacing: 6
    property bool asking: false
    property bool waitingZt: false
    property string error: ""
    readonly property string target: groupServer.networkKind === "wireguard" ? "zerotier" : "wireguard"
    readonly property string targetName: target === "wireguard" ? "WireGuard" : "ZeroTier"
    readonly property var reach: typeof wireguardHub !== "undefined" && wireguardHub !== null ? (wireguardHub.groupReach || ({})) : ({})
    readonly property bool ztReady: connectionsRuntime.zerotierState === "ok" || connectionsRuntime.zerotierState === "offline"
    function go() {
     error = ""
     if (target === "zerotier" && !ztReady && zerotierSetup.canInstall) {
      waitingZt = true
      if (zerotierSetup.state !== "downloading" && zerotierSetup.state !== "installing") zerotierSetup.fix(connectionsRuntime.zerotierState)
      return
     }
     error = groupServer.switchNetwork(target)
     asking = false
    }
    onZtReadyChanged: if (ztReady && waitingZt) { waitingZt = false; go() }
    Timer { interval: 3000; repeat: true; running: netSwitch.waitingZt; onTriggered: connectionsRuntime.refresh() }
    RowLayout {
     visible: !netSwitch.asking
     Layout.fillWidth: true
     Text {
      // The WireGuard line above already names the network; ZeroTier's own line does not.
      text: (groupServer.networkKind === "wireguard" ? "" : "Мережа групи: ZeroTier")
        + (groupServer.stationsMoving > 0 ? (groupServer.networkKind === "wireguard" ? "Ще" : " · ще") + " не перейшли на нову мережу станцій: " + groupServer.stationsMoving + " (стара працює, доки всі не перейдуть)" : "")
      color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     Button {
      objectName: "groupNetworkSwitchStart"
      text: "Змінити на " + netSwitch.targetName
      enabled: !account.inFlight && !groupServer.switching
      flat: true
      onClicked: { netSwitch.error = ""; netSwitch.asking = true; if (netSwitch.target === "wireguard" && typeof wireguardHub !== "undefined") wireguardHub.checkGroupReach() }
     }
    }
    Text {
     visible: netSwitch.asking
     text: netSwitch.target === "wireguard"
       ? "Група перейде на WireGuard: ZeroTier більше не потрібен. Станції пілотів перейдуть самі; через інтернет літатимуть лише камери з прошивкою Uhiles. Старий код запрошення перестане діяти."
       : "Група перейде на ZeroTier: на кожному ПК групи буде ZeroTier (Windows один раз попросить дозвіл). Станції пілотів перейдуть самі. Старий код запрошення перестане діяти."
     color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    Text {
     objectName: "groupNetworkSwitchReach"
     visible: netSwitch.asking && netSwitch.target === "wireguard"
     text: !netSwitch.reach.state || netSwitch.reach.state === "checking" ? "⏳ Перевіряю, чи досяжний цей ПК з інтернету…"
       : (netSwitch.reach.ok ? "✓ Працюватиме тут: " + netSwitch.reach.message : "✗ Тут не працюватиме: " + netSwitch.reach.message)
     color: netSwitch.reach.ok ? theme.ok : (netSwitch.reach.state === "checking" || !netSwitch.reach.state ? theme.textDim : theme.bad)
     font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    RowLayout {
     visible: netSwitch.asking
     Layout.alignment: Qt.AlignRight
     Button { text: "Скасувати"; flat: true; onClicked: { netSwitch.asking = false; netSwitch.waitingZt = false } }
     Button {
      objectName: "groupNetworkSwitchConfirm"
      text: "Перейти на " + netSwitch.targetName
      enabled: !account.inFlight && (netSwitch.target === "zerotier" ? !(netSwitch.waitingZt && zerotierSetup.state !== "failed") : netSwitch.reach.ok === true)
      onClicked: netSwitch.go()
     }
    }
    Text { visible: netSwitch.waitingZt; text: "Спершу налаштовую ZeroTier. " + zerotierSetup.message; color: zerotierSetup.state === "failed" ? theme.bad : theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Text { visible: netSwitch.error !== ""; text: netSwitch.error; color: theme.bad; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   }
   // The server is moving to this station: the owner offered it.
   Rectangle {
    visible: groupServer.transferOffered
    Layout.fillWidth: true
    implicitHeight: transferRow.implicitHeight + 20
    radius: 10; color: theme.warnTint; border.color: theme.warn
    RowLayout {
     id: transferRow
     anchors.fill: parent; anchors.margins: 10
     Text { text: "Власник передає вам сервер групи. Ця станція стане сервером; інші пілоти й пристрої перейдуть самі."; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Button { objectName: "transferAccept"; text: "Прийняти сервер"; onClicked: groupServer.acceptTransfer() }
    }
   }
   RowLayout {
    visible: groupServer.role === "owner" && groupServer.inviteCode !== ""
    Layout.fillWidth: true
    InviteCodeRow { Layout.fillWidth: true }
    Button { objectName: "inviteNew"; text: "Новий код"; flat: true; onClicked: groupServer.newInviteCode()
     ToolTip.visible: hovered; ToolTip.text: "Старий код перестане діяти" }
   }
   Text { visible: groupServer.requests.length > 0; text: "Запити на приєднання"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.requests
    delegate: RowLayout {
     required property var modelData
     Layout.fillWidth: true
     Text { text: modelData.callsign + (modelData.email ? " · " + modelData.email : "") + (modelData.stationName ? " · " + modelData.stationName : ""); color: theme.text; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
     Button { objectName: "requestDecline"; text: "Відхилити"; flat: true; onClicked: groupServer.decline(modelData.requestId) }
     Button { objectName: "requestApprove"; text: "Погодити"; onClicked: groupServer.approve(modelData.requestId) }
    }
   }
   Text { visible: groupServer.pilots.length > 0; text: "Пілоти групи (" + groupServer.pilots.length + ")"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.pilots
    delegate: RowLayout {
     required property var modelData
     Layout.fillWidth: true
     Text { text: modelData.callsign + (modelData.owner ? " · власник" : "") + " · " + modelData.email + " · станцій: " + modelData.stations; color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
     Button { visible: !modelData.owner; text: "Видалити з групи"; flat: true; onClicked: groupServer.removePilot(modelData.email)
      ToolTip.visible: hovered; ToolTip.text: "Усі станції пілота одразу втратять доступ до мережі групи" }
    }
   }
   Text { visible: groupServer.members.length > 0; text: "Станції групи (" + groupServer.members.length + ")"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.members
    delegate: RowLayout {
     required property var modelData
     Layout.fillWidth: true
     Text { text: modelData.callsign + (modelData.role === "owner" ? " · сервер" : "") + (modelData.stationName ? " · " + modelData.stationName : ""); color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
     Button { visible: modelData.role !== "owner" && groupServer.canTransfer; text: "Передати сервер"; flat: true; onClicked: groupServer.offerTransfer(modelData.nodeId)
      ToolTip.visible: hovered; ToolTip.text: "Сервер групи переїде на цю станцію; пілоти й пристрої перейдуть самі" }
     Button { visible: modelData.role !== "owner"; text: "Відключити станцію"; flat: true; onClicked: groupServer.removeMember(modelData.nodeId)
      ToolTip.visible: hovered; ToolTip.text: "Ця станція одразу втратить доступ до мережі групи (наприклад, якщо ноутбук загублено)" }
    }
   }
   RowLayout {
    visible: groupServer.transferTo !== ""
    Text { text: "Чекаємо, поки " + groupServer.transferTo + " прийме сервер групи."; color: theme.warn; font.pixelSize: 13; Layout.fillWidth: true }
    Button { text: "Скасувати"; flat: true; onClicked: groupServer.cancelTransfer() }
   }
  }
  // Leaving the current server (a member), deleting the own group (the owner) or removing the local
  // server: asked first, the station then restarts on the account's next server.
  Rectangle { visible: account.hasServer; Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 8 }
  ColumnLayout {
   id: leave
   objectName: "accountLeave"
   visible: account.hasServer
   Layout.fillWidth: true
   spacing: 8
   property bool asking: false
   readonly property string what: account.mode === "owner" ? "Видалити сервер групи" : (account.mode === "member" ? "Вийти з сервера" : "Видалити локальний сервер")
   readonly property string consequence: account.mode === "owner"
     ? "Група зникне: пілоти й станції групи втратять доступ до її мережі, спільні пристрої й пресети. Щоб група жила далі, спершу передайте сервер іншій станції."
     : (account.mode === "member"
       ? "Станція вийде з мережі групи. Камери й налаштування лишаються на сервері групи — повернутися можна за кодом запрошення."
       : "Камери цього сервера зникнуть зі станції (вони збережуться окремою папкою на диску). Акаунт лишається.")
   RowLayout {
    visible: !leave.asking
    Layout.fillWidth: true
    Text { text: account.inFlight ? "Під час польоту недоступно." : ""; color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true }
    Button {
     objectName: "accountLeaveStart"
     text: leave.what
     enabled: !account.inFlight
     Layout.preferredHeight: theme.target
     onClicked: leave.asking = true
     contentItem: Text { text: parent.text; color: theme.bad; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
   Text { visible: leave.asking; text: leave.what + "?"; color: theme.bad; font.pixelSize: 16; font.bold: true }
   Text { visible: leave.asking; text: leave.consequence + " Станція перезапуститься."; color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    visible: leave.asking
    Layout.alignment: Qt.AlignRight
    Button { text: "Скасувати"; flat: true; onClicked: leave.asking = false }
    Button {
     objectName: "accountLeaveConfirm"
     text: leave.what
     onClicked: { leave.asking = false; root.message = groupServer.leaveServer() ? "" : "Не вдалося. Спробуйте ще раз." }
     contentItem: Text { text: parent.text; color: theme.bad; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
   Text { visible: root.message !== ""; text: root.message; color: theme.bad; font.pixelSize: 13 }
  }
  Item { Layout.fillHeight: true }
 }
 }
}
