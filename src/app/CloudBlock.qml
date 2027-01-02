import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Акаунт»: the account is in the cloud by itself (owner 2026-12-21, plan step 2: one account, no switch). One line of
// state; the account's password only when the cloud needs it (an account made before, or the password changed on
// another PC); the letter's code while a new account waits for it. Each PC is signed in once (Windows' key store).
// «Забули пароль?» (owner 2026-12-22; also beside «Змінити пароль»): the letter goes at once, then its code and a new
// password in one step, whether the account is in the cloud already or only on this PC.
ColumnLayout {
 id: root
 objectName: "cloudBlock"
 Theme { id: theme }
 readonly property bool known: typeof cloudAccount !== "undefined" && cloudAccount !== null
 readonly property string cloudState: known ? cloudAccount.state : "off"
 readonly property bool confirming: known && cloudAccount.confirming
 readonly property bool forgotten: known && cloudAccount.forgotten
 // The password is asked only when the cloud cannot go on by itself (cloudAccount.note says so). Signed in, a note is
 // only a warning (the sign-in could not be kept): nothing to type.
 readonly property bool asksPassword: !confirming && !forgotten && known && cloudAccount.note !== "" && account.email !== "" && cloudState !== "on" && cloudState !== "offline"
 spacing: 8
 PlainText {
  objectName: "cloudStatus"
  text: root.known ? cloudAccount.status : ""
  color: root.cloudState === "on" && !root.forgotten ? theme.ok : (root.cloudState === "offline" || root.asksPassword || root.confirming || root.forgotten ? theme.warn : theme.textDim)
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
  Button {
   objectName: "cloudForgotPassword"
   text: "Забули пароль?"; flat: true
   enabled: root.known && !cloudAccount.busy && !account.inFlight
   onClicked: { password.text = ""; cloudAccount.forgotPassword() }
  }
 }
 // The letter is sent: its code and the new password.
 RowLayout {
  visible: root.forgotten
  Layout.fillWidth: true
  spacing: 8
  TextField { id: letter; objectName: "cloudForgottenCode"; placeholderText: "Код із листа"; maximumLength: 20; Layout.preferredWidth: 130 }
  TextField { id: fresh; objectName: "cloudForgottenPassword"; echoMode: eye.shown ? TextInput.Normal : TextInput.Password; placeholderText: "Новий пароль, від 8 символів"; maximumLength: 128; Layout.fillWidth: true }
  Button {
   id: eye
   property bool shown: false
   Layout.preferredWidth: 40; Layout.preferredHeight: 40
   Accessible.name: shown ? "Сховати пароль" : "Показати пароль"
   ToolTip.visible: hovered; ToolTip.text: Accessible.name
   onClicked: shown = !shown
   contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: eye.shown ? "eye-off" : "eye"; color: theme.text } }
  }
  Button {
   objectName: "cloudForgottenSet"
   text: "Задати пароль"
   enabled: root.known && !cloudAccount.busy && !account.inFlight && letter.text.trim() !== "" && fresh.text !== ""
   Layout.preferredHeight: theme.target
   onClicked: cloudAccount.newPassword(letter.text, fresh.text)
  }
 }
 RowLayout {
  visible: root.forgotten
  Layout.fillWidth: true
  spacing: 8
  Item { Layout.fillWidth: true }
  Button {
   objectName: "cloudForgottenAgain"
   text: "Надіслати ще раз"; flat: true
   enabled: root.known && !cloudAccount.busy && !account.inFlight
   onClicked: cloudAccount.forgotPassword()
  }
  Button {
   objectName: "cloudForgottenCancel"
   text: "Скасувати"; flat: true
   enabled: root.known && !cloudAccount.busy
   onClicked: cloudAccount.cancelForgotten()
  }
 }
 // Set, cancelled or too old: what was typed does not stay (a wrong code or no internet keeps it for another try).
 onForgottenChanged: { letter.text = ""; fresh.text = ""; eye.shown = false }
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
 PlainText {
  objectName: "cloudMessage"
  visible: text !== ""
  text: !root.known ? "" : (cloudAccount.busy ? "Зачекайте…" : cloudAccount.message)
  color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
}
