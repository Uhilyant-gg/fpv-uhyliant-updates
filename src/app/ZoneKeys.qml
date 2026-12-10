import QtQuick

// The zone's keys on the flight screen (owner 2026-12-10): Z switches the zone on/off, like the «Зона» tile (the tile's
// click; an image without the zone has nothing to switch). `active`: the flight screen, not while arranging the OSD.
Item {
 id: root
 property bool active: true
 readonly property var model: typeof cameraZone !== "undefined" && cameraZone ? cameraZone : null
 Shortcut {
  objectName: "zoneKeyZ"
  sequence: "Z"
  enabled: root.active && root.model !== null && root.model.available === true
  onActivated: root.model.toggle()
 }
}
