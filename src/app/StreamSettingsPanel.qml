import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The picture of one stream (its ⚙ on the side panel): the camera's own «Картинка» (CameraPictureBox), set on the
// camera, so it is in the recording, the broadcast and the encoder too. Fit/fill is a button by the window's number;
// the quality presets are switched on the top bar (owner, 2026-12-02).
// This PC's own brightness/contrast/saturation/shadows/sharpness («Лише на цьому ПК») are gone (owner, 2026-12-10,
// his recording of 2.1.5: «приберай, але потрібно щоб був антитуман»): they doubled the camera's and a forgotten −95
// darkened his picture. «Антитуман» stays as one switch (the video card of this PC); «Чіткість відео» is in the camera ⚙ on the home screen (owner 2026-12-10).
// The window never runs past the space it is given (``maxHeight``): what does not fit scrolls inside.
// «Камера 2 · USB» (owner 2026-12-16): the same window with what applies to it (UsbCameraBox: name, preset, sending or
// not; «Антитуман»); the main camera's «Картинка» (brightness, exposure…) is the sensor's and does not apply.
Item {
 Theme { id: theme }
 id: root
 objectName: "streamSettingsPanel"
 signal closeRequested()
 property var stream: ({})
 property real maxHeight: 100000  // the popup's room on the flight screen
 property color fg: theme.text
 property color sub: theme.textDim
 property int revision: 0  // «Антитуман» re-read after a change
 function value(key) { root.revision; return (extraWindows.display(stream.id || "") || {})[key] }
 // A stream of an Uhiles camera: its own picture (owner, 2026-12-09: «ці налаштування мають бути на польотному
 // екрані в значку налаштування біля потоку»).
 readonly property bool usb: stream.kind === "thermal"
 readonly property bool ours: !usb && (stream.deviceId || "") !== "" && typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null
                              ? (connectionsRuntime.statuses, connectionsRuntime.oursFor(stream.deviceId)) : false
 implicitWidth: 460  // the same for every state: nothing jumps
 implicitHeight: Math.min(head.implicitHeight + body.implicitHeight + 30, maxHeight)

 RowLayout {
  id: head
  anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
  Text { text: root.stream.name || "Потік"; color: root.fg; font.pixelSize: 16; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
  Button {
   objectName: "streamSettingsClose"
   text: "Закрити"; flat: true; implicitHeight: 28
   onClicked: root.closeRequested()
   contentItem: Text { text: parent.text; color: root.fg; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
  }
 }
 Flickable {
  id: scroller
  objectName: "streamSettingsScroll"
  anchors { left: parent.left; right: parent.right; top: head.bottom; bottom: parent.bottom; leftMargin: 12; rightMargin: 4; topMargin: 6; bottomMargin: 12 }
  contentWidth: width
  contentHeight: body.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  interactive: contentHeight > height
  ScrollBar.vertical: ScrollBar { policy: scroller.contentHeight > scroller.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
  ColumnLayout {
   id: body
   width: scroller.width - 10  // room for the scroll bar
   spacing: 6
   UsbCameraBox {
    visible: root.usb && shown
   }
   CameraPictureBox {
    id: cameraBox
    // The CAMERA's id, never the stream's («Тести 2.1.3»: the stream's id has no camera, the block never showed).
    deviceId: root.ours ? (root.stream.deviceId || "") : ""
    watching: root.visible && root.ours
   }
   // «Антитуман»: this PC's video card, for this stream's window (any camera).
   Rectangle { visible: cameraBox.visible || root.usb; Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 4; color: theme.line }
   RowLayout {
    Layout.fillWidth: true
    spacing: 8
    Switch {
     id: antifog
     objectName: "pictureAntifog"
     palette.dark: theme.accent  // on looked like off (Basic style, our theme's greys)
     checked: root.value("antifog") === true
     onToggled: { extraWindows.setDisplay(root.stream.id || "", "antifog", checked); root.revision++ }
     HoverHint { text: "Прибирає білу пелену туману й серпанку: глибше чорне, живіші кольори. Робить відеокарта цього ПК, камера не змінюється."; delay: 600 }
    }
    Text {
     objectName: "antifogLabel"
     text: "Антитуман"; color: root.fg; font.pixelSize: 13; Layout.fillWidth: true
     HoverHint { text: "Прибирає білу пелену туману й серпанку: глибше чорне, живіші кольори. Робить відеокарта цього ПК, камера не змінюється."; delay: 600 }
    }
   }
   Text {
    objectName: "streamSettingsNotOurs"
    visible: !cameraBox.visible && !root.usb
    text: "Яскравість, витримку й інше можна змінювати лише на камері з прошивкою Uhiles: тоді вони з’являться тут."
    color: root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
 }
}
