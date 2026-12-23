import QtQuick

// A small ring over the video: the probable landing area of the drone itself, moved away from the
// centre in the direction the drone would drift. The camera is assumed to look along the aircraft
// heading with a horizontal field of view of 120 degrees; roll, pitch and the real lens are ignored,
// so this is a coarse direction hint, not a geometric projection of the ground. Read-only: the item
// only draws; it never touches the aircraft.
Item {
 id: root
 objectName: "landingMarker"
 property var prediction: ({})
 property real heading: NaN
 property real scaleFactor: 1
 property bool active: false
 // A 120-degree camera is the usual FPV lens; the assumption is documented in the operations doc.
 readonly property real hfovHalfRad: Math.PI / 3
 readonly property bool available: active && prediction.available === true
 readonly property bool headingKnown: typeof heading === "number" && isFinite(heading)
 // Drift direction relative to where the camera looks, clamped to the lens.
 readonly property real relativeDeg: {
  if (!headingKnown || !available) return 0
  var value = Number(prediction.bearing)
  if (!isFinite(value)) return 0
  var raw = ((value - heading + 540) % 360) - 180
  return Math.max(-60, Math.min(60, raw))
 }
 readonly property real shift: available && headingKnown
  ? Math.tan(relativeDeg * Math.PI / 180) / Math.tan(hfovHalfRad)
  : 0
 readonly property real ringRadius: {
  if (!available) return 0
  var uncertainty = Number(prediction.uncertainty)
  if (!isFinite(uncertainty) || uncertainty < 0) uncertainty = 0
  var distance = Math.max(1, Number(prediction.distance) || 0)
  var ratio = Math.max(0.05, Math.min(2.0, uncertainty / distance))
  return (13 + 24 * ratio) * scaleFactor
 }
 readonly property real centreX: width / 2 + shift * (width / 2 - Math.max(26 * scaleFactor, width * 0.12))
 readonly property real centreY: height / 2
 readonly property color ringColor: prediction.confidence === "good" ? "#35e0a1" : "#ffcf70"
 visible: available

 Rectangle {
  objectName: "landingMarkerRing"
  width: root.ringRadius * 2
  height: width
  radius: width / 2
  x: root.centreX - width / 2
  y: root.centreY - height / 2
  color: Qt.rgba(0, 0, 0, 0.16)
  border.width: Math.max(1.5, 2 * root.scaleFactor)
  border.color: root.ringColor
  opacity: root.prediction.confidence === "good" ? 0.9 : 0.8
 }
 // Cross at the predicted centre (inertial continuation); the ring around it is the uncertainty.
 // Fixed size in screen pixels; the dark bars under the coloured ones keep it visible on any video.
 Item {
  id: cross
  objectName: "landingMarkerCross"
  readonly property real arm: 14 * root.scaleFactor
  readonly property real line: Math.max(1.5, 1.5 * root.scaleFactor)
  readonly property real outline: line + 2
  width: arm
  height: arm
  x: root.centreX - width / 2
  y: root.centreY - height / 2
  Rectangle { objectName: "landingMarkerCrossShadowH"; width: cross.arm + 2; height: cross.outline; x: -1; y: (cross.arm - height) / 2; color: "#cc000000" }
  Rectangle { objectName: "landingMarkerCrossShadowV"; width: cross.outline; height: cross.arm + 2; x: (cross.arm - width) / 2; y: -1; color: "#cc000000" }
  Rectangle { objectName: "landingMarkerCrossH"; width: cross.arm; height: cross.line; y: (cross.arm - height) / 2; color: root.ringColor }
  Rectangle { objectName: "landingMarkerCrossV"; width: cross.line; height: cross.arm; x: (cross.arm - width) / 2; color: root.ringColor }
 }
 PlainText {
  objectName: "landingMarkerDistance"
  visible: root.prediction.available === true
  text: root.prediction.distanceText || ""
  color: "#f4f7fb"
  style: Text.Outline
  styleColor: "#cc000000"
  font.pixelSize: 11 * root.scaleFactor
  font.bold: true
  x: Math.max(0, Math.min(root.width - width, root.centreX - width / 2))
  y: root.centreY + root.ringRadius + 3 * root.scaleFactor
 }
}
