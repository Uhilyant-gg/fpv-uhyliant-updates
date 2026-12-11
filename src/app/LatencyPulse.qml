import QtQuick
import QtQuick.Controls

// The flight bar's delay pulse (owner 2026-12-10, in place of the two strips): the last minute of the delay to the
// screen as a line, one point a second, newest on the right, and the delay right now as a number beside it.
//   colours — the chain's thresholds (link_watch.BANDS: delay amber over 150 ms, red over 300; ping over 100 / 200);
//   right now clearly above the minute's own normal (link_watch.spike) — the number and the last stretch lit at once;
//   an outage (no video) — a red column, losses — an amber/red tick at the bottom.
// The data are linkWatch.graph (link_watch.py), the same minute the «Зв’язок» window draws. Hover: that second's numbers.
Item {
 Theme { id: theme }
 id: root
 objectName: "latencyPulse"
 property var graph: ({})
 // Which line: "delay" (to the screen, an estimate) or "ping" (the network's round trip alone: the flight bar, owner
 // 2026-12-11 «на верхній панелі тільки пінг мережі»).
 property string series: "delay"
 // Narrow bar: the number only.
 property bool lineShown: true
 // Sizes (owner 2026-12-11 «збільш його розмір»): the flight bar gives the line ≈2× the first width and its full
 // height, the number large and bold.
 property int lineWidth: 180
 property int numberSize: 22
 readonly property var lost: graph.lost || []
 readonly property var lossValues: (graph.loss || {}).values || []
 readonly property var lossLevels: (graph.loss || {}).levels || []
 readonly property var delay: graph[series] || ({})
 readonly property var delayValues: delay.values || []
 readonly property var delayLevels: delay.levels || []
 readonly property var bands: delay.bands || []
 readonly property var times: graph.at || []
 readonly property int count: Math.max(lost.length, delayValues.length)
 readonly property int slots: 60
 readonly property int last: count - 1
 // Right now: an outage, the newest second's delay, or nothing known.
 readonly property bool lostNow: last >= 0 && lost[last] === true
 readonly property var nowMs: last >= 0 && delayValues[last] !== null && delayValues[last] !== undefined ? Number(delayValues[last]) : null
 readonly property bool spike: delay.spike === true && !lostNow
 readonly property string nowLevel: lostNow ? "bad" : (nowMs === null ? "" : root.worse(delayLevels[last] || "", spike ? "warn" : ""))
 readonly property string nowText: lostNow ? "обрив" : (nowMs === null ? "— мс" : Math.round(nowMs) + " мс")
 readonly property bool hovered: mouse.containsMouse
 readonly property int hoverIndex: {
  if (!mouse.containsMouse || mouse.mouseX > plot.width) return -1
  var i = count - slots + Math.floor(mouse.mouseX / (plot.width / slots))
  return i >= 0 && i < count ? i : -1
 }
 implicitWidth: (lineShown ? plot.width + 8 : 0) + value.width
 implicitHeight: 40

 function rank(level) { return level === "bad" ? 2 : (level === "warn" ? 1 : 0) }
 function worse(a, b) { return rank(b) > rank(a) ? b : a }
 function colorOf(level) { return level === "bad" ? theme.bad : (level === "warn" ? theme.warn : (level === "ok" ? theme.ok : theme.unknown)) }
 function tintOf(level) { return level === "bad" ? theme.badTint : (level === "warn" ? theme.warnTint : "transparent") }
 function num(v) { return (Math.abs(v) < 10 && v !== Math.round(v) ? v.toFixed(1) : String(Math.round(v))).replace(".", ",") }
 function describe(i) {
  if (i < 0) return ""
  var parts = [times[i] || ""]
  parts.push(delayValues[i] !== null && delayValues[i] !== undefined ? (root.series === "ping" ? "пінг " : "до екрана ≈") + Math.round(Number(delayValues[i])) + " мс" : (root.series === "ping" ? "пінг невідомий" : "затримка невідома"))
  if (lost[i] === true) parts.push("відео немає (обрив)")
  else if (lossValues[i] !== null && lossValues[i] !== undefined) parts.push("втрати " + num(Number(lossValues[i])) + " %")
  return parts.join(" · ")
 }
 // The scale follows the minute (a pulse, not a flat line): its highest point with room above, never finer than half
 // the amber threshold; a threshold line shows only when the minute comes near it.
 function scaleTop() {
  var most = bands.length ? Number(bands[0]) / 2 : 1
  for (var i = 0; i < delayValues.length; i++) if (delayValues[i] !== null && delayValues[i] !== undefined) most = Math.max(most, Number(delayValues[i]) * 1.25)
  return most
 }


 Rectangle {
  id: plot
  objectName: "latencyPulseLine"
  visible: root.lineShown
  width: root.lineShown ? root.lineWidth : 0; height: root.height
  anchors.verticalCenter: parent.verticalCenter
  radius: 3; color: theme.surface2
  Canvas {
   id: canvas
   anchors.fill: parent; anchors.margins: 2
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    var w = width, h = height, step = w / root.slots, top = root.scaleTop(), start = root.count - root.slots
    function y(v) { return h - 2 - Math.min(1, v / top) * (h - 4) }
    // The thresholds, faint: where amber and red begin.
    ctx.lineWidth = 1
    for (var b = 0; b < root.bands.length; b++) {
     if (Number(root.bands[b]) > top) continue
     ctx.strokeStyle = Qt.rgba(root.colorOf(b ? "bad" : "warn").r, root.colorOf(b ? "bad" : "warn").g, root.colorOf(b ? "bad" : "warn").b, 0.35)
     ctx.beginPath(); ctx.moveTo(0, Math.round(y(Number(root.bands[b]))) + 0.5); ctx.lineTo(w, Math.round(y(Number(root.bands[b]))) + 0.5); ctx.stroke()
    }
    for (var i = Math.max(0, start); i < root.count; i++) {
     var x = (i - start) * step
     // An outage: a red column; losses: a tick at the bottom.
     if (root.lost[i] === true) { ctx.fillStyle = Qt.rgba(theme.bad.r, theme.bad.g, theme.bad.b, 0.55); ctx.fillRect(x, 0, Math.max(1.5, step), h) }
     else if (root.lossLevels[i] === "warn" || root.lossLevels[i] === "bad") { ctx.fillStyle = root.colorOf(root.lossLevels[i]); ctx.fillRect(x, h - 4, Math.max(1.5, step), 4) }
    }
    // The line: each stretch in the colour of the second it reaches; a gap where the delay is not known.
    for (var j = Math.max(1, start + 1); j < root.count; j++) {
     var a = root.delayValues[j - 1], c = root.delayValues[j]
     if (a === null || a === undefined || c === null || c === undefined) continue
     var newest = j === root.count - 1
     ctx.strokeStyle = root.colorOf(newest ? root.nowLevel : root.delayLevels[j])
     ctx.lineWidth = newest && root.spike ? 3.5 : 2
     ctx.beginPath(); ctx.moveTo((j - 1 - start) * step + step / 2, y(Number(a))); ctx.lineTo((j - start) * step + step / 2, y(Number(c))); ctx.stroke()
    }
    // Right now: a dot on the last point.
    if (root.nowMs !== null) {
     ctx.fillStyle = root.colorOf(root.nowLevel)
     ctx.beginPath(); ctx.arc((root.count - 1 - start) * step + step / 2, y(root.nowMs), root.spike ? 4 : 3, 0, 2 * Math.PI); ctx.fill()
    }
   }
   Connections { target: root; function onGraphChanged() { canvas.requestPaint() } }
   onAvailableChanged: if (available) requestPaint()
   onWidthChanged: requestPaint()
   onHeightChanged: requestPaint()
  }
  Rectangle { // the hovered second
   visible: root.hoverIndex >= 0
   x: 2 + (root.hoverIndex - (root.count - root.slots)) * (plot.width - 4) / root.slots
   width: Math.max(2, (plot.width - 4) / root.slots); height: plot.height
   color: "transparent"; border.color: theme.text; border.width: 1
  }
 }
 // The delay right now, larger than the stream row: lit when it is high or clearly above its normal.
 Rectangle {
  id: value
  objectName: "latencyPulseNow"
  readonly property string text: root.nowText
  readonly property string level: root.nowLevel
  anchors.left: plot.right; anchors.leftMargin: root.lineShown ? 8 : 0
  anchors.verticalCenter: parent.verticalCenter
  width: label.implicitWidth + 12; height: Math.min(root.height, label.implicitHeight + 4); radius: 4
  color: root.tintOf(root.nowLevel)
  border.color: root.spike || root.lostNow ? root.colorOf(root.nowLevel) : "transparent"
  Text {
   id: label
   anchors.centerIn: parent
   text: (root.spike ? "▲ " : "") + root.nowText
   color: root.nowLevel === "" ? theme.textDim : (root.nowLevel === "ok" ? theme.text : root.colorOf(root.nowLevel))
   font.pixelSize: root.numberSize; font.bold: true; font.features: { "tnum": 1 }
  }
 }
 // Hover only: a click goes through to «Зв’язок».
 MouseArea { id: mouse; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
 // Compact (owner 2026-12-11 «підказка займає забагато місця»): ≤420 px, the second's numbers first, then two short
 // lines, nothing said twice.
 ToolTip {
  id: tip
  objectName: "latencyPulseTip"
  visible: root.hovered
  y: root.height + 6
  width: Math.min(420, tipText.implicitWidth + leftPadding + rightPadding)
  text: (root.hoverIndex >= 0 ? root.describe(root.hoverIndex) : root.describe(root.last).replace(/^[^·]*/, "Зараз "))
      + "\n≤" + (root.bands[0] || 150) + " мс зелена · ≤" + (root.bands[1] || 300) + " жовта · вище червона · ▲ вище звичайного"
      + (root.delay.normal !== null && root.delay.normal !== undefined ? " (" + Math.round(Number(root.delay.normal)) + " мс)" : "")
      + "\nЧервоний стовпчик — обрив, риска — втрати · Натисніть — графіки"
  contentItem: Text {
   id: tipText
   text: tip.text
   color: theme.text
   font.pixelSize: 12
   wrapMode: Text.WordWrap
   width: Math.min(420 - tip.leftPadding - tip.rightPadding, implicitWidth)
  }
 }
}
