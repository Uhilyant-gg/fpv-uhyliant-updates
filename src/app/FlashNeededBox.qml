import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Камеру треба прошити цією станцією» (owner, 2026-12-05): a camera the station did not flash from scratch itself
// (or, in a group, no station of the group did) is never prepared. One button: flash it over the network
// (camera_reflash: the whole firmware, old settings wiped); when that cannot work, the adapter/programmer panel.
Column {
 id: root
 objectName: "flashNeeded"
 property string deviceId: ""
 signal adapterRequested()
 Theme { id: theme }
 readonly property bool known: typeof cameraPrepare !== "undefined" && cameraPrepare !== null
 readonly property var info: known && deviceId ? (cameraPrepare.states, cameraPrepare.flashFor(deviceId)) : ({})
 readonly property bool reflashKnown: typeof cameraReflash !== "undefined" && cameraReflash !== null
 readonly property var job: reflashKnown && deviceId ? (cameraReflash.states, cameraReflash.stateFor(deviceId)) : ({})
 readonly property bool working: job.state === "working"
 readonly property bool viaNetwork: info.way === "network" && !job.adapter
 visible: !!info.way
 spacing: 6
 Layout.fillWidth: true
 width: parent ? parent.width : 0
 Layout.preferredWidth: 200  // the texts wrap to whatever width the card gives

 Text {
  text: "Камеру треба прошити цією станцією"
  color: theme.bad
  font.pixelSize: 13; font.bold: true
  wrapMode: Text.WordWrap; width: root.width
 }
 Text {
  visible: text !== ""
  text: (root.info.reason || "") + " Станція довіряє лише камерам, які прошила з нуля сама або станція вашої групи."
  color: theme.textDim
  font.pixelSize: 11
  wrapMode: Text.WordWrap; width: root.width
 }
 Text {
  objectName: "flashJob"
  visible: !!root.job.text
  text: root.job.text || ""
  color: root.job.state === "failed" ? theme.bad : theme.warn
  font.pixelSize: 11; font.bold: root.working
  wrapMode: Text.WordWrap; width: root.width
 }
 PrimaryButton {
  objectName: "flashNeededButton"
  big: false
  enabled: !root.working && root.job.state !== "done"
  text: root.viaNetwork ? "Прошити по мережі" : "Прошити через адаптер"
  onClicked: root.viaNetwork ? cameraReflash.start(root.deviceId) : root.adapterRequested()
  HoverHint {
   text: root.viaNetwork
    ? "Станція сама завантажить офіційну прошивку OpenIPC, передасть її на камеру й прошиє зі стиранням усіх старих налаштувань. Інтернет на камері не потрібен. Потім камера підготується сама."
    : "Станція не може прошити цю камеру по мережі. Прошийте її через USB-UART адаптер або програматор: станція веде крок за кроком."
  }
 }
 Button {
  visible: root.viaNetwork && root.job.state === "failed"
  flat: true
  text: "Прошити через адаптер"
  onClicked: root.adapterRequested()
 }
}
