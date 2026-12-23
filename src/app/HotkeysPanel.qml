import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Гарячі клавіші» (owner 2026-12-11): every key of the station from HotkeyList.qml, grouped, «клавіша — що робить».
// The groups of the screen the pilot is on come first (`flight`).
Item {
 id: root
 Theme { id: theme }
 HotkeyList { id: list }
 property bool flight: false
 signal closeRequested()
 readonly property var ordered: {
  var mine = [], rest = []
  var here = root.flight ? "flight" : "home"
  for (var i = 0; i < list.groups.length; i++) {
   var g = list.groups[i]
   if (g.screen === here || g.screen === "all") mine.push(g)
   else rest.push(g)
  }
  return mine.concat(rest)
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 10
  RowLayout {
   Layout.fillWidth: true
   PlainText { text: "ГАРЯЧІ КЛАВІШІ"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "hotkeysClose"; text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  PlainText {
   text: root.flight ? "Спершу — клавіші польотного екрана." : "Більшість клавіш працює на польотному екрані."
   color: theme.textDim; font.pixelSize: 13
   Layout.fillWidth: true; wrapMode: Text.WordWrap
  }
  ScrollView {
   id: scroll
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   contentWidth: availableWidth
   ColumnLayout {
    width: scroll.availableWidth
    spacing: 14
    Repeater {
     objectName: "hotkeysGroups"
     model: root.ordered
     delegate: ColumnLayout {
      required property var modelData
      Layout.fillWidth: true
      spacing: 4
      PlainText {
       text: modelData.title + (modelData.screen === "flight" ? " · польотний екран" : "")
       color: theme.accent; font.pixelSize: 14; font.bold: true
      }
      Repeater {
       model: modelData.keys
       delegate: RowLayout {
        required property var modelData
        Layout.fillWidth: true
        spacing: 12
        Rectangle {
         Layout.preferredWidth: 190
         Layout.alignment: Qt.AlignTop
         implicitHeight: keyText.implicitHeight + 8
         radius: 6
         color: theme.surface2
         border.color: theme.line
         PlainText {
          id: keyText
          anchors.fill: parent; anchors.margins: 4
          text: modelData.label
          color: theme.text; font.pixelSize: 13; font.bold: true
          horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
         }
        }
        PlainText {
         text: modelData.text
         color: theme.text; font.pixelSize: 14
         Layout.fillWidth: true; wrapMode: Text.WordWrap
         Layout.alignment: Qt.AlignVCenter
        }
       }
      }
     }
    }
   }
  }
 }
}
