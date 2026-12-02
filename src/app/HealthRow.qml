import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One line of a diagnostic window: a coloured dot, what it is, its state in words. The grey
// explanation opens with a click on the line (owner, 2026-12-02), so the window stays short.
RowLayout {
 id: row
 Theme { id: theme }
 property string title: ""
 property string value: ""
 property string detail: ""
 property color dot: theme.textDim
 property bool expanded: false
 default property alias extra: slot.data
 Layout.fillWidth: true
 spacing: 12
 Rectangle { width: 12; height: 12; radius: 6; color: row.dot; Layout.alignment: Qt.AlignTop; Layout.topMargin: 5 }
 ColumnLayout {
  Layout.fillWidth: true
  spacing: 2
  RowLayout {
   Layout.fillWidth: true
   spacing: 6
   Text { text: row.title; color: theme.textDim; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
   Text { visible: row.detail !== ""; text: row.expanded ? "▾" : "▸"; color: theme.textFaint; font.pixelSize: 12 }
  }
  Text { text: row.value; color: theme.text; font.pixelSize: 16; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
  Text { objectName: "healthRowDetail"; visible: row.expanded && row.detail !== ""; text: row.detail; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
  Item { id: slot; Layout.fillWidth: true; implicitHeight: childrenRect.height; visible: children.length > 0 }
 }
 TapHandler { enabled: row.detail !== ""; onTapped: row.expanded = !row.expanded }
 HoverHandler { enabled: row.detail !== ""; cursorShape: Qt.PointingHandCursor }
}
