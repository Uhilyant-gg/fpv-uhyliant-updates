import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One setting of a station settings page (approved window design): the name on the left, a segmented control on the
// right, the same width on every row. A segment's objectName is «prefix-value»; its hint says more under the mouse.
RowLayout {
 id: row
 property string label: ""
 property string prefix: ""
 property var values: []      // [{value, text, hint}]
 property string current: ""
 signal chosen(string value)
 Theme { id: theme }
 Layout.fillWidth: true
 spacing: 10

 PlainText { text: row.label; color: theme.winText; font.family: theme.font; font.pixelSize: 14; Layout.preferredWidth: 120; elide: Text.ElideRight }
 Rectangle {
  Layout.fillWidth: true
  implicitHeight: 34
  radius: 8
  color: "transparent"
  border.width: 1
  border.color: theme.winBorderStrong
  opacity: row.enabled ? 1 : 0.5
  Row {
   id: segments
   anchors.fill: parent
   anchors.margins: 2
   Repeater {
    model: row.values
    delegate: Button {
     id: segment
     required property var modelData
     objectName: row.prefix + "-" + modelData.value
     readonly property bool on: row.current === modelData.value
     width: segments.width / row.values.length
     height: segments.height
     padding: 0
     text: modelData.text
     onClicked: row.chosen(modelData.value)
     HoverHint { text: segment.modelData.hint || "" }
     background: Rectangle { radius: 6; color: segment.on ? theme.winAccentBg : (segment.hovered ? theme.winBg : "transparent"); border.width: segment.on ? 1 : 0; border.color: theme.winAccentBorder }
     contentItem: PlainText { text: segment.text; color: segment.on ? theme.winAccentText : theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: segment.on ? Font.DemiBold : Font.Normal; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
    }
   }
  }
 }
}
