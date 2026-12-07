import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Layouts of the additional windows, as little pictures of the screen: only the main video, as
// last time, the ready ones (picture in picture, map in the corner, all in a row) and the pilot's own.
// Nothing opens unless the pilot presses it; what each tile does is said in its hint.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color accent: theme.ok
 implicitWidth: grid.implicitWidth + 24
 implicitHeight: grid.implicitHeight + 24

 // A tile: a tiny 16:9 screen with the windows of the arrangement drawn on it.
 component Tile: Button {
  id: tile
  property var shapes: []
  property string badge: ""
  property bool dashed: false
  property alias deletable: del.visible
  signal deleteRequested()
  implicitWidth: 104
  implicitHeight: 70
  padding: 0
  background: Rectangle {
   radius: 10
   color: tile.down ? theme.pressed : (tile.hovered ? theme.pressed : theme.surface2)
   border.color: tile.hovered ? theme.lineStrong : theme.line
   border.width: tile.dashed ? 0 : 1
  }
  contentItem: Item {
   Rectangle { // the screen
    id: screen
    anchors.centerIn: parent
    width: 76; height: 43; radius: 4
    color: tile.dashed ? "transparent" : theme.pressed
    border.color: tile.dashed ? root.sub : theme.lineStrong
    border.width: tile.dashed ? 1.5 : 1
    Repeater {
     model: tile.shapes
     Rectangle {
      required property var modelData
      x: modelData.x * screen.width
      y: modelData.y * screen.height
      width: Math.max(8, modelData.w * screen.width)
      height: width * 9 / 16
      radius: 2
      color: root.accent
      opacity: 0.9
     }
    }
   }
   Text { // a symbol in the middle (plus, history)
    visible: tile.badge !== ""
    anchors.centerIn: screen
    text: tile.badge
    color: root.fg
    font.pixelSize: tile.dashed ? 24 : 16
    font.bold: true
    style: Text.Outline; styleColor: theme.surface2
   }
   Rectangle { // delete, only on a saved layout under the mouse
    id: del
    visible: false
    opacity: tile.hovered ? 1 : 0
    anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 3
    width: 20; height: 20; radius: 10
    color: delArea.containsMouse ? theme.bad : theme.surface2
    border.color: theme.bad
    Text { anchors.centerIn: parent; text: "✕"; color: root.fg; font.pixelSize: 10 }
    MouseArea { id: delArea; anchors.fill: parent; hoverEnabled: true; onClicked: tile.deleteRequested() }
    Behavior on opacity { NumberAnimation { duration: 120 } }
   }
  }
 }

 GridLayout {
  id: grid
  anchors.centerIn: parent
  columns: 3
  rowSpacing: 8
  columnSpacing: 8

  Tile {
   objectName: "layoutMainOnly"
   onClicked: { extraWindows.closeAll(); root.closeRequested() }
   HoverHint { text: "Тільки основне відео" }
  }
  Tile {
   objectName: "layoutLast"
   enabled: extraWindows.canRestore
   opacity: enabled ? 1 : 0.4
   shapes: extraWindows.lastWindows
   badge: "↺"
   onClicked: { extraWindows.restoreLast(); root.closeRequested() }
   HoverHint { text: "Як минулого разу" }
  }
  Repeater {
   model: extraWindows.standardLayouts
   delegate: Tile {
    required property var modelData
    objectName: "layoutStandard"
    shapes: modelData.windows
    onClicked: { extraWindows.applyStandard(modelData.key); root.closeRequested() }
    HoverHint { text: modelData.name }
   }
  }
  Repeater {
   model: extraWindows.layouts
   delegate: Tile {
    required property var modelData
    required property int index
    objectName: "layoutApply"
    shapes: modelData.windows
    deletable: true
    onClicked: { extraWindows.applyLayout(index); root.closeRequested() }
    onDeleteRequested: extraWindows.deleteLayout(index)
    HoverHint { text: modelData.name + " · вікон: " + modelData.count + ". Натисніть, щоб відкрити; ✕ — видалити." }
   }
  }
  Tile {
   objectName: "layoutFree"
   badge: "✥"
   checkable: true
   checked: extraWindows.freePlacement
   onClicked: extraWindows.setFreePlacement(!extraWindows.freePlacement)
   background: Rectangle {
    radius: 10
    color: extraWindows.freePlacement ? theme.pressed : theme.surface2
    border.color: extraWindows.freePlacement ? theme.accent : theme.line
    border.width: extraWindows.freePlacement ? 2 : 1
   }
   HoverHint { text: extraWindows.freePlacement ? "Вільне розміщення увімкнено: вікно стоїть точно там, куди ви його поставили, і такого розміру, як ви зробили. На інше вікно не ляже — зупиниться поруч. Натисніть, щоб станція знову розставляла вікна сама." : "Вільне розміщення: ставте вікна куди завгодно й будь-якого розміру. Одне на одне вони не лягають — вікно зупиниться поруч із сусіднім." }
  }
  Tile {
   objectName: "layoutSave"
   dashed: true
   badge: "＋"
   enabled: extraWindows.openCount > 0
   opacity: enabled ? 1 : 0.4
   onClicked: extraWindows.saveLayout()
   HoverHint { text: "Зберегти поточне розташування вікон" }
  }
 }
}
