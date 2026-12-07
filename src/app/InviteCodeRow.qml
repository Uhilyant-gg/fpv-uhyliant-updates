import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The group's invitation code with a copy button and a hint.
ColumnLayout {
 id: root
 Theme { id: theme }
 spacing: 6
 property bool copied: false
 Text { text: "Код запрошення для інших пілотів"; color: theme.textDim; font.pixelSize: 13 }
 // A WireGuard group's code is long (it carries the hub's key and addresses): not shown, only copied (owner, 2026-12-07).
 readonly property bool longCode: groupServer.inviteCode.length > 30
 RowLayout {
  spacing: 8
  Layout.fillWidth: true
  Rectangle {
   visible: !root.longCode
   radius: 8; color: theme.surface2; border.color: theme.line
   Layout.fillWidth: root.longCode
   implicitWidth: root.longCode ? 400 : codeText.implicitWidth + 24
   implicitHeight: root.longCode ? codeText.implicitHeight + 16 : 44
   Text {
    id: codeText; objectName: "inviteCodeText"
    anchors.centerIn: parent
    width: root.longCode ? parent.width - 24 : implicitWidth
    text: groupServer.inviteCode; color: theme.text
    font.pixelSize: root.longCode ? 13 : 20; font.bold: true; font.family: "monospace"; font.letterSpacing: 1
    wrapMode: root.longCode ? Text.WrapAnywhere : Text.NoWrap
   }
  }
  Button {
   objectName: "inviteCopy"
   Layout.preferredWidth: root.longCode ? implicitWidth : 44; Layout.preferredHeight: 44
   Accessible.name: "Копіювати код"
   ToolTip.visible: hovered || root.copied; ToolTip.text: root.copied ? "Скопійовано" : "Копіювати код"
   onClicked: { groupServer.copyInviteCode(); root.copied = true; copiedTimer.restart() }
   contentItem: Text { text: root.longCode ? (root.copied ? "✓ Скопійовано" : "⧉ Копіювати код запрошення") : (root.copied ? "✓" : "⧉"); leftPadding: root.longCode ? 12 : 0; rightPadding: leftPadding; color: root.copied ? theme.ok : theme.text; font.pixelSize: root.longCode ? 14 : 20; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   Timer { id: copiedTimer; interval: 2000; onTriggered: root.copied = false }
  }
 }
 Text { text: "Надішліть код пілоту. Він введе його в «Доєднатися до сервера», а вам прийде запит на погодження."; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
}
