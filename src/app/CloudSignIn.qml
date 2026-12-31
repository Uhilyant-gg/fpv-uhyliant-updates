import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Signing in to a cloud account on a PC that has none: e-mail and password, or a new password by a letter.
ColumnLayout {
 id: root
 Theme { id: theme }
 property bool forgotten: false
 property alias mail: email.text
 spacing: 10
 PlainText { text: root.forgotten ? "Новий пароль" : "Вхід в акаунт"; color: theme.text; font.pixelSize: 22; font.bold: true }
 PlainText {
  visible: !root.forgotten
  text: "Акаунт, сервери, пристрої, паролі камер і налаштування прийдуть з хмари самі."
  color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 GridLayout {
  columns: 2; columnSpacing: 12; rowSpacing: 8
  Layout.fillWidth: true
  PlainText { text: "Пошта"; color: theme.text; font.pixelSize: 14 }
  TextField { id: email; objectName: "cloudEmail"; placeholderText: "name@example.com"; maximumLength: 120; inputMethodHints: Qt.ImhEmailCharactersOnly; Layout.fillWidth: true }
  PlainText { visible: root.forgotten && cloudAccount.codeSent; text: "Код із листа"; color: theme.text; font.pixelSize: 14 }
  TextField { id: letter; visible: root.forgotten && cloudAccount.codeSent; objectName: "cloudLetterCode"; maximumLength: 20; Layout.fillWidth: true }
  PlainText { visible: password.visible; text: root.forgotten ? "Новий пароль" : "Пароль"; color: theme.text; font.pixelSize: 14 }
  TextField { id: password; visible: !root.forgotten || cloudAccount.codeSent; objectName: "cloudPassword"; echoMode: TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
 }
 PlainText {
  visible: root.forgotten
  text: cloudAccount.codeSent ? "Введіть код із листа й новий пароль — усі дані акаунта лишаться." : "Надішлемо на пошту код, щоб задати новий пароль. Дані акаунта не зникнуть."
  color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 PlainText {
  objectName: "cloudSignInMessage"
  visible: text !== ""
  text: cloudAccount.busy ? "Зачекайте…" : cloudAccount.message
  color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 RowLayout {
  Layout.fillWidth: true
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
    else cloudAccount.resetPassword(email.text, letter.text, password.text)
   }
  }
 }
}
