import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Signing in to a cloud account on a PC that has none: e-mail and password, or a new password by a letter.
ColumnLayout {
 id: root
 Theme { id: theme }
 property bool forgotten: false
 spacing: 10
 Text { text: root.forgotten ? "Новий пароль" : "Вхід в акаунт"; color: theme.text; font.pixelSize: 22; font.bold: true }
 Text {
  visible: !root.forgotten
  text: "Акаунт, сервери, пристрої, паролі камер і налаштування прийдуть з хмари самі."
  color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 GridLayout {
  columns: 2; columnSpacing: 12; rowSpacing: 8
  Layout.fillWidth: true
  Text { text: "Пошта"; color: theme.text; font.pixelSize: 14 }
  TextField { id: email; objectName: "cloudEmail"; placeholderText: "name@example.com"; maximumLength: 120; inputMethodHints: Qt.ImhEmailCharactersOnly; Layout.fillWidth: true }
  Text { visible: root.forgotten && cloudAccount.codeSent; text: "Код із листа"; color: theme.text; font.pixelSize: 14 }
  TextField { id: letter; visible: root.forgotten && cloudAccount.codeSent; objectName: "cloudLetterCode"; maximumLength: 20; Layout.fillWidth: true }
  Text { visible: password.visible; text: root.forgotten ? "Новий пароль" : "Пароль"; color: theme.text; font.pixelSize: 14 }
  TextField { id: password; visible: !root.forgotten || cloudAccount.codeSent; objectName: "cloudPassword"; echoMode: TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
  Text { visible: recovery.visible; text: "Код відновлення"; color: theme.text; font.pixelSize: 14 }
  TextField { id: recovery; visible: root.forgotten && cloudAccount.codeSent; objectName: "cloudRecovery"; placeholderText: "Якщо записували"; maximumLength: 40; font.family: "monospace"; Layout.fillWidth: true }
 }
 Text {
  visible: recovery.visible && recovery.text.trim() === ""
  text: "Без коду відновлення вхід повернеться, а дані в хмарі зітруться (на ПК, де вони є, завантажаться знову)."
  color: theme.warn; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 Text {
  objectName: "cloudSignInMessage"
  visible: text !== ""
  text: cloudAccount.busy ? "Зачекайте…" : cloudAccount.message
  color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 RecoveryCode { Layout.fillWidth: true }
 RowLayout {
  Layout.fillWidth: true
  visible: cloudAccount.recoveryCode === ""
  Button {
   objectName: "cloudForgot"
   text: root.forgotten ? "Я згадав пароль" : "Забули пароль?"
   flat: true
   onClicked: root.forgotten = !root.forgotten
  }
  Item { Layout.fillWidth: true }
  PrimaryButton {
   objectName: "cloudSubmit"
   big: false
   enabled: !cloudAccount.busy
   text: !root.forgotten ? "Увійти" : (cloudAccount.codeSent ? "Задати пароль" : "Надіслати лист")
   onClicked: {
    if (!root.forgotten) cloudAccount.signIn(email.text, password.text)
    else if (!cloudAccount.codeSent) cloudAccount.forgot(email.text)
    else cloudAccount.resetPassword(email.text, letter.text, password.text, recovery.text)
   }
  }
 }
}
