import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// First setup of the station: welcome, account (local / own server / join), network, done.
// Also used to add another account to this station ("addMode": starts at the account step).
Popup {
 id: root
 objectName: "firstRunWizard"
 Theme { id: theme }
 property bool addMode: false
 property int step: 0
 property string choice: "local"
 property string error: ""
 modal: true
 closePolicy: Popup.NoAutoClose
 anchors.centerIn: Overlay.overlay
 width: Math.min(760, (parent ? parent.width : 800) - 40)
 padding: 28
 background: Rectangle { color: theme.surface; radius: 16; border.color: theme.lineStrong }

 function begin(add) {
  addMode = add === true
  step = addMode ? 1 : 0
  choice = "local"; error = ""
  callsignField.text = addMode ? "" : account.callsign
  emailField.text = ""
  groupField.text = ""
  codeField.text = ""
  passwordField.text = ""
  stationField.text = account.stationName
  open()
 }
 function createAccount() {
  var extra = choice === "owner" ? groupField.text : (choice === "member" ? codeField.text : "")
  if (choice !== "local" && passwordField.text.length < 8) { error = "Пароль має бути щонайменше з 8 символів."; return }
  error = account.createAccount(choice, callsignField.text, emailField.text, stationField.text, extra)
  if (error !== "") return
  // The group is set up now, with the password just typed; the password is not kept.
  if (choice !== "local") groupServer.setUp(account.lastCreatedId, passwordField.text)
  passwordField.text = ""
  step = 2
 }

 contentItem: ColumnLayout {
  spacing: 16
  // Steps as dots.
  RowLayout {
   spacing: 6
   Repeater {
    model: ["Вітання", "Акаунт", "Мережа", "Готово"]
    delegate: RowLayout {
     required property var modelData
     required property int index
     spacing: 6
     Rectangle { width: 22; height: 22; radius: 11; color: index <= root.step ? theme.accent : theme.surface2; border.color: theme.line
      Text { anchors.centerIn: parent; text: index < root.step ? "✓" : (index + 1); color: index <= root.step ? theme.onAccent : theme.textDim; font.pixelSize: 11; font.bold: true } }
     Text { text: modelData; color: index === root.step ? theme.text : theme.textDim; font.pixelSize: 13; font.bold: index === root.step }
     Rectangle { visible: index < 3; width: 24; height: 1; color: theme.line }
    }
   }
  }

  // 0. Welcome
  ColumnLayout {
   visible: root.step === 0
   spacing: 10
   Text { text: "Вітаємо у FPV Uhyliant"; color: theme.text; font.pixelSize: 26; font.bold: true }
   Text {
    text: "Налаштуймо станцію: акаунт і мережа. Це займе хвилину." + (devicesModel.items.length ? "\nВаші камери (" + devicesModel.items.length + ") і налаштування перейдуть у ваш акаунт." : "")
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  // 1. Account
  ColumnLayout {
   visible: root.step === 1
   spacing: 10
   Text { text: root.addMode ? "Новий акаунт" : "Ваш акаунт"; color: theme.text; font.pixelSize: 22; font.bold: true }
   Repeater {
    model: [
     {key: "local", title: "Працювати локально", detail: "Лише на цьому комп’ютері. Увійти на сервер можна пізніше — камери й налаштування перейдуть разом.", ready: true},
     {key: "owner", title: "Створити свій сервер", detail: "Ця станція стане сервером вашої групи, ви — власник. Інші пілоти приєднуються за кодом.", ready: true},
     {key: "member", title: "Доєднатися до сервера", detail: "Код запрошення від власника. Новий пілот чекає погодження; пілот групи на іншому ПК входить одразу своїм паролем.", ready: true}
    ]
    delegate: Button {
     required property var modelData
     objectName: "wizardChoice-" + modelData.key
     Layout.fillWidth: true
     Layout.preferredHeight: 66
     enabled: modelData.ready
     onClicked: root.choice = modelData.key
     background: Rectangle { radius: 10; color: root.choice === modelData.key ? theme.surface2 : "transparent"; border.color: root.choice === modelData.key ? theme.accent : theme.line; border.width: root.choice === modelData.key ? 2 : 1 }
     contentItem: ColumnLayout {
      spacing: 2
      Text { text: (root.choice === modelData.key ? "◉  " : "○  ") + modelData.title; color: parent.parent.enabled ? theme.text : theme.textFaint; font.pixelSize: 15; font.bold: true }
      Text { text: modelData.detail; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.leftMargin: 26 }
     }
    }
   }
   GridLayout {
    columns: 2; columnSpacing: 12; rowSpacing: 8
    Layout.fillWidth: true; Layout.topMargin: 6
    Text { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
    TextField { id: callsignField; objectName: "wizardCallsign"; placeholderText: "Наприклад, Сокіл"; maximumLength: 40; Layout.fillWidth: true }
    Text { text: "Пошта для відновлення"; color: theme.text; font.pixelSize: 14 }
    TextField { id: emailField; objectName: "wizardEmail"; placeholderText: "name@example.com"; maximumLength: 120; inputMethodHints: Qt.ImhEmailCharactersOnly; Layout.fillWidth: true }
    Text { visible: root.choice === "owner"; text: "Назва групи"; color: theme.text; font.pixelSize: 14 }
    TextField { id: groupField; visible: root.choice === "owner"; objectName: "wizardGroup"; placeholderText: "Наприклад, Група Схід"; maximumLength: 40; Layout.fillWidth: true }
    Text { visible: root.choice === "member"; text: "Код запрошення"; color: theme.text; font.pixelSize: 14 }
    TextField { id: codeField; visible: root.choice === "member"; objectName: "wizardCode"; placeholderText: "XXXXX-XXXXX-XXXXX-XXXXX"; maximumLength: 30; font.family: "monospace"; Layout.fillWidth: true }
    Text { visible: root.choice !== "local"; text: "Пароль"; color: theme.text; font.pixelSize: 14 }
    TextField { id: passwordField; visible: root.choice !== "local"; objectName: "wizardPassword"; echoMode: TextInput.Password; placeholderText: "Щонайменше 8 символів"; maximumLength: 128; Layout.fillWidth: true }
    Text { visible: !root.addMode; text: "Назва станції"; color: theme.text; font.pixelSize: 14 }
    TextField { id: stationField; visible: !root.addMode; objectName: "wizardStation"; placeholderText: "Наприклад, Станція 1 (необов’язково)"; maximumLength: 40; Layout.fillWidth: true }
   }
   Text { visible: root.error !== ""; text: root.error; color: theme.bad; font.pixelSize: 13; objectName: "wizardError" }
  }

  // 2. Network
  ColumnLayout {
   visible: root.step === 2
   spacing: 10
   Text { text: "Мережа"; color: theme.text; font.pixelSize: 22; font.bold: true }
   Text {
    visible: root.choice === "local"
    text: "Локальний акаунт працює без сервера групи. Коли увійдете на сервер (меню «Акаунт»), станція сама підключиться до мережі ZeroTier групи."
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    visible: root.choice !== "local"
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
   Text { visible: root.choice === "local" || groupServer.status === "failed"; text: "ZeroTier на цьому комп’ютері: " + (connectionsRuntime.zerotierText || "не знайдено"); color: theme.text; font.pixelSize: 14 }
  }

  // 3. Done
  ColumnLayout {
   visible: root.step === 3
   spacing: 10
   Text { text: "Готово"; color: theme.text; font.pixelSize: 26; font.bold: true }
   Text {
    text: root.addMode ? "Акаунт «" + callsignField.text + "» створено. Станція перезапуститься з ним — його камери й налаштування." : "Акаунт «" + account.displayName + "» створено. Додайте камеру кнопкою «＋ Додати камеру»."
    color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  RowLayout {
   Layout.fillWidth: true; Layout.topMargin: 6
   Button {
    objectName: "wizardLater"
    visible: root.step < 2
    text: root.addMode ? "Скасувати" : "Пізніше"; flat: true
    Layout.preferredHeight: theme.target
    onClicked: { if (!root.addMode) account.dismissSetup(); root.close() }
   }
   Item { Layout.fillWidth: true }
   PrimaryButton {
    objectName: "wizardNext"
    big: false
    text: root.step === 0 ? "Почати" : (root.step === 1 ? "Створити акаунт" : (root.step === 2 ? "Далі" : (root.addMode ? "Перейти на новий акаунт" : "До станції")))
    onClicked: {
     if (root.step === 0) root.step = 1
     else if (root.step === 1) root.createAccount()
     else if (root.step === 2) root.step = 3
     else { root.close(); if (root.addMode) account.switchTo(account.lastCreatedId) }
    }
   }
  }
 }
}
