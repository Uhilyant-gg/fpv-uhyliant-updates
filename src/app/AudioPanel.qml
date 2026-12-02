import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Sound from the camera, minimal (owner, 2026-12-02): loudness on this PC (🔊 turns it on/off), the
// camera's microphone and its sensitivity, the sound quality. While the flight screen is being set up
// (setupSim.active) the controls only look real: nothing goes to a camera, nothing plays.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 implicitWidth: 330
 implicitHeight: column.implicitHeight + 24

 readonly property bool demo: typeof setupSim !== "undefined" && setupSim !== null && setupSim.active
 readonly property var sim: demo ? setupSim.audio : ({})
 readonly property bool supported: demo || cameraFeatures.audioSupported
 readonly property bool muted: demo ? sim.muted === true : cameraAudio.muted
 readonly property int volume: demo ? Number(sim.volume || 0) : cameraAudio.volume
 readonly property bool mic: demo ? sim.mic === true : cameraFeatures.micEnabled
 readonly property int micVolume: demo ? Number(sim.micVolume || 0) : cameraFeatures.micVolume
 readonly property int rate: demo ? Number(sim.rate || 8000) : cameraFeatures.micRate
 function setMuted(v) { if (demo) setupSim.setAudio("muted", v); else cameraAudio.setMuted(v) }
 function setVolume(v) { if (demo) setupSim.setAudio("volume", v); else cameraAudio.setVolume(v) }
 function setMic(v) { if (demo) setupSim.setAudio("mic", v); else cameraFeatures.setMicEnabled(v) }
 function setMicVolume(v) { if (demo) setupSim.setAudio("micVolume", v); else cameraFeatures.setMicVolume(v) }
 function setRate(v) { if (demo) setupSim.setAudio("rate", v); else cameraFeatures.setMicRate(v) }

 component IconButton: Button {
  property string glyph: ""
  property bool crossed: false
  implicitWidth: 30; implicitHeight: 30; padding: 0; flat: true
  background: Rectangle { radius: 15; color: parent.hovered ? theme.hover : "transparent" }
  contentItem: Item {
   Text { visible: parent.parent.glyph.length === 1; anchors.centerIn: parent; text: parent.parent.glyph; color: root.fg; font.pixelSize: 15 }
   SidebarIcon { visible: parent.parent.glyph.length > 1; anchors.centerIn: parent; width: 20; height: 20; kind: parent.parent.glyph; muted: parent.parent.crossed; color: parent.parent.crossed ? root.sub : root.fg }
  }
 }
 component Choice: Button {
  property bool on: false
  implicitHeight: 28
  background: Rectangle { radius: 7; color: parent.on ? theme.okTint : (parent.hovered ? theme.hover : "transparent"); border.color: parent.on ? root.green : theme.line }
  contentItem: Text { text: parent.text; color: root.fg; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
 }

 ColumnLayout {
  id: column
  anchors.fill: parent
  anchors.margins: 12
  spacing: 6
  RowLayout {
   Layout.fillWidth: true
   Text { text: "Звук з камери"; color: root.fg; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true }
   IconButton { glyph: "✕"; onClicked: root.closeRequested() }
  }
  // Only what goes wrong is said: no sound in the firmware, the camera not answering...
  Text { objectName: "audioState"; visible: !root.demo && !cameraAudio.playing; text: cameraAudio.text; color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }

  RowLayout { // loudness on this PC; 🔊 turns the sound on and off (M)
   visible: root.supported
   Layout.fillWidth: true
   IconButton { objectName: "audioPlay"; glyph: "sound"; crossed: root.muted; onClicked: root.setMuted(!root.muted); HoverHint { text: root.muted ? "Увімкнути звук (M)." : "Вимкнути звук (M)." } }
   Slider { objectName: "audioVolume"; from: 0; to: 100; stepSize: 5; value: root.volume; enabled: !root.muted; onMoved: root.setVolume(value); Layout.fillWidth: true }
   Text { text: root.volume + "%"; color: root.sub; font.pixelSize: 12; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 38 }
  }
  RowLayout { // the camera's microphone and its sensitivity
   visible: root.supported
   Layout.fillWidth: true
   IconButton { objectName: "audioMic"; glyph: "mic"; crossed: !root.mic; onClicked: root.setMic(!root.mic); HoverHint { text: root.mic ? "Вимкнути мікрофон камери." : "Увімкнути мікрофон камери." } }
   Slider {
    id: micSlider
    objectName: "audioMicVolume"
    from: 1; to: 100; stepSize: 1
    value: Math.max(1, root.micVolume)
    enabled: root.mic && root.micVolume >= 0
    // Sent once the pilot lets go: every change restarts the camera's video for a moment.
    onPressedChanged: if (!pressed) root.setMicVolume(Math.round(value))
    Layout.fillWidth: true
   }
   Text { text: Math.round(micSlider.value); color: root.sub; font.pixelSize: 12; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 38 }
  }
  RowLayout { // how much bitrate the sound takes
   visible: root.supported && root.mic
   Layout.fillWidth: true
   spacing: 6
   component RateChoice: Choice {
    property int rate: 8000
    objectName: "audioRate" + rate
    Layout.fillWidth: true
    on: root.rate === rate
    onClicked: root.setRate(rate)
   }
   RateChoice { rate: 8000; text: "Мова"; HoverHint { text: "64 кбіт/с — найкраще через Starlink." } }
   RateChoice { rate: 16000; text: "Чіткіше"; HoverHint { text: "128 кбіт/с." } }
   RateChoice { rate: 48000; text: "Найкраще"; HoverHint { text: "384 кбіт/с." } }
  }
  Text {
   visible: root.supported
   text: "Зміни мікрофона на мить перезапускають відео камери."
   color: root.sub; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  Text { objectName: "audioMessage"; visible: !root.demo && cameraFeatures.message !== ""; text: cameraFeatures.message; color: root.green; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
 }
}
