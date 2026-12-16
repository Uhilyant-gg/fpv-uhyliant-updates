import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Home before flight: my cameras. Each card shows whether the camera is ready, its connections
// (the ones that answer are highlighted, the pilot picks one) and one action, "Політ", which opens
// the flight screen (the silent preflight check shows on the flight bar). Cameras that do not answer fold into "Не в мережі".
Item {
 id: root
 signal openDevices()
 signal openUpdate()
 signal openDiagnostics()
 signal openTimeline()
 signal openOsdSettings()
 signal openBackup()
 signal openCameraPassword()
 signal openController()
 signal openPresets()
 signal openRecording()
 signal openFlights()
 signal openStationSettings()
 signal openVehicleSettings()
 signal openService()
 signal openWhatsNew()
 signal openInstructions()
 signal openHotkeys()
 signal openFlightScreenSettings()
 signal openAccount()
 signal addServer()
 signal addAccount()
 signal openServerSettings()
 signal connectDevice(string deviceId)
 signal quitRequested()
 signal minimizeRequested()
 signal maximizeToggleRequested()
 signal moveToScreenRequested()
 // Set by the window: whether it fills the screen, and how many displays there are.
 property bool windowMaximized: true
 property int screenCount: 1

 Theme { id: theme }
 property bool menuOpen: false
 // «Не в мережі» unfolded or not, as the pilot left it (owner, 2026-12-08).
 property bool showOffline: typeof uiPreferences !== "undefined" && uiPreferences ? uiPreferences.ui.homeShowOffline === true : false
 onShowOfflineChanged: if (typeof uiPreferences !== "undefined" && uiPreferences) uiPreferences.remember("homeShowOffline", showOffline)
 // «Втрачено» on the flight screen shows what was done on the archive card.
 function openArchive() { archiveDialog.open() }
 // A camera is "in the network" while any of its connections answers or is being checked.
 function cameraOnline(id) {
  var st = connectionsRuntime.statuses[id] || {}
  for (var k in st) if (st[k].state === "available" || st[k].state === "checking") return true
  return false
 }
 readonly property var onlineCameras: devicesModel.homeItems.filter(function(x) { return root.cameraOnline(x.id) })
 readonly property var offlineCameras: devicesModel.homeItems.filter(function(x) { return !root.cameraOnline(x.id) })
 readonly property var menuItems: [
  {label: "Що нового", detail: updater.updateState === "available" ? "Вийшла версія " + updater.availableVersion : "Історія змін по версіях", glyph: "✦", action: "whatsnew", section: "main", badge: updater.updateState === "available"},
  {label: "Польотні логи", detail: "Що сталося в кожному польоті, і відео", glyph: "▤", action: "flights", section: "main"},
  {label: "Налаштування польотного екрана", detail: "Без дрона: OSD, пресети, пороги попереджень, кнопки", glyph: "▦", action: "flightscreen", section: "main"},
  {label: "Налаштування станції", detail: "Пульт, запис відео, трансляція, перенесення даних, діагностика", glyph: "⚙", action: "station", section: "main"},
  {label: "Інструкції", detail: "Як налаштувати пульт та інше, крок за кроком", glyph: "?", action: "instructions", section: "main"},
  {label: "Гарячі клавіші", detail: "Усі клавіші станції (F1)", glyph: "?", action: "hotkeys", section: "main"},
 ]

 // A camera with newer firmware: an amber ⚙ on its card, the update in its settings (owner 2026-12-16). The station reads the
 // official catalog by itself in the background: at the start and every 6 hours.


 function canEnterFpv(deviceId) {
  if (!deviceId) return false
  for (var i = 0; i < devicesModel.items.length; i++) {
   if (devicesModel.items[i].id !== deviceId) continue
   for (var n = 0; n < devicesModel.streams.length; n++)
    if (devicesModel.streams[n].device_id === deviceId && devicesModel.streams[n].enabled === true) return true
   return false
  }
  return false
 }
 function connectionState(deviceId, key) {
  return (((connectionsRuntime.statuses[deviceId] || {})[key]) || {}).state || ""
 }
 function connectionReady(deviceId) {
  var kind = connectionsRuntime.selected[deviceId] || ""
  return kind !== "" && connectionState(deviceId, kind) === "available"
 }
 // The flight screen gets only a prepared camera (owner, 2026-12-05 «менше кнопок»): «Почати політ» waits for
 // «Підготовка камери». {} = nothing to wait for. A flight controller is never needed for it (owner).
 readonly property bool prepareKnown: typeof cameraPrepare !== "undefined" && cameraPrepare !== null
 function prepareBlock(deviceId) { return prepareKnown && deviceId ? (cameraPrepare.states, devicesModel.items, cameraPrepare.blockFor(deviceId)) : ({}) }
 // A camera of ours on an older build of the pinned family (owner, 2026-12-07 «Б»): stays here, flight waits,
 // the update only in the camera's ⚙ (cameraAdd.update: one question, then the network flash and «Підготовка»).
 readonly property bool addKnown: typeof cameraAdd !== "undefined" && cameraAdd !== null
 function firmwareUpdate(deviceId) { return prepareBlock(deviceId).state === "update" }
 function updatingNow(deviceId) {
  return addKnown && deviceId !== "" && cameraAdd.updating && cameraAdd.deviceId === deviceId &&
   ["confirm", "flash", "reboot", "prepare", "video", "claim", "reset", "adapter", "failed"].indexOf(cameraAdd.phase) >= 0
 }
 function canFly(deviceId) { return !updater.updateRequired && !prepareBlock(deviceId).state && canEnterFpv(deviceId) && connectionReady(deviceId) }
 function flyHint(deviceId) {
  if (updater.updateRequired) return "Ця версія станції застаріла й небезпечна: спершу оновіть її до " + updater.requiredVersion + "."
  if (prepareBlock(deviceId).state) return prepareBlock(deviceId).text
  if (!canEnterFpv(deviceId)) return "Для камери ще не налаштовано відеопотік."
  if (!(connectionsRuntime.selected[deviceId] || "")) return "Спершу виберіть тип підключення."
  if (!connectionReady(deviceId)) return "Вибране підключення зараз недоступне."
  return "Відкрити відео й перейти до польоту."
 }
 // «▶ Політ» (owner 2026-12-15): what the station sees unready right now is shown in a small window first —
 // «Летіти» goes on, «Скасувати» stays; nothing unready: the flight starts at once. Only what can be known on the
 // ground, and only what is known (an unknown part is never a guess).
 function preflightGaps(deviceId) {
  var gaps = []
  if (typeof controllerActions !== "undefined" && controllerActions !== null && controllerActions.via !== "script")
   gaps.push("Пульт не віддає всі канали")
  if (typeof fcLink !== "undefined" && fcLink !== null && !prepareBlock(deviceId).state && !(fcLink.text, fcLink.hasFcFor(deviceId)))
   gaps.push("Польотник не видно: політ без телеметрії")
  if (typeof starlinkDish !== "undefined" && starlinkDish !== null) {
   if (starlinkDish.available !== true) gaps.push("Starlink не на зв’язку зі станцією")
   else if ((starlinkDish.mount || ({})).angle === undefined || (starlinkDish.mount || ({})).angle < 0) gaps.push("Кут антени до носа ще невідомий")
  }
  return gaps
 }
 function requestFlight(deviceId) {
  if (!canFly(deviceId)) return
  var gaps = preflightGaps(deviceId)
  if (gaps.length === 0) { connectDevice(deviceId); return }
  preflightGate.deviceId = deviceId
  preflightGate.gaps = gaps
  preflightGate.open()
 }
 function lastSeenText(seconds) {
  if (!seconds) return "ще не виходила на зв’язок"
  var age = Math.max(0, Date.now() / 1000 - seconds)
  if (age < 120) return "на зв’язку щойно"
  if (age < 3600) return Math.round(age / 60) + " хв тому"
  if (age < 86400) return Math.round(age / 3600) + " год тому"
  return Math.round(age / 86400) + " дн тому"
 }



 function serverStateText(state) {
  return {online: "сервер на зв’язку", here: "сервер працює на цій станції", offline: "сервер не відповідає",
          stopped: "не працює, поки станція на іншому сервері", checking: "перевіряю зв’язок…"}[state] || ""
 }

 function serverCountText(n) {
  n = n || 0
  var m10 = n % 10, m100 = n % 100
  var word = m10 === 1 && m100 !== 11 ? "сервер" : (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? "сервери" : "серверів")
  return n + " " + word
 }

 function cameraCountText(n) {
  n = n || 0
  var m10 = n % 10, m100 = n % 100
  var word = m10 === 1 && m100 !== 11 ? "пристрій" : (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? "пристрої" : "пристроїв")
  return n + " " + word
 }

 function activateMenuItem(action) {
  menuOpen = false
  if (action === "whatsnew") openWhatsNew()
  else if (action === "flights") openFlights()
  else if (action === "flightscreen") openFlightScreenSettings()
  else if (action === "station") openStationSettings()
  else if (action === "instructions") openInstructions()
  else if (action === "hotkeys") openHotkeys()
  else if (action === "service") openService()
 }


 Rectangle { anchors.fill: parent; color: theme.bg }

 ColumnLayout {
  anchors.fill: parent
  anchors.margins: 20
  spacing: 16

  // Header: who we are, version (+update), look, menu.
  RowLayout {
   objectName: "homeHeader"
   Layout.fillWidth: true
   Layout.preferredHeight: 56
   spacing: 14
   // No system title bar: a smaller window is moved by dragging the header, a double click fills the screen.
   DragHandler { target: null; enabled: !root.windowMaximized; onActiveChanged: if (active && root.Window.window) root.Window.window.startSystemMove() }
   TapHandler { onDoubleTapped: root.maximizeToggleRequested() }
   Image {
    objectName: "homeLogo"
    source: "fpv-uhyliant.png"
    Layout.preferredWidth: 48; Layout.preferredHeight: 48
    sourceSize.width: 96; sourceSize.height: 96
    fillMode: Image.PreserveAspectFit
    smooth: true; mipmap: true
   }
   ColumnLayout {
    spacing: 0
    Text { text: "ФПВ УХИЛЯНТ"; color: theme.text; font.pixelSize: 20; font.bold: true; font.letterSpacing: 1 }
    Text { text: "НАЗЕМНА СТАНЦІЯ  ·  v" + updater.currentVersion; color: theme.textDim; font.pixelSize: 12 }
   }
   // A new version downloads by itself, never in flight (owner 2026-12-10): the progress, then one button
   // «Перезапустити й оновити» + «Що нового». The bar under the words (owner, 2026-12-04).
   ColumnLayout {
    objectName: "homeUpdateProgress"
    visible: updater.updateState === "download" || updater.updateState === "available"
    spacing: 4
    Text {
     id: updateProgressText
     text: updater.updateState === "available" ? "Вийшла версія " + updater.availableVersion + " · завантажу після польоту"
           : "Оновлення до " + updater.availableVersion + ": " + updater.progress + "%"
     color: theme.text; font.pixelSize: 14; font.bold: true
    }
    ProgressBar { visible: updater.updateState === "download"; from: 0; to: 100; value: updater.progress; Layout.preferredWidth: updateProgressText.implicitWidth }
   }
   RowLayout {
    objectName: "homeUpdateReady"
    visible: updater.updateState === "ready"
    spacing: 6
    Button {
     objectName: "homeUpdateRestart"
     text: "⟳  Перезапустити й оновити"
     font.pixelSize: 15; font.bold: true
     Layout.preferredHeight: theme.target
     onClicked: updater.install()
     background: Rectangle { radius: theme.radius; color: parent.hovered ? Qt.lighter(theme.ok, 1.15) : theme.ok }
     contentItem: Text { text: parent.text; font: parent.font; color: theme.dark ? "#06200f" : "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
     HoverHint { text: "Оновлення " + updater.availableVersion + " завантажене. Станція закриється, встановить нову версію і відкриється знову." }
    }
    Button {
     objectName: "homeUpdateNotes"
     text: "Що нового"; flat: true
     Layout.preferredHeight: theme.target
     onClicked: root.openWhatsNew()
     HoverHint { text: "Що змінилося у версії " + updater.availableVersion + "." }
    }
   }
   RowLayout {
    objectName: "homeUpdateFailed"
    visible: updater.updateState === "error" && updater.availableVersion !== ""
    spacing: 8
    Text { text: "Оновлення не вдалося, спробую ще сам"; color: theme.bad; font.pixelSize: 14; font.bold: true }
    Button { text: "Деталі"; flat: true; Layout.preferredHeight: theme.target; onClicked: root.openUpdate() }
   }
   Item { Layout.fillWidth: true }
   // Accounts: the pilots of this station; moving to another one asks for its password.
   Button {
    id: accountsButton
    objectName: "homeAccounts"
    Layout.preferredHeight: theme.target
    Layout.maximumWidth: 220
    font.pixelSize: 15
    enabled: !account.inFlight
    onClicked: accountsPopup.opened ? accountsPopup.close() : accountsPopup.open()
    contentItem: RowLayout {
     spacing: 8
     SidebarIcon { Layout.preferredWidth: 18; Layout.preferredHeight: 18; kind: "pilot"; color: theme.text }
     Text { text: account.callsign || "Акаунт"; color: theme.text; font: accountsButton.font; elide: Text.ElideRight; Layout.maximumWidth: 140 }
     Text { text: accountsPopup.opened ? "▴" : "▾"; color: theme.textDim; font.pixelSize: 12 }
    }
    HoverHint { text: account.inFlight ? "Спершу завершіть політ." : "Акаунти станції: перехід (з паролем), налаштування, новий акаунт." }

    Popup {
     id: accountsPopup
     objectName: "accountsPopup"
     // A list: a click outside or Esc closes it and does nothing else (owner 2.1.14).
     modal: true; dim: false; focus: true
     y: accountsButton.height + 6
     x: accountsButton.width - width
     width: 380
     padding: 8
     background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: theme.radius }
     contentItem: ColumnLayout {
      spacing: 4
      Repeater {
       model: account.accounts
       delegate: Rectangle {
        id: accountRow
        required property var modelData
        objectName: "accountRow"
        Layout.fillWidth: true
        implicitHeight: 54
        radius: 8
        color: modelData.active ? theme.surface2 : (accountMouse.containsMouse ? theme.hover : "transparent")
        border.color: modelData.active ? theme.accent : "transparent"
        MouseArea {
         id: accountMouse
         anchors.fill: parent
         hoverEnabled: true
         cursorShape: accountRow.modelData.active ? Qt.ArrowCursor : Qt.PointingHandCursor
         onClicked: if (!accountRow.modelData.active) accountSwitch.ask(accountRow.modelData, false)
        }
        RowLayout {
         anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 4
         spacing: 10
         SidebarIcon { Layout.preferredWidth: 20; Layout.preferredHeight: 20; kind: "pilot"; color: accountRow.modelData.active ? theme.accent : theme.textDim }
         ColumnLayout {
          Layout.fillWidth: true
          spacing: 1
          Text { text: accountRow.modelData.callsign; color: theme.text; font.bold: true; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
          Text {
           text: (accountRow.modelData.email ? accountRow.modelData.email + " · " : "") + root.serverCountText(accountRow.modelData.serverCount)
                 + (accountRow.modelData.hasPassword ? "" : " · без пароля")
           color: accountRow.modelData.hasPassword ? theme.textDim : theme.warn
           font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true
          }
         }
         Text { visible: accountRow.modelData.active; text: "✓"; color: theme.accent; font.pixelSize: 16; font.bold: true }
         Button {
          objectName: "accountSettings"
          flat: true
          Layout.preferredWidth: 36; Layout.preferredHeight: 36
          Accessible.name: "Налаштування акаунта"
          onClicked: {
           if (accountRow.modelData.active) { accountsPopup.close(); root.openAccount() }
           else accountSwitch.ask(accountRow.modelData, true)
          }
          contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "gear"; color: theme.textDim } }
          HoverHint { text: accountRow.modelData.active ? "Налаштування акаунта" : "Щоб налаштувати цей акаунт, станція перейде на нього (з паролем)" }
         }
        }
       }
      }
      Rectangle { Layout.fillWidth: true; Layout.topMargin: 2; height: 1; color: theme.line }
      Button {
       objectName: "accountAdd"
       Layout.fillWidth: true
       Layout.preferredHeight: theme.target
       flat: true
       onClicked: { accountsPopup.close(); root.addAccount() }
       contentItem: Text { text: "＋  Додати акаунт"; color: theme.accent; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignLeft; verticalAlignment: Text.AlignVCenter; leftPadding: 8 }
       HoverHint { text: "Новий пілот на цій станції: позивний, пошта, пароль. Сервери додаються потім." }
      }
     }
    }
   }
   // Servers: the group servers (and the local account) this station works with.
   Button {
    id: serversButton
    objectName: "homeServers"
    Layout.preferredHeight: theme.target
    Layout.maximumWidth: 300
    font.pixelSize: 15
    readonly property var current: (account.servers || []).filter(function(x) { return x.active })[0] || null
    // Never switch servers in flight: the cameras and settings would change under the pilot.
    enabled: !account.inFlight
    onClicked: serversPopup.opened ? serversPopup.close() : serversPopup.open()
    contentItem: RowLayout {
     spacing: 8
     SidebarIcon { Layout.preferredWidth: 18; Layout.preferredHeight: 18; kind: serversButton.current && serversButton.current.mode === "local" ? "local" : "cloud"; color: theme.text }
     Text { text: "Сервери"; color: theme.text; font: serversButton.font }
     Text {
      visible: text !== ""
      text: serversButton.current ? "· " + serversButton.current.name : ""
      color: theme.textDim; font.pixelSize: 13; elide: Text.ElideRight; Layout.maximumWidth: 150
     }
     Text { text: serversPopup.opened ? "▴" : "▾"; color: theme.textDim; font.pixelSize: 12 }
    }
    HoverHint { text: account.inFlight ? "Спершу завершіть політ." : "Сервери груп і локальна робота: перехід між ними, налаштування, новий сервер." }

    Popup {
     id: serversPopup
     objectName: "serversPopup"
     // A list: a click outside or Esc closes it and does nothing else (owner 2.1.14).
     modal: true; dim: false; focus: true
     y: serversButton.height + 6
     x: serversButton.width - width
     width: 420
     padding: 8
     onAboutToShow: groupServer.probeServers()
     background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: theme.radius }
     contentItem: ColumnLayout {
      spacing: 4
      Repeater {
       model: account.servers
       delegate: Rectangle {
        id: serverRow
        required property var modelData
        objectName: "serverRow"
        Layout.fillWidth: true
        readonly property string state: groupServer.serverStates[modelData.id] || ""
        readonly property bool showCode: modelData.active && modelData.mode === "owner" && groupServer.inviteCode !== ""
        implicitHeight: showCode ? 92 : 56
        radius: 8
        color: modelData.active ? theme.surface2 : (rowMouse.containsMouse ? theme.hover : "transparent")
        border.color: modelData.active ? theme.accent : "transparent"
        MouseArea {
         id: rowMouse
         anchors.fill: parent
         hoverEnabled: true
         cursorShape: serverRow.modelData.active ? Qt.ArrowCursor : Qt.PointingHandCursor
         onClicked: if (!serverRow.modelData.active) serverSwitch.ask(serverRow.modelData, false)
        }
        RowLayout {
         anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 4
         spacing: 10
         Item {
          Layout.preferredWidth: 22; Layout.preferredHeight: 22
          Layout.alignment: Qt.AlignTop; Layout.topMargin: 8
          SidebarIcon { anchors.fill: parent; kind: serverRow.modelData.mode === "local" ? "local" : "cloud"; color: serverRow.modelData.active ? theme.accent : theme.textDim }
          // Is the server there: green answers, grey does not, amber stopped (own server while on another).
          Rectangle {
           objectName: "serverState"
           visible: serverRow.state !== ""
           width: 9; height: 9; radius: 4.5
           anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: -2
           border.color: theme.surface; border.width: 1.5
           color: serverRow.state === "online" || serverRow.state === "here" ? theme.ok : (serverRow.state === "stopped" ? theme.warn : (serverRow.state === "checking" ? theme.textFaint : theme.bad))
           HoverHint { text: root.serverStateText(serverRow.state) }
          }
         }
         ColumnLayout {
          Layout.fillWidth: true
          Layout.alignment: Qt.AlignTop; Layout.topMargin: 8
          spacing: 1
          Text { text: serverRow.modelData.name; color: theme.text; font.bold: true; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
          Text {
           objectName: "serverDetails"
           text: (serverRow.modelData.owner ? "власник: " + serverRow.modelData.owner + (serverRow.modelData.mine && serverRow.modelData.mode !== "local" ? " (ви)" : "") + " · " : "")
                 + root.cameraCountText(serverRow.modelData.deviceCount)
                 + (serverRow.modelData.statusLabel ? " · " + serverRow.modelData.statusLabel : "")
                 + (serverRow.state === "stopped" ? " · зупинено" : (serverRow.state === "offline" ? " · не відповідає" : ""))
           color: serverRow.modelData.status === "declined" ? theme.bad : theme.textDim
           font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true
          }
          // The own server's invitation code: only a copy button (owner, 2026-12-07: never shown).
          Button {
           id: inviteRow
           objectName: "serverInviteCopy"
           visible: serverRow.showCode
           Layout.topMargin: 4
           property bool copied: false
           text: copied ? "✓ Скопійовано" : "⧉ Копіювати код запрошення"
           Accessible.name: "Копіювати код запрошення"
           onClicked: { groupServer.copyInviteCode(); inviteRow.copied = true; inviteCopied.restart() }
           Timer { id: inviteCopied; interval: 2000; onTriggered: inviteRow.copied = false }
          }
         }
         Text { visible: serverRow.modelData.active; text: "✓"; color: theme.accent; font.pixelSize: 16; font.bold: true; Layout.alignment: Qt.AlignTop; Layout.topMargin: 14 }
         Button {
          objectName: "serverSettings"
          flat: true
          Layout.preferredWidth: 36; Layout.preferredHeight: 36
          Layout.alignment: Qt.AlignTop; Layout.topMargin: 10
          Accessible.name: "Налаштування сервера"
          onClicked: {
           if (serverRow.modelData.active) { serversPopup.close(); root.openServerSettings() }
           else serverSwitch.ask(serverRow.modelData, true)
          }
          contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "gear"; color: theme.textDim } }
          HoverHint { text: serverRow.modelData.active ? "Налаштування сервера" : "Щоб налаштувати цей сервер, станція перейде на нього" }
         }
         // Deleting a server the station is not on, without moving to it (owner, 2026-12-06, «А»).
         Button {
          objectName: "serverRemove"
          visible: !serverRow.modelData.active
          flat: true
          Layout.preferredWidth: 36; Layout.preferredHeight: 36
          Layout.alignment: Qt.AlignTop; Layout.topMargin: 10
          Accessible.name: serverRow.modelData.mode === "member" ? "Вийти з групи" : "Видалити сервер"
          onClicked: serverRemove.ask(serverRow.modelData)
          contentItem: Text { text: "✕"; color: parent.hovered ? theme.bad : theme.textDim; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
          HoverHint { text: serverRow.modelData.mode === "member" ? "Вийти з цієї групи — без переходу на неї" : "Видалити цей сервер — без переходу на нього" }
         }
        }
       }
      }
      Rectangle { Layout.fillWidth: true; Layout.topMargin: 2; height: 1; color: theme.line }
      Button {
       objectName: "serverAdd"
       Layout.fillWidth: true
       Layout.preferredHeight: theme.target
       flat: true
       onClicked: { serversPopup.close(); root.addServer() }
       contentItem: Text { text: "＋  Додати сервер"; color: theme.accent; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignLeft; verticalAlignment: Text.AlignVCenter; leftPadding: 8 }
       HoverHint { text: "Створити власний сервер групи, приєднатися за кодом запрошення або додати локальний акаунт." }
      }
     }
    }
   }
   Button {
    objectName: "homeThemeToggle"
    Layout.preferredWidth: theme.target; Layout.preferredHeight: theme.target
    text: theme.dark ? "☀" : "☾"
    font.pixelSize: 20
    Accessible.name: theme.dark ? "Світла тема" : "Темна тема"
    onClicked: if (typeof uiPreferences !== "undefined") uiPreferences.toggleTheme()
    HoverHint { text: theme.dark ? "Світла тема — для яскравого сонця." : "Темна тема." }
   }
   Button {
    objectName: "mainMenuToggle"
    Layout.preferredWidth: theme.target + 60
    Layout.preferredHeight: theme.target
    text: "☰  Меню"
    font.pixelSize: 15
    Accessible.name: root.menuOpen ? "Закрити меню" : "Відкрити меню"
    onClicked: root.menuOpen = !root.menuOpen
   }
   // Window buttons, pictures only (the name shows under the mouse): minimize, full screen, other display, quit.
   RowLayout {
    objectName: "windowButtons"
    spacing: 6
    Layout.leftMargin: 6
    Repeater {
     model: [
      {name: "windowMinimize", icon: "minimize", hint: "Згорнути вікно", show: true},
      {name: "windowMaximize", icon: root.windowMaximized ? "restore" : "maximize", hint: root.windowMaximized ? "Зменшити вікно" : "Розгорнути на весь екран", show: true},
      {name: "windowScreen", icon: "display", hint: "Перемістити на інший дисплей", show: root.screenCount > 1},
      {name: "windowQuit", icon: "power", hint: "Вийти з програми", show: true}
     ]
     delegate: Button {
      required property var modelData
      objectName: modelData.name
      visible: modelData.show
      Layout.preferredWidth: theme.target; Layout.preferredHeight: theme.target
      flat: true
      Accessible.name: modelData.hint
      ToolTip.visible: hovered; ToolTip.delay: 500; ToolTip.text: modelData.hint
      onClicked: {
       root.menuOpen = false
       if (modelData.icon === "minimize") root.minimizeRequested()
       else if (modelData.icon === "display") root.moveToScreenRequested()
       else if (modelData.icon === "power") root.quitRequested()
       else root.maximizeToggleRequested()
      }
      background: Rectangle {
       radius: 9
       color: parent.down ? theme.pressed : (parent.hovered ? (modelData.icon === "power" ? theme.badTint : theme.hover) : theme.surface2)
       border.color: modelData.icon === "power" ? theme.bad : theme.line
      }
      contentItem: Item {
       SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: modelData.icon; color: modelData.icon === "power" ? theme.bad : theme.text }
      }
     }
    }
   }
  }

  RowLayout {
   Layout.fillWidth: true
   Layout.fillHeight: true
   spacing: 20

   // My cameras: pick one, choose its connection; manual settings behind ⚙.
   ColumnLayout {
    Layout.fillWidth: true
    Layout.fillHeight: true
    spacing: 12
    // A camera got a password of its own that only this PC holds (owner, 2026-12-05): save a copy.
    Rectangle {
     objectName: "homePasswordsUnsaved"
     visible: typeof dataTransfer !== "undefined" && dataTransfer !== null && dataTransfer.passwordsUnsaved
     Layout.fillWidth: true
     implicitHeight: 52
     radius: 10
     color: theme.warnTint
     border.color: theme.warn
     RowLayout {
      anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 8
      Text { text: "Задайте свій пароль камер — тоді ви його знатимете, і копія не потрібна."; color: theme.text; font.pixelSize: 14; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
      Button { objectName: "homePasswordsSave"; text: "Зберегти копію"; flat: true; onClicked: root.openBackup() }
      Button { objectName: "homePasswordsSetOwn"; text: "Задати пароль"; highlighted: true; onClicked: root.openCameraPassword() }
     }
    }
    // Windows waits to restart after an update (pc_power): during a flight the station refuses it, but a forced
    // restart cannot be refused — better restart before flying (owner, 2026-12-10).
    Rectangle {
     objectName: "homeRestartPending"
     visible: typeof pcPower !== "undefined" && pcPower !== null && pcPower.restartPending
     Layout.fillWidth: true
     implicitHeight: 44
     radius: 10
     color: theme.warnTint
     border.color: theme.warn
     Text {
      anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
      verticalAlignment: Text.AlignVCenter
      text: "⚠ " + (parent.visible ? pcPower.pendingText : "")
      color: theme.text; font.pixelSize: 14; font.bold: true; elide: Text.ElideRight
     }
    }
    // A pilot asks to join the group of this station's server: the owner decides here.
    Rectangle {
     objectName: "homeJoinRequest"
     visible: groupServer.requests.length > 0
     Layout.fillWidth: true
     implicitHeight: 52
     radius: 10
     color: theme.warnTint
     border.color: theme.warn
     readonly property var first: groupServer.requests.length > 0 ? groupServer.requests[0] : ({})
     RowLayout {
      anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 8
      spacing: 8
      Text {
       text: "Запит на приєднання до групи: " + (parent.parent.first.callsign || "") + (parent.parent.first.email ? " (" + parent.parent.first.email + ")" : "") + (groupServer.requests.length > 1 ? " · ще " + (groupServer.requests.length - 1) : "")
       color: theme.text; font.pixelSize: 14; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true
      }
      Button { text: "Відхилити"; flat: true; onClicked: groupServer.decline(parent.parent.first.requestId) }
      Button { objectName: "homeJoinApprove"; text: "Погодити"; onClicked: groupServer.approve(parent.parent.first.requestId) }
     }
    }
    RowLayout {
     Layout.fillWidth: true
     Layout.preferredHeight: theme.target
     spacing: 8
     Text { text: "МОЇ ПРИСТРОЇ"; color: theme.text; font.bold: true; font.pixelSize: 15; font.letterSpacing: 1 }
     Text { visible: devicesModel.homeItems.length > 0; text: devicesModel.homeItems.length; color: theme.textDim; font.pixelSize: 15; font.bold: true }
     Item { Layout.fillWidth: true }
     Button {
      objectName: "homeAddCamera"
      visible: account.hasServer || account.accounts.length === 0
      text: "＋  Додати пристрій"
      font.pixelSize: 15; font.bold: true
      Layout.preferredHeight: theme.target
      onClicked: root.openDevices()
      contentItem: Text { text: parent.text; font: parent.font; color: theme.accent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
      background: Rectangle { radius: theme.radius; color: parent.hovered ? theme.hover : "transparent"; border.color: theme.accent; border.width: 2 }
      HoverHint { text: "Станція сама знайде пристрій у мережі, запропонує прошити й перевірить його." }
     }
     // The device archive sits right of "add camera": a compact picture with the number inside.
     Button {
      objectName: "homeArchive"
      Layout.preferredWidth: theme.target; Layout.preferredHeight: theme.target
      onClicked: archiveDialog.open()
      background: Rectangle { radius: theme.radius; color: parent.hovered ? theme.hover : "transparent"; border.color: theme.line; border.width: 1 }
      contentItem: Item {
       SidebarIcon { anchors.centerIn: parent; width: 22; height: 22; kind: "archive"; color: theme.textDim }
       Rectangle {
        visible: devicesModel.archivedItems.length > 0
        anchors.right: parent.right; anchors.top: parent.top; anchors.margins: -2
        width: Math.max(16, archiveCount.implicitWidth + 8); height: 16; radius: 8
        color: theme.surface2
        border.color: theme.line
        Text { id: archiveCount; anchors.centerIn: parent; text: devicesModel.archivedItems.length; color: theme.textDim; font.pixelSize: 10; font.bold: true }
       }
      }
      HoverHint { text: devicesModel.archivedItems.length ? "Архів пристроїв: в архіві — " + devicesModel.archivedItems.length : "Архів пристроїв: порожній" }
     }
    }

    // An account without servers: cameras belong to a server, so first a server.
    Rectangle {
     objectName: "homeNoServer"
     visible: account.accounts.length > 0 && !account.hasServer
     Layout.fillWidth: true
     implicitHeight: noServerRow.implicitHeight + 28
     radius: theme.radius; color: theme.surface2; border.color: theme.line
     RowLayout {
      id: noServerRow
      anchors.fill: parent; anchors.margins: 14
      spacing: 12
      Text { text: "У акаунта «" + account.displayName + "» ще немає сервера. Камери належать серверу: додайте сервер — локальний, свій або групи."; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      Button { objectName: "homeNoServerAdd"; text: "＋  Додати сервер"; font.bold: true; Layout.preferredHeight: theme.target; onClicked: root.addServer() }
     }
    }
    // Cameras that answer first; the ones that do not are folded into "Не в мережі".
    Flickable {
     id: cameraScroll
     objectName: "homeCameraGrid"
     visible: devicesModel.homeItems.length > 0
     Layout.fillWidth: true
     Layout.fillHeight: true
     Layout.rightMargin: -10
     clip: true
     contentHeight: cameraColumn.implicitHeight
     boundsBehavior: Flickable.StopAtBounds
     ScrollBar.vertical: ScrollBar { policy: cameraScroll.contentHeight > cameraScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
     readonly property int columns: Math.max(1, Math.floor(width / 540))
     readonly property int cellWidth: Math.floor(width / columns)
     ColumnLayout {
      id: cameraColumn
      width: cameraScroll.width
      spacing: 0
      Flow {
       objectName: "homeOnlineCameras"
       Layout.fillWidth: true
       Repeater { model: root.onlineCameras; delegate: cameraCard }
      }
      Text {
       visible: root.onlineCameras.length === 0
       text: "Жоден пристрій зараз не відповідає. Увімкніть пристрій — він з’явиться тут сам."
       color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap
       Layout.fillWidth: true; Layout.bottomMargin: 14
      }
      Button {
       objectName: "homeOfflineToggle"
       visible: root.offlineCameras.length > 0
       flat: true
       text: (root.showOffline ? "▾  " : "▸  ") + "Не в мережі (" + root.offlineCameras.length + ")"
       font.pixelSize: 15; font.bold: true
       Layout.preferredHeight: theme.target
       onClicked: root.showOffline = !root.showOffline
       contentItem: Text { text: parent.text; font: parent.font; color: theme.textDim; verticalAlignment: Text.AlignVCenter }
       HoverHint { text: "Пристрої, які зараз не відповідають. Щойно пристрій з’явиться в мережі, він сам повернеться нагору." }
      }
      Flow {
       objectName: "homeOfflineCameras"
       visible: root.showOffline
       Layout.fillWidth: true
       Layout.topMargin: 6
       Repeater { model: root.showOffline ? root.offlineCameras : []; delegate: cameraCard }
      }
     }
    }

    Component {
     id: cameraCard
      Item {
       id: cameraCell
       required property var modelData
       readonly property string cameraId: modelData.id
       readonly property string selectedKind: connectionsRuntime.selected[cameraId] || ""
       readonly property bool online: root.cameraOnline(cameraId)
       readonly property string flyingBy: groupServer.flights[cameraId] || ""
       width: cameraScroll.cellWidth
       height: cardBody.implicitHeight + 20 + 10
       opacity: online ? 1 : 0.7
       // Compact card in one line: dot, name, connection icons, settings and fly.
       Rectangle {
        objectName: "cameraCard"
        anchors.fill: parent
        anchors.rightMargin: 10
        anchors.bottomMargin: 10
        radius: 10
        color: cardHover.hovered ? theme.surface2 : theme.surface
        border.color: theme.line
        HoverHandler { id: cardHover }
        ColumnLayout {
         id: cardBody
         anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
         anchors.margins: 10
         spacing: 8
         RowLayout {
          Layout.fillWidth: true
          spacing: 4
          Rectangle {
           Layout.preferredWidth: 10; Layout.preferredHeight: 10; radius: 5
           color: !cameraCell.online ? theme.unknown : theme.stateColor(cameraCell.modelData.health || "unknown")
           HoverHint { text: (cameraCell.modelData.healthLabel || "") + (cameraCell.modelData.lastObservedAt ? " · " + root.lastSeenText(cameraCell.modelData.lastObservedAt) : "") }
          }
          ColumnLayout {
           spacing: 0
           // Takes what the fixed slots leave: its words never push them (long names are cut with «…»).
           Layout.fillWidth: true; Layout.minimumWidth: 64; Layout.preferredWidth: 64; Layout.leftMargin: 2
           Text { objectName: "cameraNameLine"; text: cameraCell.modelData.displayName; color: theme.text; font.bold: true; font.pixelSize: 15; elide: Text.ElideRight; Layout.fillWidth: true; Layout.preferredHeight: 22 }
           // Under the name (owner 2026-12-16): the ID and the firmware, small and grey («CDA2F2 · Uhiles 2.1.27»).
           Text {
            objectName: "cameraCodeLine"
            readonly property string code: cameraCell.modelData.code || ""
            readonly property string firmware: (connectionsRuntime.cameraFacts[cameraCell.cameraId] || {}).firmware || ""
            // Kept while the version is not read yet: the line's place is always there.
            text: [code !== cameraCell.modelData.displayName ? code : "", firmware].filter(function(x) { return x !== "" }).join(" · ")
            color: theme.textDim
            font.pixelSize: 13
            elide: Text.ElideRight; Layout.fillWidth: true; Layout.preferredHeight: 18
           }
           // The third line: a slot of one height, one message at a time (owner 2026-12-16: the card never changes size).
           // Who flies it now, else the update, else the firewall, else the missing flight controller, else who added it.
           Item {
            id: statusSlot
            Layout.fillWidth: true
            Layout.preferredHeight: 22
            readonly property bool flying: cameraCell.flyingBy !== ""
            readonly property var block: root.prepareBlock(cameraCell.cameraId)
            readonly property bool prepare: !flying && ((root.updatingNow(cameraCell.cameraId) && cameraAdd.phase === "failed")
                                            || (!!block.state && block.state !== "update" && !root.updatingNow(cameraCell.cameraId)))
            readonly property bool udp: !flying && !prepare && typeof videoFirewall !== "undefined" && videoFirewall !== null && typeof udpCheck !== "undefined" && udpCheck !== null
                                        && cameraCell.cameraId === devicesModel.activeId && (videoFirewall.state === "blocked" || videoFirewall.state === "blocked-again" || (videoFirewall.state === "busy" && udpCheck.state === "blocked"))
            readonly property bool noFc: !flying && !prepare && !udp && typeof fcLink !== "undefined" && fcLink !== null && !block.state && !(fcLink.text, fcLink.hasFcFor(cameraCell.cameraId))
            // Group cameras: who added it, and who flies it now (then it is locked for the others).
            Text {
             objectName: "cameraAddedBy"
             anchors.left: parent.left; anchors.right: parent.right
             visible: text !== "" && (statusSlot.flying || !(statusSlot.prepare || statusSlot.udp || statusSlot.noFc))
             text: cameraCell.flyingBy ? "Летить: " + cameraCell.flyingBy : (cameraCell.modelData.addedBy ? "додав: " + cameraCell.modelData.addedBy : "")
             color: cameraCell.flyingBy ? theme.warn : theme.textFaint
             font.pixelSize: 12; font.bold: cameraCell.flyingBy !== ""
             elide: Text.ElideRight
            }
            // No flight controller found for this camera: a warning only, the camera still flies (owner, 2026-12-05).
            Text {
             objectName: "cameraNoFc"
             anchors.left: parent.left; anchors.right: parent.right
             visible: statusSlot.noFc
             text: "⚠ Польотник не видно: політ без телеметрії"
             color: theme.warn
             font.pixelSize: 12
             elide: Text.ElideRight
             HoverHint { text: "Станція ще не знайшла польотник цієї камери. Летіти можна, але без батареї, GPS і висоти на екрані. Камера шукає польотник сама під час увімкнення: підключіть його й перезапустіть камеру; чому не знайдено — ⚙ → «Польотник»." }
            }
            // ★8 (owner, 2026-12-05): the camera's test UDP packet did not reach this PC — allowed here, on the ground.
            RowLayout {
             objectName: "cameraUdpBlocked"
             readonly property bool known: typeof videoFirewall !== "undefined" && videoFirewall !== null && typeof udpCheck !== "undefined" && udpCheck !== null
             anchors.left: parent.left; anchors.right: parent.right
             visible: statusSlot.udp
             spacing: 6
             Text {
              text: "⚠ Брандмауер не пропускає відео по UDP"
              color: theme.bad; font.pixelSize: 12; font.bold: true
              elide: Text.ElideRight; Layout.fillWidth: true
              HoverHint { text: parent.parent.known ? videoFirewall.text : "" }
             }
             Button {
              objectName: "cameraUdpAllow"
              text: videoFirewall && videoFirewall.state === "busy" ? "Чекаю «Так»…" : "Дозволити"
              enabled: videoFirewall && videoFirewall.state !== "busy"
              font.pixelSize: 11; implicitHeight: 22; topPadding: 0; bottomPadding: 0
              onClicked: videoFirewall.allow()
              HoverHint { text: "Станція сама дозволить цій програмі вхідний UDP у брандмауері Windows. Windows спитає один раз — натисніть «Так». Потім станція знову перевірить пробним пакетом." }
             }
            }
            // «Підготовка камери» before the flight: «Готую камеру…» or, in red, why it did not work.
            Text {
             objectName: "cameraPrepareState"
             anchors.left: parent.left; anchors.right: parent.right
             readonly property var block: statusSlot.block
             readonly property bool updating: root.updatingNow(cameraCell.cameraId)
             readonly property bool failed: updating && cameraAdd.phase === "failed"
             // While the update runs the card shows only a spinner (owner 2026-12-09 «Б»); a failure keeps its reason.
             // A firmware update is offered by the blue button alone (owner 2026-12-15): no text under the name.
             visible: statusSlot.prepare
             text: failed ? "Оновлення прошивки: " + cameraAdd.text : (block.text || "")
             color: block.problem ? theme.bad : theme.warn
             font.pixelSize: 12
             elide: Text.ElideRight
             HoverHint { text: parent.text }
            }
           }
          }
          // Every kind of connection is always shown; only the ones that answer are lit (green),
          // the chosen one is framed.
          Repeater {
           model: connectionsRuntime.types
           delegate: Button {
            id: chip
            required property var modelData
            readonly property var status: (connectionsRuntime.statuses[cameraCell.cameraId] || {})[modelData.key] || ({})
            readonly property bool chosen: cameraCell.selectedKind === modelData.key
            readonly property bool answers: status.state === "available"
            objectName: "connection-" + modelData.key
            Layout.preferredWidth: 32; Layout.preferredHeight: 32
            Layout.minimumWidth: 32; Layout.maximumWidth: 32
            enabled: status.state !== "unsupported"
            readonly property string label: connectionsRuntime.labelFor(cameraCell.cameraId, modelData.key) || modelData.label
            Accessible.name: label
            onClicked: {
             if (modelData.key === "cloud" && connectionsRuntime.wireguardFor(cameraCell.cameraId)) {
              // Our firmware: the group's WireGuard hub on this PC (one «Так» from Windows the first time).
              if (typeof wireguardHub !== "undefined" && wireguardHub !== null && wireguardHub.state === "absent" && wireguardHub.canInstall) wireguardHub.install()
              connectionsRuntime.select(cameraCell.cameraId, "cloud")
             } else if (modelData.key === "static" && status.state === "unconfigured") {
              // The station finds the pilot's white address and opens the port itself.
              connectionsRuntime.bindThisNetwork(cameraCell.cameraId)
              connectionsRuntime.select(cameraCell.cameraId, "static")
             } else if (modelData.needsAddress && status.state === "unconfigured") cameraSettings.show(cameraCell.modelData, modelData.key)
             else connectionsRuntime.select(cameraCell.cameraId, modelData.key)
            }
            ToolTip.visible: hovered; ToolTip.delay: 400
            ToolTip.text: chip.label + (status.label ? ": " + status.label : "") + (chosen ? " — вибрано для польоту" : (answers ? " — натисніть, щоб летіти через це з’єднання" : "")) + (modelData.hint ? "\n" + modelData.hint : "")
            background: Rectangle {
             radius: 8
             color: chip.answers ? theme.okTint : (chip.hovered ? theme.hover : "transparent")
             border.color: chip.chosen ? theme.accent : (chip.answers ? theme.ok : "transparent")
             border.width: chip.chosen ? 2 : 1
            }
            contentItem: Item {
             SidebarIcon {
              anchors.centerIn: parent; width: 18; height: 18
              kind: chip.modelData.key
              color: chip.answers ? theme.ok : theme.lineStrong
             }
            }
           }
          }
          // The firmware update running: only a spinner; hover = what it is, click = the window with the steps.
          Item {
           Layout.preferredWidth: 32; Layout.preferredHeight: 32
           Layout.minimumWidth: 32; Layout.maximumWidth: 32
          BusyIndicator {
           id: updatingSpinner
           anchors.centerIn: parent
           width: 30; height: 30
           objectName: "cameraUpdating"
           palette.dark: theme.warn
           visible: root.updatingNow(cameraCell.cameraId) && cameraAdd.phase !== "failed" && cameraAdd.phase !== "confirm"
           running: visible
           HoverHint { delay: 400; text: "Оновлюю прошивку камери — не вимикайте її. Натисніть, щоб побачити кроки." }
           TapHandler { onTapped: cameraAdd.show() }
          }
          // A newer firmware for this camera (owner 2026-12-16): the gear turns amber and the update is done ONLY in
          // the camera's settings («Оновити прошивку»); the gear opens them right there.
          Button {
           id: gearButton
           objectName: "cameraSettings"
           readonly property bool updatePending: root.firmwareUpdate(cameraCell.cameraId) && !root.updatingNow(cameraCell.cameraId)
           flat: true
           anchors.fill: parent
           visible: !updatingSpinner.visible
           onClicked: cameraSettings.show(cameraCell.modelData, updatePending ? "update" : "")
           Accessible.name: "Налаштування камери"
           ToolTip.visible: hovered; ToolTip.delay: 400; ToolTip.text: updatePending ? "Є оновлення — відкрийте налаштування" : "Налаштування камери"
           contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: "gear"; color: gearButton.updatePending ? theme.warn : theme.textDim } }
          }
          }
          // The ONE main button of the card: «▶ Політ». While the camera's firmware is older than the station's it is
          // grey (no flight with an outdated camera); a click opens the settings at «Оновити прошивку» (owner 2026-12-16:
          // the update only there). A failed update keeps its ONE action («Спробувати ще раз») here.
          PrimaryButton {
           id: mainButton
           objectName: "cameraFly"
           big: false
           readonly property bool updatePending: root.firmwareUpdate(cameraCell.cameraId)
           readonly property bool updating: root.updatingNow(cameraCell.cameraId)
           readonly property bool failedUpdate: updating && cameraAdd.phase === "failed" && cameraAdd.actionText !== ""
           // "update" = a failed update's retry; "busy" = the update runs (spinner beside); "fly" = the flight button.
           readonly property string mode: failedUpdate ? "update" : (updating ? "busy" : "fly")
           // Flight waits for the update: grey, but a click still leads to the update in the settings.
           readonly property bool waitsUpdate: mode === "fly" && updatePending
           readonly property bool live: waitsUpdate || mode === "update" || (mode === "fly" && root.canFly(cameraCell.cameraId))
           text: failedUpdate ? cameraAdd.actionText : (mode === "busy" ? "Оновлюю…" : "▶  Політ")
           font.pixelSize: 14
           // One width for all its words («▶ Політ», «Оновлюю…», «Спробувати ще раз»).
           Layout.preferredWidth: 164; Layout.minimumWidth: 164; Layout.maximumWidth: 164
           implicitHeight: 32
           enabled: cameraCell.flyingBy === "" && live
           Accessible.name: mode === "fly" ? "Політ" : text
           // Update: one question, then the station flashes the camera by itself. Flight: the unchecked items, if any,
           // are shown first (owner 2026-12-15); the flight screen opens at once, the silent check's problems show on the bar.
           onClicked: waitsUpdate ? cameraSettings.show(cameraCell.modelData, "update") : (mode === "update" ? cameraAdd.act() : root.requestFlight(cameraCell.cameraId))
           background: Rectangle {
            radius: theme.radius
            color: !mainButton.enabled || mainButton.waitsUpdate ? theme.surface2 : (mainButton.failedUpdate ? (mainButton.hovered ? Qt.lighter(theme.bad, 1.1) : theme.bad)
             : (mainButton.mode === "update" ? (mainButton.hovered ? Qt.lighter(theme.warn, 1.1) : theme.warn) : (mainButton.hovered ? Qt.lighter(theme.ok, 1.1) : theme.ok)))
            border.color: mainButton.enabled && !mainButton.waitsUpdate ? "transparent" : theme.line
           }
           contentItem: Text {
            text: mainButton.text
            font: mainButton.font
            color: !mainButton.enabled || mainButton.waitsUpdate ? theme.textFaint : (mainButton.mode === "update" ? "#101418" : "white")
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
           }
           HoverHint { text: cameraCell.flyingBy ? "На цьому пристрої зараз летить " + cameraCell.flyingBy + "." : (mainButton.waitsUpdate ? "Спершу оновіть камеру в ⚙" : (mainButton.mode === "update" ? "" : "Політ. " + root.flyHint(cameraCell.cameraId))) }
          }
         }
        }
       }
      }
    }

    // No devices yet: what is needed; "+ Додати пристрій" is above.
    Item {
     visible: devicesModel.homeItems.length === 0
     Layout.fillWidth: true
     Layout.fillHeight: true
     Rectangle {
      objectName: "homeEmptyCard"
      anchors.centerIn: parent
      width: Math.min(parent.width, 620)
      height: emptyColumn.implicitHeight + 56
      radius: 14
      color: theme.surface
      border.color: theme.line
      ColumnLayout {
       id: emptyColumn
       anchors.fill: parent
       anchors.margins: 28
       spacing: 12
       Text { Layout.alignment: Qt.AlignHCenter; text: "◉"; color: theme.textFaint; font.pixelSize: 40 }
       Text {
        Layout.alignment: Qt.AlignHCenter
        text: devicesModel.pendingCount ? "Камера проходить перевірку" : (devicesModel.archivedItems.length ? "Усі пристрої в архіві" : "Пристроїв ще не додано")
        color: theme.text; font.pixelSize: 21; font.bold: true
       }
       Text {
        Layout.fillWidth: true
        text: devicesModel.pendingCount
         ? "На головний екран пристрій потрапить після підтвердження прошивки та відео."
         : "Увімкніть пристрій у тій самій мережі, що й цей комп’ютер. Натисніть «＋ Додати пристрій» — станція знайде його сама."
        color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
       }
      }
     }
    }
   }
  }
 }

 Rectangle {
  anchors.fill: parent
  visible: root.menuOpen
  color: theme.scrim
  z: 10
  MouseArea { anchors.fill: parent; onClicked: root.menuOpen = false }
 }

 Rectangle {
  id: drawer
  objectName: "mainMenuDrawer"
  z: 11
  visible: root.menuOpen
  anchors.top: parent.top
  anchors.right: parent.right
  anchors.topMargin: 84
  anchors.rightMargin: 20
  width: Math.min(400, root.width - 40)
  height: Math.min(drawerContent.implicitHeight + 28, root.height - 104)
  radius: 14
  color: theme.surface
  border.color: theme.lineStrong
  clip: true

  Flickable {
   id: drawerScroll
   anchors.fill: parent
   anchors.margins: 14
   contentHeight: drawerContent.implicitHeight
   clip: true
   boundsBehavior: Flickable.StopAtBounds
   ScrollBar.vertical: ScrollBar { policy: drawerScroll.contentHeight > drawerScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }

   ColumnLayout {
    id: drawerContent
    width: drawerScroll.width - theme.scrollGutter
    spacing: 6
    Text { text: "МЕНЮ"; color: theme.textDim; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1; Layout.bottomMargin: 2 }
    Repeater {
     model: root.menuItems
     delegate: Button {
      required property var modelData
      objectName: "menu-" + modelData.action
      Layout.fillWidth: true
      Layout.preferredHeight: 62
      flat: true
      onClicked: root.activateMenuItem(modelData.action)
      background: Rectangle { radius: 10; color: parent.down ? theme.pressed : (parent.hovered ? theme.hover : "transparent") }
      contentItem: RowLayout {
       spacing: 14
       Rectangle {
        Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: 9
        color: theme.surface2
        border.color: theme.line
        Text { anchors.centerIn: parent; text: modelData.glyph; color: theme.text; font.pixelSize: 17; font.bold: true }
        Rectangle { visible: modelData.badge === true; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: -3; width: 12; height: 12; radius: 6; color: theme.ok; border.color: theme.surface; border.width: 2 }
       }
       ColumnLayout {
        Layout.fillWidth: true
        spacing: 1
        Text { text: modelData.label; color: theme.text; font.pixelSize: 16; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
        Text { text: modelData.detail; color: theme.textDim; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
       }
       Text { text: "›"; color: theme.textDim; font.pixelSize: 22 }
      }
     }
    }
   }
  }
 }

 ArchiveDialog { id: archiveDialog }

 // Shown by «▶ Політ» only when the station sees something not ready (owner 2026-12-15), in the approved window
 // design (docs/design/windows-concept). The width comes from the text (unwrapped, so no binding loop) within
 // 400…520 and never wider than the screen.
 Dialog {
  id: preflightGate
  objectName: "preflightGate"
  modal: true
  anchors.centerIn: Overlay.overlay
  closePolicy: Popup.NoAutoClose
  property string deviceId: ""
  property var gaps: []
  padding: 12
  width: Math.min(Math.max(400, Math.min(520, preflightBody.implicitWidth + 2 * padding)), Overlay.overlay ? Overlay.overlay.width - 24 : 520)
  background: Rectangle { color: theme.winBg; border.color: theme.winBorderStrong; border.width: 1; radius: 12 }
  contentItem: ColumnLayout {
   id: preflightBody
   spacing: 8
   WindowHeader { icon: "alert-triangle"; title: "Перед польотом"; closeName: "preflightClose"; onCloseRequested: preflightGate.close() }
   VerdictCard { level: "warn"; title: "Станція бачить, що не все готове" }
   ColumnLayout {
    Layout.fillWidth: true
    spacing: 0
    Repeater {
     model: preflightGate.gaps
     delegate: ListRow { required property string modelData; required property int index; objectName: "preflightGap"; leadLevel: "warn"; name: modelData; wrap: true; topLine: index > 0 }
    }
   }
   RowLayout {
    Layout.fillWidth: true
    Layout.topMargin: 4
    spacing: 8
    Item { Layout.fillWidth: true }
    WindowButton { objectName: "preflightCancel"; text: "Скасувати"; implicitHeight: 38; Layout.minimumWidth: 112; onClicked: preflightGate.close() }
    WindowButton {
     objectName: "preflightGo"
     text: "Летіти"
     warning: true
     implicitHeight: 38
     Layout.minimumWidth: 112
     onClicked: { var id = preflightGate.deviceId; preflightGate.close(); root.connectDevice(id) }
    }
   }
  }
 }

 CameraSettingsDialog {
  id: cameraSettings
 }

 Component.onCompleted: updater.check()
 // Look for a new version every 10 minutes, so the button appears without restarting the station;
 // a failed look (no internet yet at start) or a failed download is tried again too.
 Timer {
  interval: 10 * 60 * 1000; repeat: true; running: true
  onTriggered: if (!updater.busy && (updater.updateState === "current" || updater.updateState === "idle" || updater.updateState === "error")) updater.check()
 }
 // Moving to another server restarts the station with that server's cameras and settings.
 Popup {
  id: serverSwitch
  objectName: "serverSwitch"
  property var target: ({})
  property bool forSettings: false
  function ask(server, settings) { target = server; forSettings = settings; serversPopup.close(); open() }
  modal: true
  // A question: only its buttons answer it, never a click outside or Esc (owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  anchors.centerIn: Overlay.overlay
  width: Math.min(440, root.width - 40)
  padding: 20
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: theme.radius }
  contentItem: ColumnLayout {
   spacing: 12
   Text { text: "Перейти на «" + (serverSwitch.target.name || "") + "»?"; color: theme.text; font.bold: true; font.pixelSize: 17; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Text {
    text: (serverSwitch.forSettings ? "Налаштування сервера відкриваються на ньому самому. " : "")
          + "Станція перезапуститься з пристроями й налаштуваннями цього сервера (акаунт «" + (serverSwitch.target.callsign || "") + "»)."
    color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    Layout.alignment: Qt.AlignRight
    spacing: 8
    Button { text: "Скасувати"; flat: true; onClicked: serverSwitch.close() }
    Button { objectName: "serverSwitchConfirm"; text: "Перейти"; onClicked: { serverSwitch.close(); account.switchTo(serverSwitch.target.id) } }
   }
  }
 }
 // Deleting a server from the list; the station stays where it is (no restart).
 Popup {
  id: serverRemove
  objectName: "serverRemovePopup"
  property var target: ({})
  property string error: ""
  function ask(server) { target = server; error = ""; serversPopup.close(); open() }
  readonly property string mode: target.mode || ""
  modal: true
  // A question: only its buttons answer it, never a click outside or Esc (owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  anchors.centerIn: Overlay.overlay
  width: Math.min(460, root.width - 40)
  padding: 20
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: theme.radius }
  contentItem: ColumnLayout {
   spacing: 12
   Text {
    text: (serverRemove.mode === "member" ? "Вийти з групи «" : (serverRemove.mode === "owner" ? "Видалити групу «" : "Видалити сервер «")) + (serverRemove.target.name || "") + "»?"
    color: theme.text; font.bold: true; font.pixelSize: 17; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    text: serverRemove.mode === "owner"
          ? "Група зникне для всіх її пілотів, їхні станції відключаться від хаба WireGuard цього ПК. Пристрої й налаштування цього сервера станція прибере. Ви лишаєтесь на поточному сервері."
          : (serverRemove.mode === "member"
             ? "Станція вийде з мережі групи й прибере цей сервер зі списку. Повернутися можна лише з новим кодом запрошення. Ви лишаєтесь на поточному сервері."
             : "Пристрої й налаштування цього сервера станція прибере. Ви лишаєтесь на поточному сервері.")
    color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text { visible: serverRemove.error !== ""; text: serverRemove.error; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    Layout.alignment: Qt.AlignRight
    spacing: 8
    Button { text: "Скасувати"; flat: true; onClicked: serverRemove.close() }
    Button {
     objectName: "serverRemoveConfirm"
     text: serverRemove.mode === "member" ? "Вийти з групи" : "Видалити"
     onClicked: {
      if (groupServer.removeServer(serverRemove.target.id)) serverRemove.close()
      else serverRemove.error = "Не вдалося. Під час польоту сервери не видаляються; спробуйте ще раз."
     }
     background: Rectangle { radius: theme.radius; color: parent.hovered ? Qt.darker(theme.bad, 1.1) : theme.bad }
     contentItem: Text { text: parent.text; font.bold: true; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
  }
 }
 // Moving to another account: its password (when it has one), then the station restarts.
 Popup {
  id: accountSwitch
  objectName: "accountSwitch"
  property var target: ({})
  property bool forSettings: false
  property string error: ""
  function ask(person, settings) {
   target = person; forSettings = settings; error = ""; switchPassword.text = ""
   accountsPopup.close(); open()
   if (person.hasPassword) switchPassword.forceActiveFocus()
  }
  function go() {
   error = account.switchAccount(target.id, switchPassword.text)
   switchPassword.text = ""
   if (error === "") close()
  }
  modal: true
  // A question: only its buttons answer it, never a click outside or Esc (owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  anchors.centerIn: Overlay.overlay
  width: Math.min(440, root.width - 40)
  padding: 20
  onClosed: switchPassword.text = ""
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: theme.radius }
  contentItem: ColumnLayout {
   spacing: 12
   Text { text: "Перейти на акаунт «" + (accountSwitch.target.callsign || "") + "»?"; color: theme.text; font.bold: true; font.pixelSize: 17; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Text {
    text: (accountSwitch.forSettings ? "Налаштування акаунта відкриваються в ньому самому. " : "")
          + "Станція перезапуститься з його серверами й налаштуваннями."
    color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   TextField {
    id: switchPassword
    objectName: "accountSwitchPassword"
    visible: accountSwitch.target.hasPassword === true
    echoMode: TextInput.Password
    placeholderText: "Пароль акаунта"
    maximumLength: 128
    Layout.fillWidth: true
    onAccepted: accountSwitch.go()
   }
   Text { visible: accountSwitch.error !== ""; text: accountSwitch.error; color: theme.bad; font.pixelSize: 13 }
   RowLayout {
    Layout.alignment: Qt.AlignRight
    spacing: 8
    Button { text: "Скасувати"; flat: true; onClicked: accountSwitch.close() }
    Button { objectName: "accountSwitchConfirm"; text: "Перейти"; onClicked: accountSwitch.go() }
   }
  }
 }
}
