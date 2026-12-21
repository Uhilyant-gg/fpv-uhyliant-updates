import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Акаунт» → «Хмара»: one line of state; the password is asked only to turn it on (or after it changed elsewhere).
// Each PC is signed in once: the session stays in the PC's key store. A new cloud account waits for the code from
// its letter (the address is confirmed before the account exists).
ColumnLayout {
 id: root
 objectName: "cloudBlock"
 Theme { id: theme }
 readonly property bool known: typeof cloudAccount !== "undefined" && cloudAccount !== null
 readonly property string cloudState: known ? cloudAccount.state : "off"
 readonly property bool confirming: known && cloudAccount.confirming
 readonly property bool asksPassword: !confirming && (cloudState === "off" || cloudState === "password")
 spacing: 8
 Text { text: "Хмара"; color: theme.text; font.pixelSize: 16; font.bold: true }
 Text {
  objectName: "cloudStatus"
  text: root.known ? cloudAccount.status : ""
  color: root.cloudState === "on" ? theme.ok : (root.cloudState === "off" ? theme.textDim : theme.warn)
  font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 Text {
  visible: root.cloudState === "off"
  text: account.email === "" ? "Вкажіть пошту вище — тоді акаунт, пристрої й налаштування будуть на будь-якому вашому ПК."
    : "Увімкніть — і акаунт, пристрої, паролі камер і налаштування будуть на будь-якому вашому ПК. Забудете пароль — задасте новий через пошту, дані лишаться."
  color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 RowLayout {
  visible: root.asksPassword && account.email !== ""
  Layout.fillWidth: true
  spacing: 8
  TextField { id: password; objectName: "cloudEnablePassword"; echoMode: TextInput.Password; placeholderText: "Пароль акаунта"; maximumLength: 128; Layout.fillWidth: true }
  Button {
   objectName: "cloudEnable"
   text: root.cloudState === "off" ? "Увімкнути" : "Увійти"
   enabled: root.known && !cloudAccount.busy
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
 }
 Text {
  objectName: "cloudMessage"
  visible: text !== ""
  text: !root.known ? "" : (cloudAccount.busy ? "Зачекайте…" : cloudAccount.message)
  color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 RowLayout {
  visible: root.cloudState === "on" || root.cloudState === "offline"
  spacing: 10
  Button { objectName: "cloudOff"; text: "Вимкнути на цьому ПК"; flat: true; onClicked: cloudAccount.disable() }
 }
}
