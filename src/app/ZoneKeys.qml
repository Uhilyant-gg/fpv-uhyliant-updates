import QtQuick

// The flight screen's zone keys (owner 2026-12-10). `active`: the flight screen, not while arranging the OSD.
// Z switches the zone on/off, like the «Зона» tile (an image without the zone has nothing to switch).
// T switches target capture on/off, like the «Захват цілі» tile (owner 2026-12-11).
// Esc is the flight screen's ONE Esc (two enabled Esc shortcuts both do nothing): the zone's target first (its window
// closes at once, also while it is searched for), else `escaped` (Main.qml: a full-screen window back, then the video).
Item {
 id: root
 property bool active: true
 signal escaped()
 readonly property var model: typeof cameraZone !== "undefined" && cameraZone ? cameraZone : null
 Shortcut {
  objectName: "zoneKeyZ"
  sequence: "Z"
  enabled: root.active && root.model !== null && root.model.available === true
  onActivated: root.model.toggle()
 }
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
