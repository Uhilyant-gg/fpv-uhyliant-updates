import QtQuick
import QtQuick.Controls

// The flight bar's last minute of the link (owner 2026-12-10), one bar a second, newest on the right:
//   top — the link's quality: green good, amber losses, red many losses or an outage (no video);
//   under it — the delay to the screen, coloured by the same thresholds as «Зв’язок» (link_watch.BANDS).
// The data are linkWatch.graph (link_watch.py), the same minute the «Зв’язок» window draws. Hover: that second's numbers.
Item {
 Theme { id: theme }
 id: root
 objectName: "linkStrips"
 property var graph: ({})
 readonly property var lost: graph.lost || []
 readonly property var lossValues: (graph.loss || {}).values || []
 readonly property var lossLevels: (graph.loss || {}).levels || []
 readonly property var delayValues: (graph.delay || {}).values || []
 readonly property var delayLevels: (graph.delay || {}).levels || []
 readonly property var times: graph.at || []
 readonly property int count: Math.max(lost.length, lossLevels.length, delayLevels.length)
 property int slots: Math.max(20, Math.min(60, Math.floor(width / 2)))
 readonly property int first: Math.max(0, count - slots)
 readonly property bool hovered: mouse.containsMouse
 readonly property int hoverIndex: {
  if (!mouse.containsMouse) return -1
  var i = first + Math.floor(mouse.mouseX / (width / slots)) - (slots - Math.min(slots, count))
  return i >= first && i < count ? i : -1
 }
 implicitWidth: 120
 implicitHeight: 24

 function colorOf(level) { return level === "bad" ? theme.bad : (level === "warn" ? theme.warn : (level === "ok" ? theme.ok : "transparent")) }
 // A second's quality: an outage is red whatever the loss said.
 function qualityLevel(i) { return lost[i] === true ? "bad" : (lossLevels[i] || "") }
 function num(v) { return (Math.abs(v) < 10 && v !== Math.round(v) ? v.toFixed(1) : String(Math.round(v))).replace(".", ",") }
 function describe(i) {
  if (i < 0) return ""
  var parts = [times[i] || ""]
  if (lost[i] === true) parts.push("відео немає (обрив)")
  else if (lossValues[i] !== null && lossValues[i] !== undefined) parts.push("втрати " + num(Number(lossValues[i])) + " %")
  else parts.push("відео немає")
  parts.push(delayValues[i] !== null && delayValues[i] !== undefined ? "затримка " + Math.round(Number(delayValues[i])) + " мс" : "затримка невідома")
  return parts.join(" · ")
 }

 Rectangle { anchors.fill: parent; color: theme.surface2; radius: 3 }
 Column {
  anchors.fill: parent
  anchors.margins: 2
  spacing: 2
  // Quality: tall, so the colours are seen at a glance.
  Row {
   objectName: "linkStripQuality"
   width: parent.width; height: Math.round((parent.height - 2) * 0.62)
   Repeater {
    model: root.slots
    Item {
     readonly property int at: root.first + index - (root.slots - Math.min(root.slots, root.count))
     width: parent.width / root.slots; height: parent.height
     Rectangle {
      readonly property string level: parent.at >= root.first && parent.at < root.count ? root.qualityLevel(parent.at) : ""
      anchors.fill: parent; anchors.rightMargin: width > 2 ? 1 : 0
      color: level !== "" ? root.colorOf(level) : theme.hover
      opacity: level !== "" ? 1 : 0.6
      visible: parent.at >= root.first && parent.at < root.count
     }
    }
   }
  }
  // Delay: a thin strip whose colour follows the delay.
  Row {
   objectName: "linkStripDelay"
   width: parent.width; height: parent.height - 2 - Math.round((parent.height - 2) * 0.62)
   Repeater {
    model: root.slots
    Item {
     readonly property int at: root.first + index - (root.slots - Math.min(root.slots, root.count))
     width: parent.width / root.slots; height: parent.height
     Rectangle {
      readonly property string level: parent.at >= root.first && parent.at < root.count ? (root.delayLevels[parent.at] || "") : ""
      anchors.fill: parent; anchors.rightMargin: width > 2 ? 1 : 0
      color: level !== "" ? root.colorOf(level) : theme.hover
      opacity: level !== "" ? 1 : 0.6
      visible: parent.at >= root.first && parent.at < root.count
     }
    }
   }
  }
 }
 Rectangle { // the hovered second
  visible: root.hoverIndex >= 0
  x: (root.hoverIndex - root.first + (root.slots - Math.min(root.slots, root.count))) * root.width / root.slots
  width: Math.max(2, root.width / root.slots); height: root.height
  color: "transparent"; border.color: theme.text; border.width: 1
 }
 // Hover only: a click goes through to «Зв’язок».
 MouseArea { id: mouse; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
 ToolTip {
  objectName: "linkStripsTip"
  visible: root.hoverIndex >= 0
  text: root.describe(root.hoverIndex) + "\nВерхня смуга — якість (зелена — добре, жовта — втрати, червона — багато втрат або обрив); нижня — затримка до екрана: зелена до 150 мс, жовта до 300 мс, червона — більше."
  y: root.height + 6
 }
}
