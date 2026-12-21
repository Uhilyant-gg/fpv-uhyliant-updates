import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Акаунт» → «Хмара»: one line of state; the password is asked only to turn it on (or after it changed elsewhere).
ColumnLayout {
 id: root
 objectName: "cloudBlock"
 Theme { id: theme }
 readonly property bool known: typeof cloudAccount !== "undefined" && cloudAccount !== null
 readonly property string cloudState: known ? cloudAccount.state : "off"
 readonly property bool asksPassword: cloudState === "off" || cloudState === "password"
 property bool askingCode: false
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
    : "Увімкніть — і акаунт, пристрої, паролі камер і налаштування будуть на будь-якому вашому ПК. Дані шифруються вашим паролем."
  color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 RowLayout {
  visible: (root.asksPassword && account.email !== "") || root.askingCode
  Layout.fillWidth: true
  spacing: 8
  TextField { id: password; objectName: "cloudEnablePassword"; echoMode: TextInput.Password; placeholderText: "Пароль акаунта"; maximumLength: 128; Layout.fillWidth: true }
  Button {
   objectName: "cloudEnable"
   text: root.askingCode ? "Новий код" : (root.cloudState === "off" ? "Увімкнути" : "Увійти")
   enabled: root.known && !cloudAccount.busy
   Layout.preferredHeight: theme.target
   onClicked: {
    if (root.askingCode) { cloudAccount.newRecoveryCode(password.text); root.askingCode = false }
    else cloudAccount.enable(password.text)
    password.text = ""
   }
  }
 }
 Text {
  objectName: "cloudMessage"
  visible: text !== ""
  text: !root.known ? "" : (cloudAccount.busy ? "Зачекайте…" : cloudAccount.message)
  color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 RecoveryCode { Layout.fillWidth: true }
 RowLayout {
  visible: root.cloudState === "on" || root.cloudState === "offline"
  spacing: 10
  Button { objectName: "cloudNewCode"; text: root.askingCode ? "Скасувати" : "Новий код відновлення"; flat: true; onClicked: root.askingCode = !root.askingCode }
  Button { objectName: "cloudOff"; text: "Вимкнути на цьому ПК"; flat: true; onClicked: cloudAccount.disable() }
 }
}
