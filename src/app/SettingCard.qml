import QtQuick
import QtQuick.Layouts

// A group of settings on a station settings page: a grey card with a bold title; `info` = the long explanation,
// under an ⓘ beside the title instead of a paragraph.
Rectangle {
 id: card
 property string title: ""
 property string info: ""
 default property alias content: body.data
 Theme { id: theme }
 Layout.fillWidth: true
 implicitHeight: body.implicitHeight + head.implicitHeight + 28
 radius: 10
 color: theme.winTile

 Row {
  id: head
  anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 10
  spacing: 6
  PlainText { text: card.title; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
  Icon {
   visible: card.info !== ""
   anchors.verticalCenter: parent.verticalCenter
   name: "info-circle"; size: 16; color: theme.winText2
   HoverHint { text: card.info; delay: 300; below: true }
  }
 }
 ColumnLayout {
  id: body
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: head.bottom
  anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.topMargin: 8
  spacing: 8
 }
}
