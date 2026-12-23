import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The group's invitation code with a copy button and a hint.
ColumnLayout {
 id: root
 Theme { id: theme }
 spacing: 6
 property bool copied: false
 // Extra controls right next to the copy button (ServerPanel: «Новий код»).
 default property alias extra: copyRow.data
 PlainText { text: "Код запрошення для інших пілотів"; color: theme.textDim; font.pixelSize: 13 }
 // The code is never shown, only copied (owner, 2026-12-07: a WireGuard code is too long).
 RowLayout {
  id: copyRow
  spacing: 8
  Layout.fillWidth: true
  Button {
   objectName: "inviteCopy"
   Layout.preferredHeight: 44
   Accessible.name: "Копіювати код запрошення"
   onClicked: { groupServer.copyInviteCode(); root.copied = true; copiedTimer.restart() }
   contentItem: PlainText { text: root.copied ? "✓ Скопійовано" : "⧉ Копіювати код запрошення"; leftPadding: 12; rightPadding: 12; color: root.copied ? theme.ok : theme.text; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   Timer { id: copiedTimer; interval: 2000; onTriggered: root.copied = false }
  }
 }
 PlainText { text: "Надішліть код пілоту. Він вставить його в «Доєднатися до сервера», а вам прийде запит на погодження."; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
}
