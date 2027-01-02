import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Home before flight: my cameras. Each card shows whether the camera is ready, its connections
// (the ones that answer are highlighted; the network is chosen in the camera's ⚙) and one action, "Політ", which opens
// the flight screen (the silent preflight check shows on the flight bar). Cameras that do not answer fold into "Не в мережі".
Item {
 id: root
 signal openDevices()
 signal openUpdate()
 signal openBackup()
 signal openFlights()
 signal openStationSettings()
 signal openWhatsNew()
 signal openInstructions()
 signal openHotkeys()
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
 // "online" (it answers), "checking" (just started, not heard yet), "restarting" (the station itself
 // restarts it and it is due back: calm, never «Не в мережі») or "offline" (ConnectionsRuntime.presence).
 function cameraPresence(id) { return (connectionsRuntime.presence || {})[id] || "offline" }
 // Not heard yet = not folded away: «Не в мережі» only for those that stayed silent.
 // Those that answer stand before those still being checked.
 readonly property var onlineNow: {
  var cameras = devicesModel.homeItems
  return cameras.filter(function(x) { return ["offline", "checking"].indexOf(root.cameraPresence(x.id)) < 0 })
   .concat(cameras.filter(function(x) { return root.cameraPresence(x.id) === "checking" }))
 }
 readonly property var offlineNow: devicesModel.homeItems.filter(function(x) { return root.cameraPresence(x.id) === "offline" })
 // The same cameras keep their cards: a new list, equal or not, builds every card anew, and «connectionsRuntime» tells of
 // its statuses in every change of a flight (20-30 ms of the screen's thread, also while this page is hidden).
 property var onlineCameras: []
 property var offlineCameras: []
 function sameCameras(a, b) {
  var flat = function(list) { return JSON.stringify(list, function(key, value) { return ["active", "lastObservedAt", "lastSeenAddress"].indexOf(key) >= 0 ? undefined : value }) }
  return flat(a) === flat(b)
 }
 onOnlineNowChanged: if (!sameCameras(onlineNow, onlineCameras)) onlineCameras = onlineNow
 onOfflineNowChanged: if (!sameCameras(offlineNow, offlineCameras)) offlineCameras = offlineNow
 // «нове» on «Що нового»: a version whose notes the pilot has not opened from this screen (remembered on this PC).
 readonly property string newestVersion: ["available", "download", "ready"].indexOf(updater.updateState) >= 0 && updater.availableVersion
                                         ? updater.availableVersion : updater.currentVersion
 readonly property bool notesUnread: typeof uiPreferences !== "undefined" && uiPreferences !== null && (uiPreferences.ui.whatsNewSeen || "") !== newestVersion
 onOpenWhatsNew: if (typeof uiPreferences !== "undefined" && uiPreferences !== null) uiPreferences.remember("whatsNewSeen", newestVersion)
 readonly property var menuItems: [
  {label: "Що нового", detail: updater.updateState === "available" ? "Вийшла версія " + updater.availableVersion : "Історія версій", icon: "sparkles", action: "whatsnew", section: "main", badge: root.notesUnread},
  {label: "Польотні логи", detail: "Польоти, відео, звіти", icon: "list", action: "flights", section: "main"},
  {label: "Налаштування станції", detail: "Пульт, OSD, відео, запис, трансляція", icon: "settings", action: "station", section: "main"},
  {label: "Інструкції", detail: "Крок за кроком", icon: "book", action: "instructions", section: "main"},
  {label: "Гарячі клавіші", detail: "Усі клавіші (F1)", icon: "keyboard", action: "hotkeys", section: "main"},
 ]

 // A camera with newer firmware: an amber ⚙ on its card, the update in its settings (owner 2026-12-16). The station reads the
 // official catalog by itself in the background: at the start and every 6 hours.


 function canEnterFpv(deviceId) {
  if (!deviceId) return false
  // Taken once: QML reads the whole list of Python again for every element of a list property (devices.archivedList).
  var items = devicesModel.items, streams = devicesModel.streams
  return items.some(function(x) { return x.id === deviceId }) && streams.some(function(x) { return x.device_id === deviceId && x.enabled === true })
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
 function prepareBlock(deviceId) { return prepareKnown && deviceId ? (cameraPrepare.states, devicesModel.items, devicesModel.activeId, cameraPrepare.blockFor(deviceId)) : ({}) }
 // A camera of ours on an older build of the pinned family (owner, 2026-12-07 «Б»): stays here, flight waits,
 // the update only in the camera's ⚙ (cameraAdd.update: one question, then the network flash and «Підготовка»).
 readonly property bool addKnown: typeof cameraAdd !== "undefined" && cameraAdd !== null
 function firmwareUpdate(deviceId) { return prepareBlock(deviceId).state === "update" }
 function updatingNow(deviceId) {
  return addKnown && deviceId !== "" && cameraAdd.updating && cameraAdd.deviceId === deviceId &&
   ["confirm", "flash", "reboot", "prepare", "video", "trial", "claim", "reset", "adapter", "failed"].indexOf(cameraAdd.phase) >= 0
 }
 function canFly(deviceId) { return !updater.updateRequired && cameraPresence(deviceId) === "online" && !prepareBlock(deviceId).state && canEnterFpv(deviceId) && connectionReady(deviceId) }
 // The kinds of connection in this camera's order («Авто» tries the first first; the ⚙ ↑↓ change it).
 function typesInOrder(deviceId) {
  var types = connectionsRuntime.types || []
  var order = typeof connectionsRuntime.linkPrefsFor === "function" ? ((connectionsRuntime.statuses, connectionsRuntime.linkPrefsFor(deviceId)).order || []) : []
  var rank = function(t) { var i = order.indexOf(t.key); return i < 0 ? order.length + types.indexOf(t) : i }
  return types.slice().sort(function(a, b) { return rank(a) - rank(b) })
 }
 // One short word under the name, so the card says why «▶» is grey without a hover (owner audit 2.3/2.5).
 function flyReason(deviceId) {
  if (updater.updateRequired) return "Оновіть станцію"
  var presence = cameraPresence(deviceId)
  if (presence === "offline") return "Не в мережі"
  if (presence === "checking") return "Перевіряю…"
  if (presence === "restarting" && !updatingNow(deviceId)) return "Перезапускається…"
  if (updatingNow(deviceId)) return "Оновлюю камеру"
  if (firmwareUpdate(deviceId)) return "Оновіть камеру ⚙"
  if (prepareBlock(deviceId).state) return prepareBlock(deviceId).state === "waiting" ? "Перевіряю прошивку…" : ""
  if (!canEnterFpv(deviceId)) return "Немає відео"
  if (!(connectionsRuntime.selected[deviceId] || "")) return "Виберіть мережу ⚙"
  if (!connectionReady(deviceId)) return "Мережа недоступна"
  return "Готова"
 }
 function flyHint(deviceId) {
  if (updater.updateRequired) return "Ця версія станції надто стара: спершу оновіть її до " + updater.requiredVersion + "."
  if (cameraPresence(deviceId) === "checking") return "Перевіряю, чи увімкнена камера…"
  if (cameraPresence(deviceId) === "offline") return "Камера не в мережі."
  if (cameraPresence(deviceId) === "restarting") return "Камера повернеться сама приблизно за хвилину."
  if (prepareBlock(deviceId).text) return prepareBlock(deviceId).text
  if (!canEnterFpv(deviceId)) return "Для камери ще не налаштовано відео."
  if (!(connectionsRuntime.selected[deviceId] || "")) return "Спершу виберіть мережу в ⚙ камери."
  if (!connectionReady(deviceId)) return "Вибрана мережа зараз недоступна."
  return "Відкрити відео й перейти до польоту."
 }
 // «▶ Політ» starts the flight at once (owner 2026-12-16: «прибери вікно» — no «Перед польотом» window); what is
 // unready stays visible in the windows' verdicts and tiles. An outdated camera still blocks the flight (canFly).
 function requestFlight(deviceId) {
  if (!canFly(deviceId)) return
  connectDevice(deviceId)
 }
 function seenWords(id, looked) { var at = devicesModel.seenAt(id); return at ? " · " + root.lastSeenText(at) : "" }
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
  else if (action === "station") openStationSettings()
  else if (action === "instructions") openInstructions()
  else if (action === "hotkeys") openHotkeys()
 }


 Rectangle { anchors.fill: parent; color: theme.bg }
 // The open «☰» menu takes the keyboard focus (Tab walks its items, Esc closes it: HotkeyList promises «Esc закриває відкрите вікно»).
 onMenuOpenChanged: if (menuOpen) drawer.forceActiveFocus()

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
    PlainText { objectName: "homeStationName"; text: "FPV Uhyliant"; color: theme.text; font.pixelSize: 20; font.bold: true; font.letterSpacing: 1 }
    // «Станція (розробка)»: the window has no system title bar, so the header says which code runs.
    readonly property string devStation: typeof appDevStation !== "undefined" ? appDevStation : ""
    PlainText { text: "НАЗЕМНА СТАНЦІЯ  ·  " + (parent.devStation ? "(розробка) " + parent.devStation : "v" + updater.currentVersion); color: parent.devStation ? theme.warn : theme.textDim; font.pixelSize: 12 }
   }
   // A new version downloads by itself, never in flight (owner 2026-12-10): the progress, then one button
   // «Перезапустити й оновити» + «Що нового». The bar under the words (owner, 2026-12-04).
   ColumnLayout {
    objectName: "homeUpdateProgress"
    visible: updater.updateState === "download" || updater.updateState === "available"
    spacing: 4
    // Long words never push the buttons off a 1024 px window: the line shrinks and is cut with «…» (audit 2.9).
    Layout.fillWidth: true; Layout.maximumWidth: 360; Layout.minimumWidth: 0
    PlainText {
     id: updateProgressText
     // Cut in the middle while it downloads: the percent stays.
     Layout.fillWidth: true; elide: updater.updateState === "download" ? Text.ElideMiddle : Text.ElideRight
     text: updater.updateState === "available" ? "Є " + updater.availableVersion + " · завантажу після польоту"
           : "Оновлення до " + updater.availableVersion + ": " + updater.progress + "%"
     color: theme.text; font.pixelSize: 14; font.bold: true
    }
    ProgressBar { visible: updater.updateState === "download"; from: 0; to: 100; value: updater.progress; Layout.fillWidth: true }
   }
   RowLayout {
    objectName: "homeUpdateReady"
    visible: updater.updateState === "ready"
    spacing: 6
    Layout.fillWidth: true; Layout.preferredWidth: 420; Layout.maximumWidth: 420; Layout.minimumWidth: 0
    // A narrow window: the short word alone, whole and not under «Акаунти»; «Що нового» is in the menu too.
    TextMetrics { id: restartWords; font: updateRestart.font; text: "⟳  Перезапустити й оновити" }
    readonly property bool roomy: width >= restartWords.width + updateRestart.leftPadding + updateRestart.rightPadding + spacing + updateNotes.implicitWidth + 2
    Button {
     id: updateRestart
     objectName: "homeUpdateRestart"
     text: parent.roomy ? restartWords.text : "Оновити"
     Accessible.name: "Перезапустити й оновити"
     Layout.minimumWidth: 0; Layout.maximumWidth: implicitWidth; Layout.fillWidth: true
     font.pixelSize: 15; font.bold: true
     Layout.preferredHeight: theme.target
     onClicked: updater.install()
     background: Rectangle { radius: theme.radius; color: parent.hovered ? Qt.lighter(theme.ok, 1.15) : theme.ok; border.color: theme.text; border.width: parent.visualFocus ? 3 : 0 }
     contentItem: PlainText { text: parent.text; font: parent.font; elide: Text.ElideRight; color: theme.dark ? "#06200f" : "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
     HoverHint { text: "Оновлення " + updater.availableVersion + " завантажене. Станція закриється, встановить нову версію і відкриється знову." }
    }
    Button {
     id: updateNotes
     objectName: "homeUpdateNotes"
     visible: parent.roomy
     text: "Що нового"; flat: true
     Accessible.name: text
     Layout.preferredHeight: theme.target
     onClicked: root.openWhatsNew()
     HoverHint { text: "Що змінилося у версії " + updater.availableVersion + "." }
    }
   }
   RowLayout {
    objectName: "homeUpdateFailed"
    visible: updater.updateState === "error" && updater.availableVersion !== ""
    spacing: 8
    Layout.maximumWidth: 360; Layout.minimumWidth: 0
    PlainText { Layout.fillWidth: true; elide: Text.ElideRight; text: "Оновлення: спробую ще"; color: theme.warn; font.pixelSize: 14; font.bold: true }
    Button { objectName: "homeUpdateDetails"; text: "Деталі"; Accessible.name: "Деталі оновлення"; flat: true; Layout.preferredHeight: theme.target; onClicked: root.openUpdate() }
   }
   Item { Layout.fillWidth: true }
   // Accounts: the pilots of this station; moving to another one asks for its password.
   Button {
    id: accountsButton
    objectName: "homeAccounts"
    Accessible.name: "Акаунти: " + (account.callsign || "Акаунт")
    Layout.preferredHeight: theme.target
    Layout.maximumWidth: 220
    font.pixelSize: 15
    enabled: !account.inFlight
    onClicked: accountsPopup.opened ? accountsPopup.close() : accountsPopup.open()
    contentItem: RowLayout {
     spacing: 8
     SidebarIcon { Layout.preferredWidth: 18; Layout.preferredHeight: 18; kind: "pilot"; color: theme.text }
     PlainText { text: account.callsign || "Акаунт"; color: theme.text; font: accountsButton.font; elide: Text.ElideRight; Layout.maximumWidth: 140 }
     PlainText { text: accountsPopup.opened ? "▴" : "▾"; color: theme.textDim; font.pixelSize: 12 }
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
        border.color: activeFocus ? theme.text : (modelData.active ? theme.accent : "transparent")
        border.width: activeFocus ? 2 : 1
        // Tab reaches the row, Enter/Space does what the click does (audit 2.7).
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: modelData.callsign + (modelData.active ? ", активний" : "")
        function activate() { if (!modelData.active) accountSwitch.ask(modelData, false) }
        Keys.onReturnPressed: activate()
        Keys.onEnterPressed: activate()
        Keys.onSpacePressed: activate()
        MouseArea {
         id: accountMouse
         anchors.fill: parent
         hoverEnabled: true
         cursorShape: accountRow.modelData.active ? Qt.ArrowCursor : Qt.PointingHandCursor
         onClicked: accountRow.activate()
        }
        RowLayout {
         anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 4
         spacing: 10
         SidebarIcon { Layout.preferredWidth: 20; Layout.preferredHeight: 20; kind: "pilot"; color: accountRow.modelData.active ? theme.accent : theme.textDim }
         ColumnLayout {
          Layout.fillWidth: true
          spacing: 1
          PlainText { text: accountRow.modelData.callsign; color: theme.text; font.bold: true; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
          PlainText {
           text: (accountRow.modelData.email ? accountRow.modelData.email + " · " : "") + root.serverCountText(accountRow.modelData.serverCount)
                 + (accountRow.modelData.hasPassword ? "" : " · без пароля")
           color: accountRow.modelData.hasPassword ? theme.textDim : theme.warn
           font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true
          }
         }
         PlainText { visible: accountRow.modelData.active; text: "✓"; color: theme.accent; font.pixelSize: 16; font.bold: true }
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
       Accessible.name: "Додати акаунт"
       Layout.fillWidth: true
       Layout.preferredHeight: theme.target
       flat: true
       onClicked: { accountsPopup.close(); root.addAccount() }
       contentItem: PlainText { text: "＋  Додати акаунт"; color: theme.accent; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignLeft; verticalAlignment: Text.AlignVCenter; leftPadding: 8 }
       HoverHint { text: "Новий пілот на цій станції: позивний, пошта, пароль. Сервери додаються потім." }
      }
     }
    }
   }
   // Servers: the group servers (and the local account) this station works with.
   Button {
    id: serversButton
    objectName: "homeServers"
    Accessible.name: "Сервери"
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
     PlainText { text: "Сервери"; color: theme.text; font: serversButton.font }
     PlainText {
      visible: text !== ""
      // The local one's long name never fits the pill: one word of it (audit E10).
      text: serversButton.current ? "· " + (serversButton.current.mode === "local" ? "Локально" : serversButton.current.name) : ""
      color: theme.textDim; font.pixelSize: 13; elide: Text.ElideRight; Layout.maximumWidth: 150
     }
     PlainText { text: serversPopup.opened ? "▴" : "▾"; color: theme.textDim; font.pixelSize: 12 }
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
        border.color: activeFocus ? theme.text : (modelData.active ? theme.accent : "transparent")
        border.width: activeFocus ? 2 : 1
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: modelData.name + (modelData.active ? ", активний" : "")
        function activate() { if (!modelData.active) serverSwitch.ask(modelData, false) }
        Keys.onReturnPressed: activate()
        Keys.onEnterPressed: activate()
        Keys.onSpacePressed: activate()
        MouseArea {
         id: rowMouse
         anchors.fill: parent
         hoverEnabled: true
         cursorShape: serverRow.modelData.active ? Qt.ArrowCursor : Qt.PointingHandCursor
         onClicked: serverRow.activate()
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
          PlainText { text: serverRow.modelData.name; color: theme.text; font.bold: true; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
          PlainText {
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
         PlainText { visible: serverRow.modelData.active; text: "✓"; color: theme.accent; font.pixelSize: 16; font.bold: true; Layout.alignment: Qt.AlignTop; Layout.topMargin: 14 }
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
          contentItem: PlainText { text: "✕"; color: parent.hovered ? theme.bad : theme.textDim; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
          HoverHint { text: serverRow.modelData.mode === "member" ? "Вийти з цієї групи — без переходу на неї" : "Видалити цей сервер — без переходу на нього" }
         }
        }
       }
      }
      Rectangle { Layout.fillWidth: true; Layout.topMargin: 2; height: 1; color: theme.line }
      Button {
       objectName: "serverAdd"
       Accessible.name: "Додати сервер"
       Layout.fillWidth: true
       Layout.preferredHeight: theme.target
       flat: true
       onClicked: { serversPopup.close(); root.addServer() }
       contentItem: PlainText { text: "＋  Додати сервер"; color: theme.accent; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignLeft; verticalAlignment: Text.AlignVCenter; leftPadding: 8 }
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
    // A Button answers Space only; Enter/Return open the menu too (bench 2.1.39: Tab reached «Меню», Enter did nothing).
    Keys.onReturnPressed: root.menuOpen = !root.menuOpen
    Keys.onEnterPressed: root.menuOpen = !root.menuOpen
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
      HoverHint { delay: 500; text: modelData.hint; below: true }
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
       border.color: parent.visualFocus ? theme.text : (modelData.icon === "power" ? theme.bad : theme.line)
       border.width: parent.visualFocus ? 3 : 1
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
    // The account's cloud needs the pilot (the letter's code, the password): a quiet line, never a window.
    Rectangle {
     objectName: "homeCloudNote"
     readonly property string note: typeof cloudAccount !== "undefined" && cloudAccount !== null ? cloudAccount.note : ""
     visible: note !== ""
     Layout.fillWidth: true
     implicitHeight: 52
     radius: 10
     color: theme.surface2
     border.color: theme.line
     RowLayout {
      anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 8
      PlainText { text: parent.parent.note; color: theme.text; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
      Button { objectName: "homeCloudOpen"; text: "Відкрити «Акаунт»"; Accessible.name: text; flat: true; onClicked: root.openAccount() }
     }
    }
    // A camera got a password of its own that only this PC holds (owner, 2026-12-05): save a copy.
    Rectangle {
     objectName: "homePasswordsUnsaved"
     // In the cloud the passwords sync by themselves: nothing to save (audit E4).
     // With no device listed there is nothing whose password a copy would hold (bench 2.1.54, empty data).
     visible: typeof dataTransfer !== "undefined" && dataTransfer !== null && dataTransfer.passwordsUnsaved
       && devicesModel.items.length > 0 && !(typeof cloudAccount !== "undefined" && cloudAccount !== null && (cloudAccount.state === "on" || cloudAccount.state === "offline"))
     Layout.fillWidth: true
     implicitHeight: 52
     radius: 10
     color: theme.warnTint
     border.color: theme.warn
     RowLayout {
      anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 8
      PlainText { text: "Нові паролі камер ще не в копії даних."; color: theme.text; font.pixelSize: 14; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
      Button { objectName: "homePasswordsSave"; text: "Зберегти копію"; Accessible.name: text; highlighted: true; onClicked: root.openBackup() }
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
     PlainText {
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
      PlainText {
       text: "Запит на приєднання до групи: " + (parent.parent.first.callsign || "") + (parent.parent.first.email ? " (" + parent.parent.first.email + ")" : "") + (groupServer.requests.length > 1 ? " · ще " + (groupServer.requests.length - 1) : "")
       color: theme.text; font.pixelSize: 14; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true
      }
      Button { objectName: "homeJoinDecline"; text: "Відхилити"; Accessible.name: "Відхилити запит до групи"; flat: true; onClicked: groupServer.decline(parent.parent.first.requestId) }
      Button { objectName: "homeJoinApprove"; text: "Погодити"; Accessible.name: "Погодити запит до групи"; onClicked: groupServer.approve(parent.parent.first.requestId) }
     }
    }
    RowLayout {
     Layout.fillWidth: true
     Layout.preferredHeight: theme.target
     spacing: 8
     PlainText { text: "МОЇ ПРИСТРОЇ"; color: theme.text; font.bold: true; font.pixelSize: 15; font.letterSpacing: 1 }
     PlainText { visible: devicesModel.homeItems.length > 0; text: devicesModel.homeItems.length; color: theme.textDim; font.pixelSize: 15; font.bold: true }
     Item { Layout.fillWidth: true }
     Button {
      objectName: "homeAddCamera"
      visible: account.hasServer || account.accounts.length === 0
      text: "＋  Додати пристрій"
      Accessible.name: "Додати пристрій"
      font.pixelSize: 15; font.bold: true
      Layout.preferredHeight: theme.target
      onClicked: root.openDevices()
      contentItem: PlainText { text: parent.text; font: parent.font; color: theme.accent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
      background: Rectangle { radius: theme.radius; color: parent.hovered ? theme.hover : "transparent"; border.color: parent.visualFocus ? theme.text : theme.accent; border.width: parent.visualFocus ? 3 : 2 }
      HoverHint { text: "Станція сама знайде пристрій у мережі, запропонує прошити й перевірить його." }
     }
     // The device archive sits right of "add camera": a compact picture with the number inside.
     Button {
      objectName: "homeArchive"
      Layout.preferredWidth: theme.target; Layout.preferredHeight: theme.target
      onClicked: archiveDialog.open()
      Accessible.name: "Архів пристроїв"
      background: Rectangle { radius: theme.radius; color: parent.hovered ? theme.hover : "transparent"; border.color: parent.visualFocus ? theme.text : theme.line; border.width: parent.visualFocus ? 2 : 1 }
      contentItem: Item {
       SidebarIcon { anchors.centerIn: parent; width: 22; height: 22; kind: "archive"; color: theme.textDim }
       Rectangle {
        visible: devicesModel.archivedItems.length > 0
        anchors.right: parent.right; anchors.top: parent.top; anchors.margins: -2
        width: Math.max(16, archiveCount.implicitWidth + 8); height: 16; radius: 8
        color: theme.surface2
        border.color: theme.line
        PlainText { id: archiveCount; anchors.centerIn: parent; text: devicesModel.archivedItems.length; color: theme.textDim; font.pixelSize: 11; font.bold: true }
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
      PlainText { text: "У акаунта «" + account.displayName + "» ще немає сервера. Камери належать серверу: додайте сервер — локальний, свій або групи."; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      Button { objectName: "homeNoServerAdd"; text: "＋  Додати сервер"; Accessible.name: "Додати сервер"; font.bold: true; Layout.preferredHeight: theme.target; onClicked: root.addServer() }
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
     // Narrow cards, the buttons right after the name (owner 2026-12-16: no empty stretch inside a card).
     readonly property int columns: Math.max(1, Math.floor(width / 370))
     readonly property int cellWidth: Math.min(370, Math.floor(width / columns))
     ColumnLayout {
      id: cameraColumn
      width: cameraScroll.width
      spacing: 0
      Flow {
       objectName: "homeOnlineCameras"
       Layout.fillWidth: true
       Repeater { model: root.onlineCameras; delegate: cameraCard }
      }
      PlainText {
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
       Accessible.name: "Не в мережі: " + root.offlineCameras.length
       font.pixelSize: 15; font.bold: true
       Layout.preferredHeight: 32
       topPadding: 0; bottomPadding: 0
       onClicked: root.showOffline = !root.showOffline
       contentItem: PlainText { text: parent.text; font: parent.font; color: theme.textDim; verticalAlignment: Text.AlignVCenter }
       HoverHint { text: "Пристрої, які зараз не відповідають. Щойно пристрій з’явиться в мережі, він сам повернеться нагору." }
      }
      Flow {
       objectName: "homeOfflineCameras"
       visible: root.showOffline
       Layout.fillWidth: true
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
       readonly property string presence: root.cameraPresence(cameraId)
       readonly property bool online: presence === "online"
       readonly property bool checking: presence === "checking"
       readonly property string flyingBy: groupServer.flights[cameraId] || ""
       width: cameraScroll.cellWidth
       // A compact card of one fixed height (owner 2026-12-16 «картки займають багато місця») and an 8 px gap.
       height: 54 + 8
       readonly property bool restarting: presence === "restarting"
       opacity: online || checking || restarting ? 1 : 0.7
       // Compact card in one line: dot, name, connection icons, settings and fly.
       Rectangle {
        objectName: "cameraCard"
        anchors.fill: parent
        anchors.rightMargin: 8
        anchors.bottomMargin: 8
        radius: 10
        color: cardHover.hovered ? theme.surface2 : theme.surface
        border.color: theme.line
        HoverHandler { id: cardHover }
        RowLayout {
         anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
         anchors.leftMargin: 10; anchors.rightMargin: 8
         spacing: 1
         Rectangle {
          Layout.preferredWidth: 10; Layout.preferredHeight: 10; radius: 5
          color: !cameraCell.online ? theme.unknown : theme.stateColor(cameraCell.modelData.health || "unknown")
          objectName: "cameraDot"
          SequentialAnimation on opacity {
           running: cameraCell.checking || cameraCell.restarting
           loops: Animation.Infinite
           alwaysRunToEnd: true
           NumberAnimation { to: 0.25; duration: 600 }
           NumberAnimation { to: 1; duration: 600 }
          }
          HoverHint { text: cameraCell.checking ? "Перевіряю, чи увімкнена камера…" : cameraCell.restarting ? "Камера повернеться сама приблизно за хвилину." : (cameraCell.modelData.healthLabel || "") + root.seenWords(cameraCell.modelData.id, connectionsRuntime.statuses) }
         }
         ColumnLayout {
          spacing: 0
          // Takes what the fixed slots leave: its words never push them (long names are cut with «…»).
          Layout.fillWidth: true; Layout.minimumWidth: 64; Layout.preferredWidth: 64; Layout.leftMargin: 5
          PlainText { objectName: "cameraNameLine"; text: cameraCell.modelData.displayName; color: theme.text; font.bold: true; font.pixelSize: 15; elide: Text.ElideRight; Layout.fillWidth: true; Layout.preferredHeight: 20; verticalAlignment: Text.AlignVCenter
           Accessible.description: root.flyReason(cameraCell.cameraId) + ". " + root.flyHint(cameraCell.cameraId)
           HoverHint { text: root.flyReason(cameraCell.cameraId) + ". " + root.flyHint(cameraCell.cameraId) } }
          // Under the name one line of one height, one message at a time: who flies it now, else the camera's
          // preparation, else the firewall; with none of these ONLY the firmware version, small and grey
          // («Uhiles 2.1.39», owner 2026-12-20: the card says the name and the version, nothing else). The status word
          // and the reason a flight is grey live in the hint and in Accessible.description; the camera ID is in the ⚙.
          Item {
           id: statusSlot
           objectName: "cameraStatusSlot"
           Layout.fillWidth: true
           Layout.preferredHeight: 18
           readonly property bool flying: cameraCell.flyingBy !== ""
           readonly property var block: root.prepareBlock(cameraCell.cameraId)
           // A camera that does not answer says nothing about preparing (owner, 2.1.31).
           readonly property bool prepare: !flying && ((root.updatingNow(cameraCell.cameraId) && cameraAdd.phase === "failed")
                                           || (cameraCell.online && !!block.text && block.state !== "update" && !root.updatingNow(cameraCell.cameraId)))
           readonly property bool restarting: !flying && !prepare && cameraCell.restarting && !root.updatingNow(cameraCell.cameraId)
           readonly property bool udp: !flying && !prepare && !restarting && typeof videoFirewall !== "undefined" && videoFirewall !== null && typeof udpCheck !== "undefined" && udpCheck !== null
                                       && cameraCell.cameraId === devicesModel.activeId && (videoFirewall.state === "blocked" || videoFirewall.state === "blocked-again" || (videoFirewall.state === "busy" && udpCheck.state === "blocked"))
           PlainText {
            objectName: "cameraCodeLine"
            readonly property string firmware: (connectionsRuntime.cameraFacts[cameraCell.cameraId] || {}).firmware || ""
            anchors.fill: parent
            verticalAlignment: Text.AlignVCenter
            visible: !(statusSlot.flying || statusSlot.prepare || statusSlot.udp || statusSlot.restarting)
            // Kept while the version is not read yet: the line's place is always there.
            text: firmware
            color: theme.textDim
            font.pixelSize: 13
            elide: Text.ElideRight
           }
           // Group cameras: who flies it now (then it is locked for the others).
           PlainText {
            objectName: "cameraFlyingBy"
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            visible: statusSlot.flying
            text: "Летить: " + cameraCell.flyingBy
            color: theme.warn
            font.pixelSize: 12; font.bold: true
            elide: Text.ElideRight
           }
           // ★8 (owner, 2026-12-05): the camera's test UDP packet did not reach this PC — allowed here, on the ground.
           RowLayout {
            objectName: "cameraUdpBlocked"
            readonly property bool known: typeof videoFirewall !== "undefined" && videoFirewall !== null && typeof udpCheck !== "undefined" && udpCheck !== null
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            visible: statusSlot.udp
            spacing: 0
            // The slot is only ~137 px wide on a 362 px card: one compact button says it all, the whole text is in the hint.
            Button {
             objectName: "cameraUdpAllow"
             text: videoFirewall && videoFirewall.state === "busy" ? "Чекаю «Так»…" : "⚠ Дозволити відео"
             enabled: videoFirewall && videoFirewall.state !== "busy"
             font.pixelSize: 11; font.bold: true; implicitHeight: 22; topPadding: 0; bottomPadding: 0; leftPadding: 6; rightPadding: 6
             Layout.maximumWidth: statusSlot.width
             onClicked: videoFirewall.allow()
             Accessible.name: text
             Accessible.description: "Windows блокує відео"
             contentItem: PlainText { text: parent.text; font: parent.font; color: parent.enabled ? theme.bad : theme.textDim; elide: Text.ElideRight; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
             HoverHint { text: "Windows блокує відео від камери (UDP). " + (parent.parent.known && videoFirewall.text ? videoFirewall.text + " " : "") + "Станція сама дозволить цій програмі вхідний UDP у брандмауері Windows. Windows спитає один раз — натисніть «Так». Потім станція знову перевірить пробним пакетом." }
            }
           }
           // The restart the station itself ordered (bench 2.1.44): calm, until the camera is back.
           PlainText {
            objectName: "cameraRestarting"
            anchors.fill: parent
            verticalAlignment: Text.AlignVCenter
            visible: statusSlot.restarting
            text: "Перезапускається…"
            color: theme.textDim
            font.pixelSize: 13
            elide: Text.ElideRight
           }
           // «Підготовка камери» before the flight: «Готую камеру…» or, in red, why it did not work.
           PlainText {
            objectName: "cameraPrepareState"
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            readonly property var block: statusSlot.block
            readonly property bool updating: root.updatingNow(cameraCell.cameraId)
            readonly property bool failed: updating && cameraAdd.phase === "failed"
            // While the update runs the card shows only a spinner (owner 2026-12-09 «Б»); a failure keeps its reason.
            // A firmware update is offered by the blue button alone (owner 2026-12-15): no text under the name.
            visible: statusSlot.prepare
            // «brief»: a short line that fits the card whole; the whole text is in the hint and in the camera's ⚙.
            readonly property string full: failed ? "Оновлення прошивки: " + cameraAdd.text : (block.text || "")
            // The station cannot log in to an added camera (another password on it): a place to type it (audit 2.1.48, A1).
            readonly property bool asksPassword: !failed && block.state === "no-access" && root.addKnown
            text: asksPassword ? "Ввести пароль ›" : (!failed && block.brief ? block.brief : full)
            color: block.problem ? theme.bad : theme.warn
            font.pixelSize: 12
            elide: Text.ElideRight
            HoverHint { text: (parent.asksPassword ? "Камера не впускає станцію. Натисніть, щоб ввести її пароль.\n" : "") + parent.full }
            TapHandler { enabled: parent.asksPassword; cursorShape: Qt.PointingHandCursor; onTapped: cameraAdd.start(cameraCell.cameraId) }
           }
          }
         }
         // Every kind of connection is always shown; only the ones that answer are lit (green),
         // the chosen one is framed. In the camera's own order, as its ⚙ lists them (↑↓ there; 2.1.30 tests).
         Repeater {
          model: root.typesInOrder(cameraCell.cameraId)
          delegate: Button {
           id: chip
           required property var modelData
           readonly property var status: (connectionsRuntime.statuses[cameraCell.cameraId] || {})[modelData.key] || ({})
           readonly property bool chosen: cameraCell.selectedKind === modelData.key
           readonly property bool answers: cameraCell.online && status.state === "available"
           objectName: "connection-" + modelData.key
           Layout.preferredWidth: 28; Layout.preferredHeight: 32
           Layout.minimumWidth: 28; Layout.maximumWidth: 28
           enabled: status.state !== "unsupported"
           readonly property string label: connectionsRuntime.labelFor(cameraCell.cameraId, modelData.key) || modelData.label
           Accessible.name: label + (status.label ? ": " + status.label : "") + (chosen ? ", вибрано" : "")
           // A click CHOOSES this kind (owner 2026-12-20; 2.1.36 let a mis-click choose a network that did not work):
           // only a kind that answers now and is allowed is taken; one that does not work is never taken silently
           // (its hint says why; the ask «Все одно вибрати?» stays in the camera's ⚙). Clicking the chosen one changes nothing.
           readonly property bool allowedHere: (connectionsRuntime.linkPrefsFor(cameraCell.cameraId).allowed || ({}))[modelData.key] !== false
           readonly property bool selectable: answers && allowedHere
           onClicked: if (selectable && !chosen) connectionsRuntime.select(cameraCell.cameraId, modelData.key)
           HoverHint { delay: 400; text: chip.label + (status.label ? ": " + status.label : "") + (chosen ? " — вибрано для польоту" : (selectable ? " · натисніть, щоб вибрати" : (answers ? " · не дозволено для цієї камери (⚙)" : " · зараз не працює: не вибрано"))) + (modelData.hint ? "\n" + modelData.hint : "") }
           background: Rectangle {
            radius: 8
            color: chip.answers ? theme.okTint : (chip.hovered ? theme.hover : "transparent")
            border.color: chip.visualFocus ? theme.text : (chip.chosen ? theme.accent : (chip.answers ? theme.ok : "transparent"))
            border.width: chip.chosen || chip.visualFocus ? 2 : 1
           }
           contentItem: Item {
            SidebarIcon {
             anchors.centerIn: parent; width: 17; height: 17
             kind: chip.modelData.key
             color: chip.answers ? theme.ok : theme.lineStrong
            }
           }
          }
         }
         // The firmware update running: only a spinner; hover = what it is, click = the window with the steps.
         Item {
          Layout.preferredWidth: 28; Layout.preferredHeight: 32
          Layout.minimumWidth: 28; Layout.maximumWidth: 28
         BusyIndicator {
          id: updatingSpinner
          anchors.centerIn: parent
          width: 28; height: 28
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
          // A drone that had a camera 2 and does not see it any more (second_camera): the gear is amber, the words and
          // «Не нагадувати» are in the camera's settings (owner 2026-12-23: no line at home).
          readonly property bool secondGone: typeof secondCamera !== "undefined" && secondCamera !== null && !!secondCamera.missing[cameraCell.cameraId] && root.cameraPresence(cameraCell.cameraId) === "online"
          flat: true
          anchors.fill: parent
          visible: !updatingSpinner.visible
          onClicked: cameraSettings.show(cameraCell.modelData, updatePending ? "update" : "")
          Accessible.name: "Налаштування камери"
          HoverHint { delay: 400; text: gearButton.updatePending ? "Є оновлення — відкрийте налаштування" : gearButton.secondGone ? "Камера 2 не відповідає — подробиці в налаштуваннях" : "Налаштування камери" }
          background: Rectangle { radius: 8; color: "transparent"; border.color: theme.text; border.width: gearButton.visualFocus ? 2 : 0 }
          contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "gear"; color: gearButton.updatePending || gearButton.secondGone ? theme.warn : theme.textDim } }
         }
         }
         // The ONE main button of the card: a small «▶», no words (owner 2026-12-16). While the camera's firmware is older than the station's it is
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
          // A picture only: its words stay in ``text`` for the hover and the screen reader.
          Layout.preferredWidth: 36; Layout.minimumWidth: 36; Layout.maximumWidth: 36
          Layout.preferredHeight: 32; Layout.maximumHeight: 32
          implicitHeight: 32; padding: 0
          enabled: cameraCell.flyingBy === "" && live
          Accessible.name: mode === "fly" ? "Політ" : text
          Accessible.description: mode === "fly" ? root.flyHint(cameraCell.cameraId) : ""
          // Update: one question, then the station flashes the camera by itself. Flight: the unchecked items, if any,
          // are shown first (owner 2026-12-15); the flight screen opens at once, the silent check's problems show on the bar.
          onClicked: waitsUpdate ? cameraSettings.show(cameraCell.modelData, "update") : (mode === "update" ? cameraAdd.act() : root.requestFlight(cameraCell.cameraId))
          background: Rectangle {
           radius: theme.radius
           color: !mainButton.enabled || mainButton.waitsUpdate ? theme.surface2 : (mainButton.failedUpdate ? (mainButton.hovered ? Qt.lighter(theme.bad, 1.1) : theme.bad)
            : (mainButton.mode === "update" ? (mainButton.hovered ? Qt.lighter(theme.warn, 1.1) : theme.warn) : (mainButton.hovered ? Qt.lighter(theme.ok, 1.1) : theme.ok)))
           border.color: mainButton.visualFocus ? theme.text : (mainButton.enabled && !mainButton.waitsUpdate ? "transparent" : theme.line)
           border.width: mainButton.visualFocus ? 3 : 1
          }
          contentItem: PlainText {
           text: mainButton.mode === "update" ? "↻" : "▶"
           font: mainButton.font
           color: !mainButton.enabled || mainButton.waitsUpdate ? theme.textFaint : (mainButton.mode === "update" ? (theme.dark ? "#101418" : "white") : (theme.dark ? "#06200f" : "white"))
           horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
          }
          HoverHint { text: cameraCell.flyingBy ? "На цьому пристрої зараз летить " + cameraCell.flyingBy + "." : (mainButton.waitsUpdate ? "Спершу оновіть камеру в ⚙" : (mainButton.mode === "update" ? mainButton.text : (mainButton.mode === "busy" ? "Оновлюю…" : "Політ. " + root.flyHint(cameraCell.cameraId)))) }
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
       PlainText { Layout.alignment: Qt.AlignHCenter; text: "◉"; color: theme.textFaint; font.pixelSize: 40 }
       PlainText {
        Layout.alignment: Qt.AlignHCenter
        text: devicesModel.pendingCount ? (devicesModel.pendingCount > 1 ? "Камери ще не додано" : "Камеру ще не додано") : (devicesModel.archivedItems.length ? "Усі пристрої в архіві" : "Пристроїв ще не додано")
        color: theme.text; font.pixelSize: 21; font.bold: true
       }
       PlainText {
        Layout.fillWidth: true
        text: devicesModel.pendingCount
         // Nothing is being checked from here: the camera may be off or in the group's network (bench 2.1.54).
         ? "Камера з’явиться тут, коли її додано. Увімкніть її в тій самій мережі, що й цей комп’ютер (камеру групи — у мережі групи), і натисніть «＋ Додати пристрій»."
         : account.accounts.length > 0 && !account.hasServer ? "Спершу додайте сервер: камери належать йому. Кнопка «＋ Додати сервер» — вище."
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
  Keys.onEscapePressed: root.menuOpen = false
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
    spacing: 2
    PlainText { text: "МЕНЮ"; color: theme.textDim; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1; Layout.bottomMargin: 2 }
    Repeater {
     model: root.menuItems
     delegate: Button {
      required property var modelData
      objectName: "menu-" + modelData.action
      Accessible.name: modelData.label + ". " + modelData.detail
      Layout.fillWidth: true
      Layout.preferredHeight: 48
      flat: true
      onClicked: root.activateMenuItem(modelData.action)
      background: Rectangle { radius: 10; color: parent.down ? theme.pressed : (parent.hovered ? theme.hover : "transparent"); border.color: theme.text; border.width: parent.visualFocus ? 2 : 0 }
      contentItem: RowLayout {
       spacing: 12
       Rectangle {
        Layout.preferredWidth: 32; Layout.preferredHeight: 32; radius: 8
        color: theme.surface2
        border.color: theme.line
        Icon { anchors.centerIn: parent; name: modelData.icon; size: 18; color: theme.text }
       }
       ColumnLayout {
        Layout.fillWidth: true
        spacing: 1
        PlainText { text: modelData.label; color: theme.text; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
        PlainText { objectName: "menuDetail-" + modelData.action; text: modelData.detail; color: theme.textDim; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
       }
       Rectangle {
        objectName: "menuBadge-" + modelData.action
        visible: modelData.badge === true
        implicitWidth: badgeWord.implicitWidth + 12; implicitHeight: 18; radius: 9; color: theme.ok
        PlainText { id: badgeWord; anchors.centerIn: parent; text: "нове"; color: theme.dark ? "#06200f" : "white"; font.pixelSize: 11; font.bold: true }
       }
       PlainText { text: "›"; color: theme.textDim; font.pixelSize: 22 }
      }
     }
    }
   }
  }
 }

 ArchiveDialog { id: archiveDialog }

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
  property string error: ""
  function ask(server, settings) { target = server; forSettings = settings; error = ""; serversPopup.close(); open() }
  // Somebody may be flying over this PC (the group's server): said here, nothing is changed.
  function go() {
   error = typeof account.whyNotSwitch === "function" ? account.whyNotSwitch() : ""
   if (error === "") { close(); account.switchTo(serverSwitch.target.id) }
  }
  modal: true
  // A question: only its buttons answer it, never a click outside or Esc (owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  anchors.centerIn: Overlay.overlay
  width: Math.min(440, root.width - 40)
  padding: 20
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: theme.radius }
  contentItem: ColumnLayout {
   spacing: 12
   PlainText { text: "Перейти на «" + (serverSwitch.target.name || "") + "»?"; color: theme.text; font.bold: true; font.pixelSize: 17; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   PlainText {
    text: (serverSwitch.forSettings ? "Налаштування сервера відкриваються на ньому самому. " : "")
          + "Станція перезапуститься з пристроями й налаштуваннями цього сервера (акаунт «" + (serverSwitch.target.callsign || "") + "»)."
    color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   PlainText { objectName: "serverSwitchError"; visible: text !== ""; text: serverSwitch.error; color: theme.bad; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    Layout.alignment: Qt.AlignRight
    spacing: 8
    Button { text: "Скасувати"; Accessible.name: text; flat: true; onClicked: serverSwitch.close() }
    Button { objectName: "serverSwitchConfirm"; text: "Перейти"; Accessible.name: text; onClicked: serverSwitch.go() }
   }
  }
 }
 // Deleting a server from the list; the station stays where it is (no restart).
 Popup {
  id: serverRemove
  objectName: "serverRemovePopup"
  property var target: ({})
  property string error: ""
  // What leaving it does, by whose its group is in the cloud (GroupRuntime.leaveInfo), read anew as the cloud answers.
  property var info: ({})
  property bool going: false
  function ask(server) {
   target = server; error = ""; going = false
   groupServer.askLeave(server.id)
   info = groupServer.leaveInfo(server.id)
   serversPopup.close(); open()
  }
  function follow() {
   if (!opened) return
   if (!going) { info = groupServer.leaveInfo(target.id); return }
   if (groupServer.leaving) return
   going = false
   if (groupServer.leaveError === "") close()
   else { error = groupServer.leaveError; info = groupServer.leaveInfo(target.id) }
  }
  Connections { target: groupServer; function onChanged() { serverRemove.follow() } }
  readonly property string mode: target.mode || ""
  readonly property bool leaves: info.action !== "delete"
  modal: true
  // A question: only its buttons answer it, never a click outside or Esc (owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  anchors.centerIn: Overlay.overlay
  width: Math.min(460, root.width - 40)
  padding: 20
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: theme.radius }
  contentItem: ColumnLayout {
   spacing: 12
   PlainText {
    text: (serverRemove.leaves ? "Вийти з групи «" : (serverRemove.mode !== "local" ? "Видалити групу «" : "Видалити сервер «")) + (serverRemove.target.name || "") + "»?"
    color: theme.text; font.bold: true; font.pixelSize: 17; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   PlainText {
    objectName: "serverRemoveText"
    text: (serverRemove.mode === "local" ? "Пристрої й налаштування цього сервера станція прибере." : (serverRemove.info.text || ""))
          + (serverRemove.mode === "owner" ? " Пристрої й налаштування цього сервера станція прибере." : "")
          + (serverRemove.info.action ? " Ви лишаєтесь на поточному сервері." : "")
    color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   PlainText { visible: serverRemove.error !== ""; text: serverRemove.error; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    Layout.alignment: Qt.AlignRight
    spacing: 8
    Button { text: "Скасувати"; Accessible.name: text; flat: true; enabled: !serverRemove.going; onClicked: serverRemove.close() }
    Button {
     objectName: "serverRemoveConfirm"
     Accessible.name: text
     text: serverRemove.going ? "Зачекайте…" : (serverRemove.leaves ? "Вийти з групи" : "Видалити")
     enabled: !!serverRemove.info.action && !serverRemove.going
     opacity: enabled ? 1 : 0.5
     onClicked: {
      serverRemove.error = ""
      serverRemove.going = true
      if (groupServer.removeServer(serverRemove.target.id)) serverRemove.follow()
      else { serverRemove.going = false; serverRemove.error = "Не вдалося. Під час польоту сервери не видаляються; спробуйте ще раз." }
     }
     background: Rectangle { radius: theme.radius; color: parent.hovered ? Qt.darker(theme.bad, 1.1) : theme.bad; border.color: theme.text; border.width: parent.visualFocus ? 3 : 0 }
     contentItem: PlainText { text: parent.text; font.bold: true; color: theme.dark ? "#06200f" : "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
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
   PlainText { text: "Перейти на акаунт «" + (accountSwitch.target.callsign || "") + "»?"; color: theme.text; font.bold: true; font.pixelSize: 17; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   PlainText {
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
   PlainText { visible: accountSwitch.error !== ""; text: accountSwitch.error; color: theme.bad; font.pixelSize: 13 }
   RowLayout {
    Layout.alignment: Qt.AlignRight
    spacing: 8
    Button { text: "Скасувати"; Accessible.name: text; flat: true; onClicked: accountSwitch.close() }
    Button { objectName: "accountSwitchConfirm"; text: "Перейти"; Accessible.name: text; onClicked: accountSwitch.go() }
   }
  }
 }
}
