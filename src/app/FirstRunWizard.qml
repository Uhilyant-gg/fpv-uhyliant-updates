import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// First setup of the station. Local account: welcome, kind, details, done. Group server (own or
// join): welcome, kind, ZeroTier (only if it is missing; the station installs it), details,
// network, done. Also used to add another account ("addMode": starts at the kind step).
Popup {
 id: root
 objectName: "firstRunWizard"
 Theme { id: theme }
 property bool addMode: false
 property string page: "welcome"
 property string choice: "local"
 property string error: ""
 readonly property bool server: choice !== "local"
 readonly property bool zerotierReady: connectionsRuntime.zerotierState === "ok" || connectionsRuntime.zerotierState === "offline"
 readonly property var pages: server ? ["welcome", "kind", "zerotier", "details", "network", "done"] : ["welcome", "kind", "details", "done"]
 readonly property var titles: ({welcome: "Вітання", kind: "Акаунт", zerotier: "ZeroTier", details: "Дані", network: "Мережа", done: "Готово"})
 readonly property int index: pages.indexOf(page)
 modal: true
 closePolicy: Popup.NoAutoClose
 anchors.centerIn: Overlay.overlay
 width: Math.min(760, (parent ? parent.width : 800) - 40)
 padding: 28
 background: Rectangle { color: theme.surface; radius: 16; border.color: theme.lineStrong }

 function begin(add) {
  addMode = add === true
  page = addMode ? "kind" : "welcome"
  choice = "local"; error = ""
  callsignField.text = addMode ? "" : account.callsign
  emailField.text = ""
  groupField.text = ""
  codeField.text = ""
  clearPasswords()
  stationField.text = account.stationName
  open()
 }
 function clearPasswords() { passwordField.text = ""; repeatField.text = ""; showPassword = false }
 property bool showPassword: false
 function next() {
  error = ""
  if (page === "welcome") page = "kind"
  else if (page === "kind") page = server ? (zerotierReady ? "details" : "zerotier") : "details"
  else if (page === "zerotier") page = "details"
  else if (page === "details") createAccount()
  else if (page === "network") page = "done"
  else { close(); if (account.lastCreatedId !== "" && account.lastCreatedId !== account.activeId) account.switchTo(account.lastCreatedId) }
 }
 function back() {
  error = ""
  var i = pages.indexOf(page)
  if (i > 0) page = pages[i - 1] === "zerotier" && zerotierReady ? "kind" : pages[i - 1]
 }
 function createAccount() {
  if (server) {
   if (passwordField.text.length < 8) { error = "Пароль має бути щонайменше з 8 символів."; return }
   if (passwordField.text !== repeatField.text) { error = "Паролі не збігаються."; return }
  }
  var extra = choice === "owner" ? groupField.text : (choice === "member" ? codeField.text : "")
  error = account.createAccount(choice, callsignField.text, emailField.text, stationField.text, extra)
  if (error !== "") return
  // The group is set up now, with the password just typed; the password is not kept.
  if (server) groupServer.setUp(account.lastCreatedId, passwordField.text)
  clearPasswords()
  page = server ? "network" : "done"
 }
 onZerotierReadyChanged: if (zerotierReady && page === "zerotier") page = "details"
 // While waiting for ZeroTier to be installed, look again every few seconds.
 Timer { interval: 3000; repeat: true; running: root.opened && root.page === "zerotier" && !root.zerotierReady; onTriggered: connectionsRuntime.refresh() }

 contentItem: ColumnLayout {
  spacing: 16
  RowLayout {
   spacing: 6
   Repeater {
    model: root.pages
    delegate: RowLayout {
     required property var modelData
     required property int index
     spacing: 6
     Rectangle { width: 22; height: 22; radius: 11; color: index <= root.index ? theme.accent : theme.surface2; border.color: theme.line
      Text { anchors.centerIn: parent; text: index < root.index ? "✓" : (index + 1); color: index <= root.index ? theme.onAccent : theme.textDim; font.pixelSize: 11; font.bold: true } }
     Text { text: root.titles[modelData]; color: index === root.index ? theme.text : theme.textDim; font.pixelSize: 13; font.bold: index === root.index }
     Rectangle { visible: index < root.pages.length - 1; width: 18; height: 1; color: theme.line }
    }
   }
  }

  // Welcome
  ColumnLayout {
   visible: root.page === "welcome"
   spacing: 10
   Text { text: "Вітаємо у FPV Uhyliant"; color: theme.text; font.pixelSize: 26; font.bold: true }
   Text {
    text: "Налаштуймо станцію: акаунт і, якщо потрібно, мережа групи. Це займе хвилину." + (devicesModel.items.length ? "\nВаші камери (" + devicesModel.items.length + ") і налаштування перейдуть у ваш акаунт." : "")
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  // Kind of account
  ColumnLayout {
   visible: root.page === "kind"
   spacing: 10
   Text { text: root.addMode ? "Новий акаунт" : "Ваш акаунт"; color: theme.text; font.pixelSize: 22; font.bold: true }
   Repeater {
    model: [
     {key: "local", title: "Працювати локально", detail: "Лише на цьому комп’ютері, без мережі групи. Увійти на сервер можна пізніше — камери й налаштування перейдуть разом."},
     {key: "owner", title: "Створити свій сервер", detail: "Ця станція стане сервером вашої групи, ви — власник. Інші пілоти приєднуються за кодом."},
     {key: "member", title: "Доєднатися до сервера", detail: "Код запрошення від власника. Новий пілот чекає погодження; пілот групи на іншому ПК входить одразу своїм паролем."}
    ]
    delegate: Button {
     required property var modelData
     objectName: "wizardChoice-" + modelData.key
     Layout.fillWidth: true
     Layout.preferredHeight: 66
     onClicked: root.choice = modelData.key
     background: Rectangle { radius: 10; color: root.choice === modelData.key ? theme.surface2 : "transparent"; border.color: root.choice === modelData.key ? theme.accent : theme.line; border.width: root.choice === modelData.key ? 2 : 1 }
     contentItem: ColumnLayout {
      spacing: 2
      Text { text: (root.choice === modelData.key ? "◉  " : "○  ") + modelData.title; color: theme.text; font.pixelSize: 15; font.bold: true }
      Text { text: modelData.detail; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.leftMargin: 26 }
     }
    }
   }
  }

  // ZeroTier: only for a group server, and only while it is missing.
  ColumnLayout {
   objectName: "wizardZeroTier"
   visible: root.page === "zerotier"
   spacing: 10
   Text { text: "ZeroTier"; color: theme.text; font.pixelSize: 22; font.bold: true }
   Text {
    text: root.zerotierReady
     ? "✓ ZeroTier працює на цьому комп’ютері. Можна продовжувати."
     : (connectionsRuntime.zerotierState === "no-access"
        ? "ZeroTier встановлено, але станція ще не має до нього доступу. Один раз відкрийте програму ZeroTier на цьому комп’ютері."
        : (connectionsRuntime.zerotierState === "stopped" ? "ZeroTier встановлено, але служба не запущена. Перезапустіть комп’ютер або запустіть ZeroTier." : "Для мережі групи потрібна програма ZeroTier. Її ще немає на цьому комп’ютері."))
    color: root.zerotierReady ? theme.ok : theme.text
    font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    visible: !root.zerotierReady && connectionsRuntime.zerotierState === "missing"
    spacing: 10
    Button {
     objectName: "wizardInstallZeroTier"
     visible: zerotierSetup.canInstall
     text: "Встановити ZeroTier"; font.bold: true
     enabled: zerotierSetup.state !== "downloading"
     Layout.preferredHeight: theme.target
     onClicked: zerotierSetup.install()
     background: Rectangle { radius: theme.radius; color: parent.enabled ? (parent.hovered ? theme.accentHover : theme.accent) : theme.surface2 }
     contentItem: Text { text: parent.text; font: parent.font; color: theme.onAccent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
    Button { objectName: "wizardZeroTierSite"; text: "Відкрити сайт ZeroTier"; flat: true; Layout.preferredHeight: theme.target; onClicked: zerotierSetup.openSite() }
   }
   Text { visible: zerotierSetup.message !== "" && !root.zerotierReady; text: zerotierSetup.message; color: zerotierSetup.state === "failed" ? theme.bad : theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Text { visible: !root.zerotierReady; text: "Станція сама перевіряє кожні кілька секунд і продовжить, щойно ZeroTier запрацює."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  }

  // Details
  ColumnLayout {
   visible: root.page === "details"
   spacing: 10
   Text { text: root.choice === "owner" ? "Ваш сервер групи" : (root.choice === "member" ? "Доєднатися до сервера" : "Локальний акаунт"); color: theme.text; font.pixelSize: 22; font.bold: true }
   GridLayout {
    columns: 2; columnSpacing: 12; rowSpacing: 8
    Layout.fillWidth: true
    Text { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
    TextField { id: callsignField; objectName: "wizardCallsign"; placeholderText: "Наприклад, Сокіл"; maximumLength: 40; Layout.fillWidth: true }
    Text { text: "Пошта для відновлення"; color: theme.text; font.pixelSize: 14 }
    TextField { id: emailField; objectName: "wizardEmail"; placeholderText: root.server ? "name@example.com" : "name@example.com (необов’язково)"; maximumLength: 120; inputMethodHints: Qt.ImhEmailCharactersOnly; Layout.fillWidth: true }
    Text { visible: root.choice === "owner"; text: "Назва групи"; color: theme.text; font.pixelSize: 14 }
    TextField { id: groupField; visible: root.choice === "owner"; objectName: "wizardGroup"; placeholderText: "Наприклад, Група Схід"; maximumLength: 40; Layout.fillWidth: true }
    Text { visible: root.choice === "member"; text: "Код запрошення"; color: theme.text; font.pixelSize: 14 }
    TextField { id: codeField; visible: root.choice === "member"; objectName: "wizardCode"; placeholderText: "XXXXX-XXXXX-XXXXX-XXXXX"; maximumLength: 30; font.family: "monospace"; Layout.fillWidth: true }
    Text { visible: root.server; text: "Пароль"; color: theme.text; font.pixelSize: 14 }
    RowLayout {
     visible: root.server
     Layout.fillWidth: true
     spacing: 6
     TextField { id: passwordField; objectName: "wizardPassword"; echoMode: root.showPassword ? TextInput.Normal : TextInput.Password; placeholderText: "Щонайменше 8 символів"; maximumLength: 128; Layout.fillWidth: true }
     Button {
      objectName: "wizardShowPassword"
      Layout.preferredWidth: 40; Layout.preferredHeight: 40
      Accessible.name: root.showPassword ? "Сховати пароль" : "Показати пароль"
      ToolTip.visible: hovered; ToolTip.text: Accessible.name
      onClicked: root.showPassword = !root.showPassword
      contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: root.showPassword ? "eye-off" : "eye"; color: theme.text } }
     }
    }
    Text { visible: root.server; text: "Пароль ще раз"; color: theme.text; font.pixelSize: 14 }
    TextField {
     id: repeatField
     objectName: "wizardPasswordRepeat"
     visible: root.server
     echoMode: root.showPassword ? TextInput.Normal : TextInput.Password
     placeholderText: "Повторіть пароль"
     maximumLength: 128
     Layout.fillWidth: true
    }
    Text { visible: !root.addMode; text: "Назва станції"; color: theme.text; font.pixelSize: 14 }
    TextField { id: stationField; visible: !root.addMode; objectName: "wizardStation"; placeholderText: "Наприклад, Станція 1 (необов’язково)"; maximumLength: 40; Layout.fillWidth: true }
   }
   Text {
    visible: root.server && repeatField.text !== "" && passwordField.text !== repeatField.text
    text: "Паролі не збігаються"; color: theme.bad; font.pixelSize: 12
   }
  }

  // Network (group server only)
  ColumnLayout {
   visible: root.page === "network"
   spacing: 10
   Text { text: "Мережа групи"; color: theme.text; font.pixelSize: 22; font.bold: true }
   Text {
    objectName: "wizardGroupStatus"
    text: groupServer.message
    color: groupServer.status === "failed" || groupServer.status === "declined" ? theme.bad : theme.text
    font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   InviteCodeRow { visible: !root.addMode && root.choice === "owner" && groupServer.inviteCode !== ""; Layout.fillWidth: true }
   Text {
    visible: root.addMode && root.choice === "owner" && groupServer.status === "ready"
    text: "Код запрошення для інших пілотів буде в меню «Акаунт» після переходу на новий акаунт."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    visible: root.choice === "member" && groupServer.status === "waiting"
    text: "Можна вже працювати: щойно власник погодить, станція сама підключиться до мережі групи."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  // Done
  ColumnLayout {
   visible: root.page === "done"
   spacing: 10
   Text { text: "Готово"; color: theme.text; font.pixelSize: 26; font.bold: true }
   Text {
    text: root.addMode ? "Акаунт «" + callsignField.text + "» створено. Станція перезапуститься з ним — його камери й налаштування." : "Акаунт «" + account.displayName + "» створено. Додайте камеру кнопкою «＋ Додати камеру»."
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  Text { visible: root.error !== ""; text: root.error; color: theme.bad; font.pixelSize: 13; objectName: "wizardError"; wrapMode: Text.WordWrap; Layout.fillWidth: true }

  RowLayout {
   Layout.fillWidth: true; Layout.topMargin: 6
   Button {
    objectName: "wizardLater"
    visible: root.page === "welcome" || (root.page === "kind" && root.addMode)
    text: root.addMode ? "Скасувати" : "Пізніше"; flat: true
    Layout.preferredHeight: theme.target
    onClicked: { if (!root.addMode) account.dismissSetup(); root.close() }
   }
   Button {
    objectName: "wizardBack"
    visible: root.page === "kind" && !root.addMode || root.page === "zerotier" || root.page === "details"
    text: "‹ Назад"; flat: true
    Layout.preferredHeight: theme.target
    onClicked: root.back()
   }
   Item { Layout.fillWidth: true }
   PrimaryButton {
    objectName: "wizardNext"
    big: false
    enabled: root.page !== "zerotier" || root.zerotierReady
    text: root.page === "welcome" ? "Почати" : (root.page === "details" ? "Створити акаунт" : (root.page === "done" ? (root.addMode ? "Перейти на новий акаунт" : "До станції") : "Далі"))
    onClicked: root.next()
   }
  }
 }
}
