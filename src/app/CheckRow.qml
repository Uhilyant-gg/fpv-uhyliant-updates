import QtQuick
import QtQuick.Layouts

// One readiness line: icon + name, what the station sees, and the state as icon + word.
Rectangle {
 id: root
 property string label: ""
 property string detail: ""
 property string level: "unknown"
 property string stateLabel: ""
 Theme { id: theme }
 implicitHeight: Math.max(theme.target + 8, column.implicitHeight + 18)
 radius: 8
 color: theme.surface2
 border.color: theme.normalize(level) === "problem" ? theme.bad : theme.line
 RowLayout {
  anchors.fill: parent
  anchors.leftMargin: 14
  anchors.rightMargin: 12
  spacing: 12
  Rectangle {
   Layout.preferredWidth: 28; Layout.preferredHeight: 28; radius: 14
   color: theme.stateTint(root.level)
   border.color: theme.stateColor(root.level)
   Text { anchors.centerIn: parent; text: theme.stateIcon(root.level); color: theme.stateColor(root.level); font.pixelSize: 14; font.bold: true }
  }
  ColumnLayout {
   id: column
   Layout.fillWidth: true
   spacing: 1
   Text { text: root.label; color: theme.text; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
   Text { visible: text !== ""; text: root.detail; color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight }
  }
  Text {
   text: root.stateLabel || theme.stateWord(root.level)
   color: theme.stateColor(root.level)
   font.pixelSize: 13
   font.bold: true
  }
 }
}
