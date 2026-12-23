import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A problem told the same way everywhere:
//   what happened · what it means · likely cause · one action · technical details (hidden).
// Never a modal over the video: it is placed beside or above it by the screen that uses it.
Rectangle {
 id: root
 signal actionRequested()
 property string level: "problem"
 property string what: ""
 property string meaning: ""
 property string cause: ""
 property string actionText: ""
 property string details: ""
 property bool detailsOpen: false
 Theme { id: theme }
 implicitHeight: column.implicitHeight + 28
 radius: theme.radius
 color: theme.stateTint(level)
 border.color: theme.stateColor(level)
 ColumnLayout {
  id: column
  anchors.fill: parent
  anchors.margins: 14
  spacing: 6
  RowLayout {
   spacing: 10
   Layout.fillWidth: true
   PlainText { text: theme.stateIcon(root.level); color: theme.stateColor(root.level); font.pixelSize: 20; font.bold: true }
   PlainText { objectName: "problemWhat"; text: root.what; color: theme.text; font.pixelSize: 17; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  }
  PlainText { visible: text !== ""; text: root.meaning; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  PlainText { visible: root.cause !== ""; text: "Можлива причина: " + root.cause; color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  RowLayout {
   Layout.fillWidth: true
   Layout.topMargin: 4
   spacing: 10
   PrimaryButton { objectName: "problemAction"; visible: root.actionText !== ""; big: false; text: root.actionText; onClicked: root.actionRequested() }
   Button {
    objectName: "problemDetailsToggle"
    visible: root.details !== ""
    flat: true
    text: root.detailsOpen ? "Деталі ▾" : "Деталі ▸"
    implicitHeight: theme.target
    onClicked: root.detailsOpen = !root.detailsOpen
   }
   Item { Layout.fillWidth: true }
  }
  PlainText {
   objectName: "problemDetails"
   visible: root.detailsOpen && root.details !== ""
   text: root.details
   color: theme.textDim
   font.pixelSize: 12
   font.family: theme.mono
   wrapMode: Text.WrapAnywhere
   Layout.fillWidth: true
  }
 }
}
