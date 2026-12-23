import QtQuick
import QtQuick.Controls
import QtQuick.Window

// The icons and buttons of a video in its own Windows window, the same as on a small window of the
// flight screen (owner, 2026-12-02): the source's icon and number with fit/fill on the left; full
// screen, OSD, back to the flight screen and close on the right. They show under the mouse and hide
// when it leaves or rests still for 6 s.
Item {
 id: root
 property Window window
 property string iconKind: "main"
 property int number: 0
 property bool showFit: true
 property bool fill: false
 property bool showOsd: true
 property bool osdOn: false
 property bool showClose: true
 property color fg: "#f4f7fb"
 signal fitToggled()
 signal osdToggled()
 signal attachRequested()
 signal closeRequested()
 property string objectPrefix: "detached"
 anchors.fill: parent
 z: 5

 HoverHandler { onPointChanged: if (hovered) tools.restart(); onHoveredChanged: if (hovered) tools.restart(); else tools.stop() }
 StillTimer { id: tools; interval: 6000 }
 Shortcut { sequence: "Esc"; enabled: root.window && root.window.visibility === Window.FullScreen; onActivated: root.window.visibility = Window.Windowed }

 component DTool: Button {
  width: 34; height: 28; padding: 0; font.pixelSize: 15
  background: Rectangle { radius: 6; color: parent.hovered || parent.checked ? "#e040566e" : "#cc132235"; border.color: "#5f7f9e" }
  contentItem: PlainText { text: parent.text; font: parent.font; color: root.fg; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
 }

 Rectangle {
  objectName: root.objectPrefix + "Badge"
  anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 8
  width: badgeRow.implicitWidth + 10; height: 26; radius: 6
  color: "#b30b1420"
  Row {
   id: badgeRow
   anchors.centerIn: parent
   spacing: 4
   SidebarIcon { width: 16; height: 16; kind: root.iconKind; color: root.fg; anchors.verticalCenter: parent.verticalCenter }
   PlainText { visible: root.number > 0; text: root.number; color: root.fg; font.pixelSize: 13; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
   DTool {
    objectName: root.objectPrefix + "Fit"
    visible: root.showFit && tools.running
    width: 26; height: 20; font.pixelSize: 12
    anchors.verticalCenter: parent.verticalCenter
    text: root.fill ? "▣" : "▭"
    onClicked: root.fitToggled()
    HoverHint { text: root.fill ? "Заповнено без чорних смуг. Натисніть — вписати весь кадр." : "Вписано весь кадр. Натисніть — заповнити вікно без чорних смуг." }
   }
  }
 }
 Row {
  objectName: root.objectPrefix + "Tools"
  visible: tools.running
  anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
  spacing: 4
  DTool {
   objectName: root.objectPrefix + "Fullscreen"
   readonly property bool full: root.window && root.window.visibility === Window.FullScreen
   text: "⤢"
   onClicked: root.window.visibility = full ? Window.Windowed : Window.FullScreen
   HoverHint { text: parent.full ? "Повернути у вікно (Esc)." : "На весь екран цього дисплея." }
  }
  DTool {
   objectName: root.objectPrefix + "OsdToggle"
   width: 44; font.pixelSize: 13
   visible: root.showOsd
   text: "OSD"; checkable: true; checked: root.osdOn
   onClicked: root.osdToggled()
   HoverHint { text: root.osdOn ? "Сховати OSD у цьому вікні." : "Показати OSD у цьому вікні." }
  }
  DTool {
   objectName: root.objectPrefix + "Attach"
   text: "⧈"
   onClicked: { if (root.window) root.window.visibility = Window.Windowed; root.attachRequested() }
   HoverHint { text: "Повернути на польотний екран." }
  }
  DTool {
   objectName: root.objectPrefix + "Close"
   visible: root.showClose
   text: "✕"
   onClicked: { if (root.window) root.window.visibility = Window.Windowed; root.closeRequested() }
   HoverHint { text: "Закрити. Потік стане на паузу і не витрачатиме бітрейт." }
  }
 }
}
