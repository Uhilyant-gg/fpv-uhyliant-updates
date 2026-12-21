import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The cloud account's recovery code, shown once: written down or copied, then «Я записав».
ColumnLayout {
 id: root
 objectName: "recoveryCode"
 Theme { id: theme }
 readonly property string code: typeof cloudAccount !== "undefined" && cloudAccount !== null ? cloudAccount.recoveryCode : ""
 visible: code !== ""
 spacing: 8
 Text { text: "Код відновлення"; color: theme.warn; font.pixelSize: 16; font.bold: true }
 TextEdit {
  id: codeText
  objectName: "recoveryCodeText"
  text: root.code
  readOnly: true
  selectByMouse: true
  color: theme.text
  font.family: "monospace"; font.pixelSize: 20; font.bold: true
  wrapMode: TextEdit.WrapAnywhere
  Layout.fillWidth: true
 }
 Text {
  text: "Запишіть і сховайте: станція покаже його лише зараз. Без нього після забутого пароля дані з хмари не повернути."
  color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 RowLayout {
  spacing: 10
  Button {
   objectName: "recoveryCodeCopy"
   text: "Копіювати"
   Layout.preferredHeight: theme.target
   onClicked: { codeText.selectAll(); codeText.copy(); codeText.deselect() }
  }
  Button {
   objectName: "recoveryCodeNoted"
   text: "Я записав"
   Layout.preferredHeight: theme.target
   onClicked: cloudAccount.recoveryNoted()
  }
 }
}
