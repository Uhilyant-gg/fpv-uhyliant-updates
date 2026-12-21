import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Акаунт»: the account is in the cloud by itself (owner 2026-12-21, plan step 2: one account, no switch). One line of
// state; the account's password only when the cloud needs it (an account made before, or the password changed on
// another PC); the letter's code while a new account waits for it. Each PC is signed in once (Windows' key store).
ColumnLayout {
 id: root
 objectName: "cloudBlock"
 Theme { id: theme }
 readonly property bool known: typeof cloudAccount !== "undefined" && cloudAccount !== null
 readonly property string cloudState: known ? cloudAccount.state : "off"
 readonly property bool confirming: known && cloudAccount.confirming
 // The password is asked only when the cloud cannot go on by itself (cloudAccount.note says so).
 readonly property bool asksPassword: !confirming && known && cloudAccount.note !== "" && account.email !== ""
 spacing: 8
 Text {
  objectName: "cloudStatus"
  text: root.known ? cloudAccount.status : ""
  color: root.cloudState === "on" ? theme.ok : (root.cloudState === "offline" || root.asksPassword || root.confirming ? theme.warn : theme.textDim)
  font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 RowLayout {
  visible: root.asksPassword
  Layout.fillWidth: true
  spacing: 8
  TextField { id: password; objectName: "cloudEnablePassword"; echoMode: TextInput.Password; placeholderText: "Пароль акаунта"; maximumLength: 128; Layout.fillWidth: true }
  Button {
   objectName: "cloudEnable"
   text: "Увійти"
   enabled: root.known && !cloudAccount.busy && password.text !== ""
   Layout.preferredHeight: theme.target
   onClicked: { cloudAccount.enable(password.text); password.text = "" }
  }
 }
 RowLayout {
  visible: root.confirming
  Layout.fillWidth: true
  spacing: 8
  TextField { id: code; objectName: "cloudConfirmCode"; placeholderText: "Код із листа"; maximumLength: 20; Layout.fillWidth: true }
  Button {
   objectName: "cloudConfirm"
   text: "Підтвердити"
   enabled: root.known && !cloudAccount.busy && code.text.trim() !== ""
   Layout.preferredHeight: theme.target
   onClicked: { cloudAccount.confirm(code.text); code.text = "" }
  }
  Button {
   objectName: "cloudSendAgain"
   text: "Надіслати ще раз"; flat: true
   enabled: root.known && !cloudAccount.busy
   onClicked: cloudAccount.sendAgain()
  }
 }
 Text {
  objectName: "cloudMessage"
  visible: text !== ""
  text: !root.known ? "" : (cloudAccount.busy ? "Зачекайте…" : cloudAccount.message)
  color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
}
