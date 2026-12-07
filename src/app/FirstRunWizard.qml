import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Two wizards in one window.
// Account (first start, or "＋ Додати акаунт"): welcome (first start only), call sign, e-mail and the
// password twice, done. No server here: the first account of a station works locally with the data
// the station already had; servers are added in "Сервери".
// Server ("＋ Додати сервер"): kind (locally / own group server / join), «Мережа групи» for an own group (ZeroTier or
// WireGuard, with the station's hint, owner 2026-12-07), ZeroTier (only when the group uses it and it is missing; the
// station installs it), the group's name or the invitation code (its kind decides the network of a joined group),
// starting the group, done. No password: the group servers know the pilot by the account.
Popup {
 id: root
 objectName: "firstRunWizard"
 Theme { id: theme }
 property bool addMode: false
 property string flow: "account"
 property string page: "welcome"
 property string choice: "local"
 property string error: ""
 property string newPassword: ""
 readonly property bool server: flow === "server" && choice !== "local"
 property string netChoice: "zerotier"
 readonly property bool wgCode: /^\s*W/i.test(codeField.text)
 // ZeroTier is needed only by a ZeroTier group (an own one chosen so, or a code of one).
 readonly property bool needsZt: choice === "owner" ? netChoice === "zerotier" : (choice === "member" && !wgCode)
 readonly property bool zerotierReady: connectionsRuntime.zerotierState === "ok" || connectionsRuntime.zerotierState === "offline"
 readonly property var pages: flow === "account"
   ? (addMode ? ["account", "done"] : ["welcome", "account", "done"])
   : (!server ? ["kind", "done"]
      : (choice === "owner"
         ? ["kind", "groupnet"].concat(needsZt && (!zerotierReady || page === "zerotier") ? ["zerotier"] : []).concat(["details", "network", "done"])
         : ["kind", "details"].concat(needsZt && (!zerotierReady || page === "zerotier") ? ["zerotier"] : []).concat(["network", "done"])))
 readonly property var titles: ({welcome: "Вітання", account: "Акаунт", kind: "Сервер", groupnet: "Мережа групи", zerotier: "ZeroTier", details: "Дані", network: "Запуск", done: "Готово"})
 readonly property int index: pages.indexOf(page)
 // «Мережа»: the group is still being created or joined (owner, «Тести 2.0.50» test 5: «Далі» went on mid-step);
 // «Далі» waits until the step has finished, with success or an error.
 readonly property bool groupBusy: page === "network" && ["creating", "joining", "moving"].indexOf(groupServer.status) >= 0
 modal: true
 closePolicy: Popup.NoAutoClose
 anchors.centerIn: Overlay.overlay
 width: Math.min(760, (parent ? parent.width : 800) - 40)
 padding: 28
 background: Rectangle { color: theme.surface; radius: 16; border.color: theme.lineStrong }

 // A new account: first start (add false) or "＋ Додати акаунт" (add true).
 function begin(add) {
  flow = "account"
  addMode = add === true
  page = addMode ? "account" : "welcome"
  error = ""
  callsignField.text = addMode ? "" : account.callsign
  emailField.text = ""
  clearPasswords()
  stationField.text = account.stationName
  open()
 }
 // A new server of the current account ("＋ Додати сервер").
 function beginServer() {
  flow = "server"
  addMode = true
  page = "kind"
  choice = "local"; error = ""; netChoice = "zerotier"
  groupField.text = ""
  codeField.text = ""
  open()
 }
 function clearPasswords() { passwordField.text = ""; repeatField.text = ""; showPassword = false }
 property bool showPassword: false
 function next() {
  error = ""
  if (page === "welcome") page = "account"
  else if (page === "account") createPerson()
  else if (page === "kind") { if (!server) createServer(); else page = choice === "owner" ? "groupnet" : "details" }
  else if (page === "groupnet") { netChoice = groupNetChoice.choice; page = needsZt && !zerotierReady ? "zerotier" : "details" }
  else if (page === "zerotier") { if (choice === "owner") page = "details"; else createServer() }
  else if (page === "details") { if (needsZt && !zerotierReady) page = "zerotier"; else createServer() }
  else if (page === "network") { if (!groupBusy) page = "done" }
  else finish()
 }
 function finish() {
  close()
  if (flow === "account" && addMode) {
   var password = newPassword
   newPassword = ""
   account.switchAccount(account.lastCreatedId, password)
  } else if (flow === "server" && account.lastCreatedId !== "" && account.lastCreatedId !== account.activeId) {
   account.switchTo(account.lastCreatedId)
  }
 }
 function back() {
  error = ""
  var i = pages.indexOf(page)
  if (i > 0) page = pages[i - 1]
 }
 function createPerson() {
  if (passwordField.text.length < 8) { error = "Пароль має бути щонайменше з 8 символів."; return }
  if (passwordField.text !== repeatField.text) { error = "Паролі не збігаються."; return }
  error = account.createPerson(callsignField.text, emailField.text, passwordField.text)
  if (error !== "") return
  if (!addMode && stationField.text.trim() !== "") account.saveStationName(stationField.text)
  // Kept only until the station moves to the new account, then forgotten.
  newPassword = addMode ? passwordField.text : ""
  clearPasswords()
  page = "done"
 }
 function createServer() {
  var extra = choice === "owner" ? groupField.text : (choice === "member" ? codeField.text : "")
  error = account.createServer(choice, extra)
  if (error !== "") return
  if (choice === "owner") account.setGroupNetwork(account.lastCreatedId, netChoice)
  // The group is set up now; the group servers know the pilot by the account.
  if (server) groupServer.setUp(account.lastCreatedId, "")
  page = server ? "network" : "done"
 }
 onClosed: newPassword = ""
 onZerotierReadyChanged: if (zerotierReady && page === "zerotier") next()
 // While waiting for ZeroTier to be installed, look again every few seconds.
 Timer { interval: 3000; repeat: true; running: root.opened && root.page === "zerotier" && !root.zerotierReady; onTriggered: connectionsRuntime.refresh() }
 // ZeroTier is installed, started and opened to the station by itself (Windows asks once, "Так").
 function fixZeroTier() {
  if (!zerotierReady && zerotierSetup.canInstall && zerotierSetup.state === "")
   zerotierSetup.fix(connectionsRuntime.zerotierState)
 }
 onPageChanged: if (page === "zerotier") fixZeroTier()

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
    text: "Створімо ваш акаунт: позивний, пошта й пароль. Сервери груп додаються потім у «Сервери»." + (devicesModel.items.length ? "\nВаші пристрої (" + devicesModel.items.length + ") і налаштування перейдуть у ваш акаунт." : "")
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  // Account: call sign, e-mail, password twice (and the station's name on the first start).
  ColumnLayout {
   objectName: "wizardAccount"
   visible: root.page === "account"
   spacing: 10
   Text { text: root.addMode ? "Новий акаунт" : "Ваш акаунт"; color: theme.text; font.pixelSize: 22; font.bold: true }
   GridLayout {
    columns: 2; columnSpacing: 12; rowSpacing: 8
    Layout.fillWidth: true
    Text { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
    TextField { id: callsignField; objectName: "wizardCallsign"; placeholderText: "Наприклад, Сокіл"; maximumLength: 40; Layout.fillWidth: true }
    Text { text: "Пошта для відновлення"; color: theme.text; font.pixelSize: 14 }
    TextField { id: emailField; objectName: "wizardEmail"; placeholderText: "name@example.com (потрібна для серверів груп)"; maximumLength: 120; inputMethodHints: Qt.ImhEmailCharactersOnly; Layout.fillWidth: true }
    Text { text: "Пароль"; color: theme.text; font.pixelSize: 14 }
    RowLayout {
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
    Text { text: "Пароль ще раз"; color: theme.text; font.pixelSize: 14 }
    TextField {
     id: repeatField
     objectName: "wizardPasswordRepeat"
     echoMode: root.showPassword ? TextInput.Normal : TextInput.Password
     placeholderText: "Повторіть пароль"
     maximumLength: 128
     Layout.fillWidth: true
    }
    Text { visible: !root.addMode; text: "Назва станції"; color: theme.text; font.pixelSize: 14 }
    TextField { id: stationField; visible: !root.addMode; objectName: "wizardStation"; placeholderText: "Наприклад, Станція 1 (необов’язково)"; maximumLength: 40; Layout.fillWidth: true }
   }
   Text {
    visible: repeatField.text !== "" && passwordField.text !== repeatField.text
    text: "Паролі не збігаються"; color: theme.bad; font.pixelSize: 12
   }
   Text { text: "Пароль потрібен, щоб перейти на цей акаунт на станції, і для входу у ваші групи з іншого ПК."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  }

  // Kind of server
  ColumnLayout {
   visible: root.page === "kind"
   spacing: 10
   Text { text: "Новий сервер"; color: theme.text; font.pixelSize: 22; font.bold: true }
   Repeater {
    model: [
     {key: "local", title: "Працювати локально", detail: "Лише на цьому комп’ютері, без мережі групи: свої пристрої й пресети."},
     {key: "owner", title: "Створити свій сервер", detail: "Ця станція стане сервером вашої групи, ви — власник. Інші пілоти приєднуються за кодом."},
     {key: "member", title: "Доєднатися до сервера", detail: "Код запрошення від власника. Новий пілот чекає погодження; ваш акаунт на іншому ПК входить одразу."}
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

  // «Мережа групи»: ZeroTier or WireGuard, the station's hint (an own group only; a joined one follows its code).
  ColumnLayout {
   objectName: "wizardGroupNetwork"
   visible: root.page === "groupnet"
   spacing: 10
   Text { text: "Мережа групи"; color: theme.text; font.pixelSize: 22; font.bold: true }
   Text { text: "Через що станції й дрони групи з’єднуються з цим ПК через інтернет. Станція сама перевірила, що працюватиме тут."; color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   GroupNetworkChoice { id: groupNetChoice; visible: root.page === "groupnet"; Layout.fillWidth: true }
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
     : (zerotierSetup.canInstall
        ? "Для мережі групи потрібен ZeroTier. Станція сама встановить його, запустить і налаштує — Windows один раз попросить дозвіл, натисніть «Так»."
        : "Для мережі групи потрібна програма ZeroTier. Встановіть її з сайту ZeroTier.")
    color: root.zerotierReady ? theme.ok : theme.text
    font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    visible: !root.zerotierReady && (zerotierSetup.state === "failed" || !zerotierSetup.canInstall)
    spacing: 10
    Button {
     objectName: "wizardInstallZeroTier"
     visible: zerotierSetup.canInstall
     text: "Налаштувати ZeroTier"; font.bold: true
     Layout.preferredHeight: theme.target
     onClicked: zerotierSetup.fix(connectionsRuntime.zerotierState)
     background: Rectangle { radius: theme.radius; color: parent.enabled ? (parent.hovered ? theme.accentHover : theme.accent) : theme.surface2 }
     contentItem: Text { text: parent.text; font: parent.font; color: theme.onAccent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
    Button { objectName: "wizardZeroTierSite"; text: "Відкрити сайт ZeroTier"; flat: true; Layout.preferredHeight: theme.target; onClicked: zerotierSetup.openSite() }
   }
   Text { visible: zerotierSetup.message !== "" && !root.zerotierReady; text: zerotierSetup.message; color: zerotierSetup.state === "failed" ? theme.bad : theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Text { visible: !root.zerotierReady; text: "Станція сама перевіряє кожні кілька секунд і продовжить, щойно ZeroTier запрацює."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  }

  // Server details: the group's name or the invitation code.
  ColumnLayout {
   visible: root.page === "details"
   spacing: 10
   Text { text: root.choice === "owner" ? "Ваш сервер групи" : "Доєднатися до сервера"; color: theme.text; font.pixelSize: 22; font.bold: true }
   GridLayout {
    columns: 2; columnSpacing: 12; rowSpacing: 8
    Layout.fillWidth: true
    Text { visible: root.choice === "owner"; text: "Назва групи"; color: theme.text; font.pixelSize: 14 }
    TextField { id: groupField; visible: root.choice === "owner"; objectName: "wizardGroup"; placeholderText: "Наприклад, Група Схід"; maximumLength: 40; Layout.fillWidth: true }
    Text { visible: root.choice === "member"; text: "Код запрошення"; color: theme.text; font.pixelSize: 14 }
    TextField { id: codeField; visible: root.choice === "member"; objectName: "wizardCode"; placeholderText: "XXXXX-XXXXX-XXXXX-XXXXX"; maximumLength: 400; font.family: "monospace"; Layout.fillWidth: true }
   }
  }

  // Network (group server only)
  ColumnLayout {
   visible: root.page === "network"
   spacing: 10
   Text { text: root.choice === "owner" ? "Запуск групи" : "Підключення до групи"; color: theme.text; font.pixelSize: 22; font.bold: true }
   Text {
    objectName: "wizardGroupStatus"
    text: groupServer.message
    color: groupServer.status === "failed" || groupServer.status === "declined" ? theme.bad : theme.text
    font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    objectName: "wizardGroupWait"
    visible: root.groupBusy
    text: "Зачекайте: «Далі» стане доступною, щойно цей крок закінчиться."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    visible: root.choice === "owner" && groupServer.status === "ready"
    text: "Код запрошення для інших пілотів буде в «Сервери» після переходу на новий сервер."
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
    text: root.flow === "server"
     ? "Сервер додано. Станція перезапуститься на ньому — з його пристроями."
     : (root.addMode ? "Акаунт створено. Станція перезапуститься з ним. Сервери додаються в «Сервери»."
                     : "Акаунт «" + account.displayName + "» створено. Додайте пристрій кнопкою «＋ Додати пристрій», а сервер групи — у «Сервери».")
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  Text { visible: root.error !== ""; text: root.error; color: theme.bad; font.pixelSize: 13; objectName: "wizardError"; wrapMode: Text.WordWrap; Layout.fillWidth: true }

  RowLayout {
   Layout.fillWidth: true; Layout.topMargin: 6
   Button {
    objectName: "wizardLater"
    visible: root.page === "welcome" || ((root.page === "kind" || root.page === "account") && root.addMode)
    text: root.addMode ? "Скасувати" : "Пізніше"; flat: true
    Layout.preferredHeight: theme.target
    onClicked: { if (!root.addMode) account.dismissSetup(); root.close() }
   }
   Button {
    objectName: "wizardBack"
    visible: root.page === "account" && !root.addMode || root.page === "zerotier" || root.page === "details" || root.page === "groupnet"
    text: "‹ Назад"; flat: true
    Layout.preferredHeight: theme.target
    onClicked: root.back()
   }
   Item { Layout.fillWidth: true }
   PrimaryButton {
    objectName: "wizardNext"
    big: false
    enabled: (root.page !== "zerotier" || root.zerotierReady) && !root.groupBusy
    text: root.page === "welcome" ? "Почати"
      : (root.page === "account" ? "Створити акаунт"
      : (root.page === "details" || (root.page === "kind" && !root.server) ? "Додати сервер"
      : (root.page === "done" ? (root.flow === "server" ? "Перейти на сервер" : (root.addMode ? "Перейти на новий акаунт" : "До станції")) : "Далі")))
    onClicked: root.next()
   }
  }
 }
}
