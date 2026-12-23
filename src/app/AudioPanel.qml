import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Sound from the camera's microphone (owner, 2026-12-09): nothing to set up on the camera, only this PC's side:
// on/off (🔊, M) and the loudness, with a meter that shows the sound is alive. Whether the recording and the broadcast
// carry the sound is their own choice («Запис відео» / «Трансляція»), muted here or not.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 implicitWidth: 300
 implicitHeight: column.implicitHeight + 24

 readonly property bool muted: cameraAudio.muted
 readonly property int volume: cameraAudio.volume
 // How loud the camera's sound is (RMS, the hiss already taken out and «Підсилення» added by the station): −60 … 0 dBFS → 0 … 1
 // Does the camera's sound go into the recording / the broadcast («Запис відео», «Трансляція»: «… звук»)
 function soundTo(which) {
  try { return (which === "dvr" ? dvrRuntime : broadcastRuntime).options.sound !== "0" } catch (e) { return true }
 }
 readonly property real meter: Math.max(0, Math.min(1, (cameraAudio.level + 60) / 60))

 component IconButton: Button {
  property string glyph: ""
  property bool crossed: false
  implicitWidth: 30; implicitHeight: 30; padding: 0; flat: true
  background: Rectangle { radius: 15; color: parent.hovered ? theme.hover : "transparent" }
  contentItem: Item {
   PlainText { visible: parent.parent.glyph.length === 1; anchors.centerIn: parent; text: parent.parent.glyph; color: root.fg; font.pixelSize: 15 }
   SidebarIcon { visible: parent.parent.glyph.length > 1; anchors.centerIn: parent; width: 20; height: 20; kind: parent.parent.glyph; muted: parent.parent.crossed; color: parent.parent.crossed ? root.sub : root.fg }
  }
 }

 ColumnLayout {
  id: column
  anchors.fill: parent
  anchors.margins: 12
  spacing: 8
  RowLayout {
   Layout.fillWidth: true
   PlainText { text: "Звук з камери"; color: root.fg; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true }
   IconButton { glyph: "✕"; onClicked: root.closeRequested() }
  }
  PlainText { objectName: "audioState"; text: cameraAudio.text; color: cameraAudio.playing ? root.green : root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }

  RowLayout { // loudness on this PC; 🔊 turns the sound on and off (S)
   Layout.fillWidth: true
   IconButton { objectName: "audioPlay"; glyph: "sound"; crossed: root.muted; onClicked: cameraAudio.toggleMute(); HoverHint { text: root.muted ? "Увімкнути звук (S)." : "Вимкнути звук (S)." } }
   Slider { objectName: "audioVolume"; from: 0; to: 100; stepSize: 5; value: root.volume; enabled: !root.muted; onMoved: cameraAudio.setVolume(value); Layout.fillWidth: true }
   PlainText { text: root.volume + "%"; color: root.sub; font.pixelSize: 12; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 38 }
  }
  RowLayout { // «Підсилення» (owner 2026-12-17: «тихо чути»): the station makes the sound louder, by itself or by hand
   Layout.fillWidth: true
   PlainText { text: "Підсилення"; color: root.fg; font.pixelSize: 12; Layout.fillWidth: true }
   PlainText { objectName: "audioGainText"; text: "+" + Math.round(gainSlider.value) + " дБ"; color: root.sub; font.pixelSize: 12 }
   WinCheckBox {
    objectName: "audioGainAuto"
    text: "Авто"
    font.pixelSize: 12
    checked: cameraAudio.gainAuto
    onToggled: cameraAudio.setGainAuto(checked)
    hint: "Станція сама робить тихий звук гучним, а гучний не обрізається. Тиша й шум між звуками не підсилюються."
   }
  }
  Slider {
   id: gainSlider
   objectName: "audioGain"
   from: 0; to: cameraAudio.gainMax; stepSize: 1
   value: cameraAudio.gainAuto ? cameraAudio.gainNow : cameraAudio.gainDb
   enabled: !cameraAudio.gainAuto
   opacity: enabled ? 1 : 0.5
   onMoved: cameraAudio.setGainDb(Math.round(value))
   Layout.fillWidth: true
   HoverHint { text: cameraAudio.gainAuto ? "«Авто» саме робить звук гучним; зніміть «Авто», щоб задати вручну." : "Наскільки станція робить звук гучнішим: 0 … +" + cameraAudio.gainMax + " дБ." }
  }
  Rectangle { // how loud the microphone is now (after «Підсилення»): shows the sound is alive even when muted here
   objectName: "audioMeter"
   Layout.fillWidth: true
   Layout.preferredHeight: 6
   radius: 3
   color: theme.hover
   Rectangle {
    width: parent.width * root.meter
    height: parent.height
    radius: 3
    color: cameraAudio.clipping ? theme.warn : root.green
    Behavior on width { NumberAnimation { duration: 90 } }
   }
  }
  PlainText { // the camera's input ran out of room: the loudest part of the sound is cut
   objectName: "audioClipping"
   visible: cameraAudio.clipping
   text: "Звук гучніший, ніж витримує мікрофон камери — найгучніше обрізається."
   color: theme.warn; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  PlainText {
   objectName: "audioWhere"
   text: "Шум мікрофона станція приглушує сама, тихий звук підсилює. Звук: у запис — " + (root.soundTo("dvr") ? "так" : "ні")
         + ", у трансляцію — " + (root.soundTo("broadcast") ? "так" : "ні") + "."
   color: root.sub; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
  }
 }
}
