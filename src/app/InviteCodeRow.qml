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
 RowLayout {
  spacing: 8
  Rectangle {
   radius: 8; color: theme.surface2; border.color: theme.line
   implicitWidth: codeText.implicitWidth + 24; implicitHeight: 44
   Text { id: codeText; objectName: "inviteCodeText"; anchors.centerIn: parent; text: groupServer.inviteCode; color: theme.text; font.pixelSize: 20; font.bold: true; font.family: "monospace"; font.letterSpacing: 1 }
  }
  Button {
   objectName: "inviteCopy"
   Layout.preferredWidth: 44; Layout.preferredHeight: 44
   Accessible.name: "Копіювати код"
   ToolTip.visible: hovered || root.copied; ToolTip.text: root.copied ? "Скопійовано" : "Копіювати код"
   onClicked: { groupServer.copyInviteCode(); root.copied = true; copiedTimer.restart() }
   contentItem: Text { text: root.copied ? "✓" : "⧉"; color: root.copied ? theme.ok : theme.text; font.pixelSize: 20; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   Timer { id: copiedTimer; interval: 2000; onTriggered: root.copied = false }
  }
 }
 Text { text: "Надішліть код пілоту. Він введе його в «Доєднатися до сервера», а вам прийде запит на погодження."; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
}
