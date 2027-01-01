import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Two wizards in one window.
// Account (first start, or "＋ Додати акаунт"): welcome (first start only), e-mail, password and call sign, then the
// letter's code (owner 2026-12-21, plan step 2: one account, in the cloud by itself), done. With no internet the
// account is made here and the station goes on: the cloud and its code come later by themselves (a quiet note).
// «У мене вже є акаунт» (welcome, and beside the form of a station with no account: owner 2026-12-31, the first window
// was closed and there was nowhere to sign in): e-mail and password, everything comes from the cloud. No server here: the first account
// works locally with the data the station already had; servers are added in "Сервери".
// Server ("＋ Додати сервер"): kind (locally / own group server / join), the group's name (with the station's check
// that this PC can be reached from the internet: the group's network is WireGuard, this PC its hub) or the
// invitation code, starting the group, done. No password: the group servers know the pilot by the account.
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
 readonly property bool cloudKnown: typeof cloudAccount !== "undefined" && cloudAccount !== null && cloudAccount.available
 // Signing in brings an account only to a station that has none (cloudAccount.signIn).
 readonly property bool canSignIn: cloudKnown && account.personId === ""
 property string signInFrom: "welcome"
 // The cloud is at work: «Далі» waits.
 readonly property bool cloudHolds: cloudKnown && cloudAccount.busy
 readonly property var pages: flow === "cloud" ? [signInFrom, "signin"] : flow === "account"
   ? (addMode ? ["account", "done"] : (cloudKnown ? ["welcome", "account", "code", "done"] : ["welcome", "account", "done"]))
   : (!server ? ["kind", "done"] : ["kind", "details", "network", "done"])
 readonly property var titles: ({welcome: "Вітання", account: "Акаунт", kind: "Сервер", details: "Дані", network: "Запуск", done: "Готово", signin: "Вхід", code: "Пошта"})
 readonly property int index: pages.indexOf(page)
 // «Мережа»: the group is still being created or joined (owner, «Тести 2.0.50» test 5: «Далі» went on mid-step);
 // «Далі» waits until the step has finished, with success or an error.
 readonly property bool groupBusy: page === "network" && ["creating", "joining"].indexOf(groupServer.status) >= 0
 modal: true
 // A click outside or Esc = «Пізніше» / «Скасувати», only where that button is (owner 2.1.14): nothing typed yet, nothing
 // half-made. In the middle of the steps (typed data, an account or a group being made) only the wizard's buttons.
 readonly property bool canLeave: page === "welcome" || ((page === "kind" || page === "account") && addMode && !checking)
 focus: true
 closePolicy: canLeave ? (Popup.CloseOnEscape | Popup.CloseOnPressOutside) : Popup.NoAutoClose
 onAboutToHide: if (canLeave && !addMode && page === "welcome") account.dismissSetup()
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
  inviteField.text = ""
  clearPasswords()
  open()
 }
 // A new server of the current account ("＋ Додати сервер").
 function beginServer() {
  flow = "server"
  addMode = true
  page = "kind"
  choice = "local"; error = ""
  groupField.text = ""
  codeField.text = ""
  open()
 }
 function clearPasswords() { passwordField.text = ""; showPassword = false }
 property bool showPassword: false
 function next() {
  if (checking) return
  error = ""
  if (page === "welcome") { flow = "account"; page = "account" }
  else if (page === "account") createPerson()
  else if (page === "code") page = "done"
  else if (page === "kind") { if (!server) createServer(); else page = "details" }
  else if (page === "details") createServer()
  else if (page === "network") { if (!groupBusy) page = "done" }
  else finish()
 }
 function signIn() { error = ""; clearPasswords(); signInFrom = page; flow = "cloud"; page = "signin" }
 property bool told: false
 function finish() {
  // Somebody flies over this PC: what was made is opened later. Said once, the next press closes.
  var opens = (flow === "account" && addMode) || (flow === "server" && account.lastCreatedId !== "" && account.lastCreatedId !== account.activeId)
  var why = opens && !told && typeof account.whyNotSwitch === "function" ? account.whyNotSwitch() : ""
  if (why !== "") { told = true; error = why + " Створене вже є у списку на головному екрані."; return }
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
  if (flow === "cloud") { flow = "account"; page = signInFrom; return }
  var i = pages.indexOf(page)
  if (i > 0) page = pages[i - 1]
 }
 function createPerson() {
  if (emailField.text.trim() === "") { error = "Вкажіть пошту: за нею ви ввійдете на будь-якому ПК."; return }
  if (passwordField.text.length < 8) { error = "Пароль має бути щонайменше з 8 символів."; return }
  // The group invitation code (optional): it lets the cloud take the new account and then files the join request.
  if (!addMode && cloudKnown) { error = cloudAccount.setInvite(inviteField.text); if (error !== "") return }
  // The cloud is asked first whether the e-mail has an account already: «created» goes on.
  if (cloudKnown) { checking = true; cloudAccount.create(callsignField.text, emailField.text, passwordField.text); return }
  error = account.createPerson(callsignField.text, emailField.text, passwordField.text)
  if (error === "") personMade()
 }
 property bool checking: false
 Connections {
  target: root.cloudKnown ? cloudAccount : null
  function onCreated(result, why) {
   if (!root.checking) return
   root.checking = false
   root.error = why
   if (result === "made") root.personMade()
   else if (result === "arrived") { root.clearPasswords(); root.close() }  // the station starts again with it
  }
 }
 function personMade() {
  // Kept only until the station moves to the new account, then forgotten.
  newPassword = addMode ? passwordField.text : ""
  // The account goes to the cloud by itself (cloudAccount.create): now, or once the PC is online.
  clearPasswords()
  page = !addMode && cloudKnown ? "code" : "done"
 }
 function createServer() {
  var extra = choice === "owner" ? groupField.text : (choice === "member" ? codeField.text : "")
  error = account.createServer(choice, extra)
  if (error !== "") return
  // The group is set up now; the group servers know the pilot by the account.
  if (server) groupServer.setUp(account.lastCreatedId, "")
  page = server ? "network" : "done"
 }
 onClosed: { newPassword = ""; told = false }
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
      PlainText { anchors.centerIn: parent; text: index < root.index ? "✓" : (index + 1); color: index <= root.index ? theme.onAccent : theme.textDim; font.pixelSize: 11; font.bold: true } }
     PlainText { text: root.titles[modelData]; color: index === root.index ? theme.text : theme.textDim; font.pixelSize: 13; font.bold: index === root.index }
     Rectangle { visible: index < root.pages.length - 1; width: 18; height: 1; color: theme.line }
    }
   }
  }

  // Welcome
  ColumnLayout {
   visible: root.page === "welcome"
   spacing: 10
   PlainText { text: "Вітаємо у FPV Uhyliant"; color: theme.text; font.pixelSize: 26; font.bold: true }
   PlainText {
    text: "Створімо ваш акаунт: пошта, пароль і позивний. На будь-якому іншому ПК просто увійдіть ними — усе прийде саме." + (devicesModel.items.length ? "\nВаші пристрої (" + devicesModel.items.length + ") і налаштування перейдуть у ваш акаунт." : "")
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Button {
    objectName: "wizardSignIn"
    visible: root.cloudKnown
    text: "У мене вже є акаунт"
    Layout.preferredHeight: theme.target
    onClicked: root.signIn()
   }
  }

  // Signing in to the cloud account of another PC: everything comes from there.
  Loader {
   active: root.page === "signin"
   visible: active
   Layout.fillWidth: true
   sourceComponent: CloudSignIn { objectName: "wizardCloudSignIn"; mail: emailField.text }
  }

  // Account: e-mail, password, call sign — nothing else (owner 2026-12-21).
  ColumnLayout {
   objectName: "wizardAccount"
   visible: root.page === "account"
   enabled: !root.checking
   spacing: 10
   RowLayout {
    Layout.fillWidth: true
    PlainText { text: root.addMode ? "Новий акаунт" : "Ваш акаунт"; color: theme.text; font.pixelSize: 22; font.bold: true }
    Item { Layout.fillWidth: true }
    Button {
     objectName: "wizardSignInInstead"
     visible: root.canSignIn
     enabled: !root.checking
     text: "У мене вже є акаунт"
     Layout.preferredHeight: theme.target
     onClicked: root.signIn()
    }
   }
   GridLayout {
    columns: 2; columnSpacing: 12; rowSpacing: 8
    Layout.fillWidth: true
    PlainText { text: "Пошта"; color: theme.text; font.pixelSize: 14 }
    TextField { id: emailField; objectName: "wizardEmail"; placeholderText: "name@example.com"; maximumLength: 120; inputMethodHints: Qt.ImhEmailCharactersOnly; Layout.fillWidth: true }
    PlainText { text: "Пароль"; color: theme.text; font.pixelSize: 14 }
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
    PlainText { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
    TextField { id: callsignField; objectName: "wizardCallsign"; placeholderText: "Наприклад, Сокіл"; maximumLength: 40; Layout.fillWidth: true }
    // Optional (owner 2026-12-22): a pilot invited to a group types the code once — the account and the join request.
    PlainText { visible: !root.addMode && root.cloudKnown; text: "Код групи"; color: theme.text; font.pixelSize: 14 }
    TextField { id: inviteField; objectName: "wizardInvite"; visible: !root.addMode && root.cloudKnown; placeholderText: "Якщо вас запросили: UH-XXXX-XXXX-XXXX (необов’язково)"; maximumLength: 40; font.family: "monospace"; Layout.fillWidth: true }
   }
   PlainText { text: "Пошта й пароль — ваш вхід на будь-якому ПК. Забудете пароль — задасте новий через пошту, дані лишаться."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  }

  // The letter's code: the account goes to the cloud (or, with no internet, later by itself).
  ColumnLayout {
   objectName: "wizardCode"
   visible: root.page === "code"
   Layout.fillWidth: true
   spacing: 10
   readonly property bool confirming: root.cloudKnown && cloudAccount.confirming
   PlainText { text: "Підтвердіть пошту"; color: theme.text; font.pixelSize: 22; font.bold: true }
   PlainText {
    objectName: "wizardCloudState"
    text: !root.cloudKnown ? "" : (cloudAccount.busy ? "Підключаю акаунт до хмари…"
      : (cloudAccount.state === "on" ? "✓ Акаунт у хмарі: на іншому ПК увійдіть поштою й паролем."
      : (cloudAccount.message !== "" ? cloudAccount.message : cloudAccount.status)))
    color: root.cloudKnown && cloudAccount.state === "on" ? theme.ok : theme.text
    font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    visible: parent.confirming && !cloudAccount.busy
    Layout.fillWidth: true
    spacing: 8
    TextField { id: cloudCode; objectName: "wizardCloudCode"; placeholderText: "Код із листа"; maximumLength: 20; Layout.fillWidth: true }
    Button {
     objectName: "wizardCloudConfirm"
     text: "Підтвердити"
     enabled: root.cloudKnown && !cloudAccount.busy && cloudCode.text.trim() !== ""
     onClicked: { cloudAccount.confirm(cloudCode.text); cloudCode.text = "" }
    }
    Button { objectName: "wizardCloudSendAgain"; text: "Надіслати ще раз"; flat: true; onClicked: cloudAccount.sendAgain() }
   }
   PlainText {
    visible: root.cloudKnown && cloudAccount.state !== "on"
    text: "Можна й пізніше: станція працює без хмари, а код попросить сама (у «Акаунті»)."
    color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  // Kind of server
  ColumnLayout {
   visible: root.page === "kind"
   spacing: 10
   PlainText { text: "Новий сервер"; color: theme.text; font.pixelSize: 22; font.bold: true }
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
      PlainText { text: (root.choice === modelData.key ? "◉  " : "○  ") + modelData.title; color: theme.text; font.pixelSize: 15; font.bold: true }
      PlainText { text: modelData.detail; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.leftMargin: 26 }
     }
    }
   }
  }

  // Server details: the group's name or the invitation code.
  ColumnLayout {
   visible: root.page === "details"
   spacing: 10
   PlainText { text: root.choice === "owner" ? "Ваш сервер групи" : "Доєднатися до сервера"; color: theme.text; font.pixelSize: 22; font.bold: true }
   GridLayout {
    columns: 2; columnSpacing: 12; rowSpacing: 8
    Layout.fillWidth: true
    PlainText { visible: root.choice === "owner"; text: "Назва групи"; color: theme.text; font.pixelSize: 14 }
    TextField { id: groupField; visible: root.choice === "owner"; objectName: "wizardGroup"; placeholderText: "Наприклад, Група Схід"; maximumLength: 40; Layout.fillWidth: true }
    PlainText { visible: root.choice === "member"; text: "Код запрошення"; color: theme.text; font.pixelSize: 14 }
    TextField { id: codeField; visible: root.choice === "member"; objectName: "wizardCode"; placeholderText: "Вставте код запрошення (UH-XXXX-XXXX-XXXX)"; maximumLength: 400; font.family: "monospace"; Layout.fillWidth: true }
   }
   GroupReach { objectName: "wizardGroupReach"; visible: root.page === "details" && root.choice === "owner"; Layout.fillWidth: true }
  }

  // Network (group server only)
  ColumnLayout {
   visible: root.page === "network"
   spacing: 10
   PlainText { text: root.choice === "owner" ? "Запуск групи" : "Підключення до групи"; color: theme.text; font.pixelSize: 22; font.bold: true }
   PlainText {
    objectName: "wizardGroupStatus"
    text: groupServer.message
    color: groupServer.status === "failed" || groupServer.status === "declined" ? theme.bad : theme.text
    font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   PlainText {
    objectName: "wizardGroupWait"
    visible: root.groupBusy
    text: "Зачекайте: «Далі» стане доступною, щойно цей крок закінчиться."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   // The retry button lives in «Сервери»: the message above may name it, and this page has none.
   PlainText {
    objectName: "wizardGroupRetry"
    visible: groupServer.status === "failed" || groupServer.status === "declined"
    text: "Кнопка «Спробувати ще» є в «Сервери» після переходу на новий сервер."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   PlainText {
    visible: root.choice === "owner" && groupServer.status === "ready"
    text: "Код запрошення для інших пілотів буде в «Сервери» після переходу на новий сервер."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   PlainText {
    visible: root.choice === "member" && groupServer.status === "waiting"
    text: "Можна вже працювати: станція сама підключиться до мережі групи, щойно це стане можливо."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  // Done
  ColumnLayout {
   visible: root.page === "done"
   spacing: 10
   PlainText { text: "Готово"; color: theme.text; font.pixelSize: 26; font.bold: true }
   PlainText {
    text: root.flow === "server"
     ? "Сервер додано. Станція перезапуститься на ньому — з його пристроями."
     : (root.addMode ? "Акаунт створено. Станція перезапуститься з ним. Сервери додаються в «Сервери»."
                     : "Акаунт «" + account.displayName + "» створено. Додайте пристрій кнопкою «＋ Додати пристрій», а сервер групи — у «Сервери».")
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  PlainText { visible: root.error !== ""; text: root.error; color: theme.bad; font.pixelSize: 13; objectName: "wizardError"; wrapMode: Text.WordWrap; Layout.fillWidth: true }

  RowLayout {
   Layout.fillWidth: true; Layout.topMargin: 6
   Button {
    objectName: "wizardLater"
    visible: root.canLeave
    text: root.addMode ? "Скасувати" : "Пізніше"; flat: true
    Layout.preferredHeight: theme.target
    onClicked: root.close()  // «Пізніше» postpones the setup (onAboutToHide)
   }
   Button {
    objectName: "wizardBack"
    enabled: !root.checking
    visible: root.page === "account" && !root.addMode || root.page === "details" || root.page === "signin"
    text: "‹ Назад"; flat: true
    Layout.preferredHeight: theme.target
    onClicked: root.back()
   }
   Item { Layout.fillWidth: true }
   PrimaryButton {
    objectName: "wizardNext"
    visible: root.page !== "signin"
    big: false
    enabled: !root.groupBusy && !((root.page === "code" || root.page === "account") && root.cloudHolds)
    text: root.checking ? "Перевіряю пошту…" : root.page === "welcome" ? "Почати"
      : (root.page === "account" ? "Створити акаунт"
      : (root.page === "details" || (root.page === "kind" && !root.server) ? "Додати сервер"
      : (root.page === "code" ? (root.cloudKnown && cloudAccount.state === "on" ? "Далі" : "Пізніше")
      : (root.page === "done" ? (root.flow === "server" ? "Перейти на сервер" : (root.addMode ? "Перейти на новий акаунт" : "До станції")) : "Далі"))))
    onClicked: root.next()
   }
  }
 }
}
