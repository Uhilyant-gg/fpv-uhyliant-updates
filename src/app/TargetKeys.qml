import QtQuick

// The flight screen's capture keys. `active`: the flight screen, not while arranging the OSD.
// T switches target capture on/off, like the «Захват цілі» tile (owner 2026-12-11).
// Esc is the flight screen's ONE Esc (two enabled Esc shortcuts both do nothing): the held target first (released at
// once, also while it is searched for), else `escaped` (Main.qml: a full-screen window back, then the video).
Item {
 id: root
 property bool active: true
 signal escaped()
 readonly property var model: typeof cameraZone !== "undefined" && cameraZone ? cameraZone : null
 readonly property var look: typeof targetLook !== "undefined" && targetLook ? targetLook : null
 Shortcut {
  objectName: "targetKeyT"
  sequence: "T"
  enabled: root.active && root.look !== null
  onActivated: root.look.toggle()
 }
 Shortcut {
  objectName: "flightEsc"
  sequence: "Esc"
  enabled: root.active
  onActivated: {
   if (root.model !== null && root.model.hasTarget === true) root.model.clearTarget()
   else root.escaped()
  }
 }
}
