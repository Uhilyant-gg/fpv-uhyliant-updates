import QtQuick
import QtQuick.Controls

// The main video's own buttons on the flight screen (owner, 2026-12-07, option «Б»: never in the way): small,
// half see-through, bottom-RIGHT (the battery and the arming time of the OSD are at the top left); they appear only when the mouse moves over the video and fade out 2 s after it stops
// (they stay while the mouse is on them); never shown with the mouse outside the video or resting. «▭ / ▣» = «Вписати» (the whole frame,
// black bars) or «Заповнити» (no bars, the frame's edges cut off; never stretched); «⤢» = on the whole screen.
// Put it over the video area; it takes no clicks but its buttons'.
Item {
 id: root
 objectName: "mainVideoToolsArea"
 property bool fill: false
 property bool canFill: true
 property bool full: false
 property bool hidden: false  // while the OSD is arranged
 // Only the buttons' row is a window over the video (VideoZoom.blockers), never this whole area: listed whole, every
 // left click on the video was «in a window» and no target was captured (owner 2.1.27: «ліва кнопка перестала
 // працювати для захвату цілі»). Hidden (faded out), the row blocks nothing.
 readonly property Item buttons: tools
 signal fillToggled()
 signal fullToggled()
 anchors.fill: parent

 HoverHandler { onPointChanged: if (hovered) shown.restart(); onHoveredChanged: if (hovered) shown.restart(); else shown.stop() }
 StillTimer { id: shown; interval: 2000 }

 component VideoTool: Button {
  property bool lit: false
  width: 28; height: 24; padding: 0; font.pixelSize: 14
  hoverEnabled: true
  onHoveredChanged: if (hovered) shown.restart()
  background: Rectangle { radius: 5; color: parent.hovered || parent.lit ? "#9940566e" : "#66132235"; border.color: "#805f7f9e" }
  contentItem: PlainText { text: parent.text; font: parent.font; color: "#f4f7fb"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
 }

 Row {
  id: tools
  objectName: "mainVideoTools"
  // Kept while the mouse is on a button; half see-through, full only under the mouse.
  readonly property bool wanted: (shown.running || fitButton.hovered || fullButton.hovered) && !root.hidden
  opacity: wanted ? (fitButton.hovered || fullButton.hovered ? 1 : 0.6) : 0
  Behavior on opacity { NumberAnimation { duration: 250 } }
  visible: opacity > 0.01
  anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 8
  spacing: 3
  VideoTool {
   id: fitButton
   objectName: "mainVideoFit"
   visible: root.canFill
   text: root.fill ? "▣" : "▭"
   onClicked: root.fillToggled()
   HoverHint { text: root.fill ? "Заповнено: без чорних смуг, краї кадру обрізано. Натисніть — вписати весь кадр (F)." : "Вписано весь кадр, з чорними смугами. Натисніть — заповнити екран без смуг, краї кадру обріжуться (F)." }
  }
  VideoTool {
   id: fullButton
   objectName: "mainVideoFullscreen"
   text: "⤢"
   lit: root.full
   onClicked: root.fullToggled()
   HoverHint { text: root.full ? "Повернути як було (F11 або Esc)." : "На весь екран: лише відео, без панелі, поверх панелі задач Windows (F11). Esc — назад." }
  }
 }
}
