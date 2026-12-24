import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A question in the look of «Вийти з FPV Uhyliant?» (audit E13): its own Ukrainian buttons, never a Dialog's
// standard ones (those read «Yes», «No», «Cancel»).
Popup {
 id: ask
 property string heading: ""
 property string message: ""
 property bool warning: false
 property string cancelText: "Скасувати"
 property string confirmText: ""
 property string textName: ""
 property string cancelName: ""
 property string confirmName: ""
 signal confirmed()
 Theme { id: theme }
 modal: true
 // Only its buttons answer it, never a click outside or Esc (owner 2.1.14).
 closePolicy: Popup.NoAutoClose
 anchors.centerIn: Overlay.overlay
 width: Math.min(460, Overlay.overlay ? Overlay.overlay.width - 40 : 460)
 padding: 22
 background: Rectangle { color: theme.glassDense; radius: 14; border.color: theme.lineStrong }
 contentItem: ColumnLayout {
  spacing: 12
  PlainText {
   objectName: "askHeading"
   text: ask.heading
   color: theme.text; font.pixelSize: 22; font.bold: true
   wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  PlainText {
   objectName: ask.textName
   text: ask.message
   color: ask.warning ? theme.bad : theme.textDim; font.pixelSize: 14
   wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  RowLayout {
   Layout.fillWidth: true
   spacing: 10
   Item { Layout.fillWidth: true }
   Button {
    objectName: ask.cancelName
    text: ask.cancelText
    Layout.preferredHeight: theme.target
    onClicked: ask.close()
   }
   Button {
    objectName: ask.confirmName
    text: ask.confirmText
    font.bold: true
    Layout.preferredHeight: theme.target
    onClicked: { ask.close(); ask.confirmed() }
    background: Rectangle { radius: theme.radius; color: parent.hovered ? theme.badTint : theme.surface2; border.color: theme.bad }
   }
  }
 }
}
