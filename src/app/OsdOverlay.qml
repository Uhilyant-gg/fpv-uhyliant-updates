import QtQuick
import QtQuick.Layouts

Item {
 id: root
 property var telemetry: ({})
 property var video: ({})
 // Starlink dish on the drone: availability, its status map and the local take-off ban.
 property bool starlinkAvailable: false
 property var starlinkStatus: ({})
 property var starlinkSafety: ({})
 property var enabledElements: ({})
 // The look of the reticle and the horizon (station.osdMarks).
 property var marks: ({})
 property color foreground: "white"
 property color muted: "#d5e0eb"
 property color good: "#35e0a1"
 property color warning: "#ffcf70"
 property real opacityValue: 0.58
 property real scaleFactor: 1.0
 property bool editing: false
 // fc: the controller's own OSD screen when it sends one (tiles otherwise); video: nothing drawn;
 // both: the controller's screen and the tiles.
 property string source: "fc"
 property string fontColor: "white"
 property bool outline: true
 property var fcLines: []
 property int fcColumns: 30
 property int fcRows: 16
 // Read-only landing-area prediction of the station (see landing_zone.py). An empty object keeps
 // the overlay invisible; the card shows only when the pilot turned it on.
 property var landingZone: ({})
 readonly property var landingPrediction: root.landingZone.prediction || ({})
 readonly property bool landingShown: root.landingZone.enabled === true && root.width > 220
 // The main video can show a map window instead of a camera; the landing ring does not belong there.
 property bool mapShown: false
 onLandingPredictionChanged: landingDiagram.requestPaint()
 onLandingShownChanged: landingDiagram.requestPaint()
 property var thresholds: ({})
 // Magnet guides drawn while an element is dragged (-1: none).
 property real guideX: -1
 property real guideY: -1
 readonly property bool tilesShown: editing || source === "both" || (source === "fc" && fcLines.length === 0)
 readonly property bool fcShown: !editing && source !== "video" && fcLines.length > 0
 readonly property color textColor: fontColor === "yellow" ? "#ffe14d" : (fontColor === "green" ? "#5cf08f" : (fontColor === "cyan" ? "#6fe7ff" : "white"))
 property var positions: ({})
 property string corner: "corners"
 property var layoutIssues: []
 property var tileWidths: ({})
 readonly property real safeMarginX: Math.min(root.width * 0.04, 24 * scaleFactor)
 readonly property real safeMarginY: Math.min(root.height * 0.04, 24 * scaleFactor)
 signal positionChanged(string name, real x, real y)

 function valueText(value, suffix, digits) {
  if (value === undefined || value === null || value === "") return "—"
  var number = Number(value)
  return (isFinite(number) ? number.toFixed(digits || 0) : String(value)) + (suffix || "")
 }
 function telemetryUnavailable(field) {
  var freshness = telemetry.freshness || {}
  return freshness[field] === false ? "застаріло" : "—"
 }
 function telemetryText(field, value, suffix, digits) {
  if (telemetry.connected !== true) return "—"
  if ((telemetry.freshness || {})[field] === false) return "застаріло"
  if (value === undefined || value === null || value === "") return telemetryUnavailable(field)
  return valueText(value, suffix, digits)
 }
 function optionalTelemetryText(field, value, suffix, digits) {
  if (telemetry.connected !== true) return ""
  if (value === undefined || value === null || value === "") {
   return telemetryUnavailable(field) === "застаріло" ? " · застаріло" : ""
  }
  return " · " + telemetryText(field, value, suffix, digits)
 }
 function elementEnabled(name) {
  if (enabledElements[name] !== undefined) return enabledElements[name] === true
  // The video state is on the flight bar already; these stay off unless the pilot turns them on.
  return name !== "homeDistance" && name !== "reticle" && name !== "horizon" && name !== "video"
    && name !== "starlink" && name !== "starlinkQuality"
 }
 // A tile is shown only when it has something to say: no flight controller, no empty "—" boxes.
 // While the pilot arranges the OSD every enabled tile is shown.
 function has(field, value) {
  if (telemetry.connected !== true) return false
  if ((telemetry.freshness || {})[field] === false) return true
  return value !== undefined && value !== null && value !== ""
 }
 function starlinkLine() {
  var safety = root.starlinkSafety || {}
  if (safety.blocked === true) return "Starlink: " + (safety.text || "оновлення")
  if (!root.starlinkAvailable) return "Starlink"
  var status = root.starlinkStatus || {}
  var latency = Number(status.latencyMs)
  return "Starlink: " + (status.stateText || "стан невідомий") + (isFinite(latency) ? " · " + latency + " мс" : "")
 }
 function starlinkQualityLine() {
  if (!root.starlinkAvailable) return "Starlink: якість"
  var status = root.starlinkStatus || {}
  function num(value) { var n = Number(value); return isFinite(n) ? String(Math.round(n * 10) / 10).replace(".", ",") : "—" }
  return "Starlink: небо " + num(status.obstructedPct) + "% · втрати " + num(status.dropPct) + "% · ↓ " + num(status.downMbps) + " ↑ " + num(status.upMbps)
 }
 function attitudeAvailable() {
  var freshness = telemetry.freshness || {}
  return telemetry.connected === true && freshness.roll !== false && freshness.pitch !== false &&
    isFinite(Number(telemetry.roll)) && isFinite(Number(telemetry.pitch))
 }
 function gridPixel(value, extent, minimum, maximum) {
  if (extent <= 0) return 0
  var step = root.gridStep(extent)
  var first = Math.min(extent, Math.ceil((minimum || 0) / step) * step)
  var last = Math.max(first, Math.floor((maximum === undefined ? extent : maximum) / step) * step)
  return Math.max(first, Math.min(last, Math.round(value / step) * step))
 }
 // A fine grid (about 1/80 of the screen, at least 8 px): elements always line up.
 function gridStep(extent) { return Math.max(8, extent / 80) }
 function onGrid(value, extent) { var step = gridStep(extent); return Math.round(value / step) * step }
 function snapPercent(value, extent) {
  if (extent <= 0) return 0
  return Math.max(0, Math.min(100, Math.round(value * 10000 / extent) / 100))
 }
 // Warning colour from the alert thresholds: red under the limit, amber close to it.
 function levelColor(level) { return level === "bad" ? "#ff6b6b" : (level === "warn" ? "#ffcf4d" : root.textColor) }
 function tileLevel(name) {
  if (telemetry.connected !== true) return ""
  var th = thresholds || {}
  if (name === "battery") {
   var remaining = Number(telemetry.batteryRemaining), cells = Number(th.cellCount), volts = Number(telemetry.batteryVoltage)
   var minRemaining = Number(th.batteryRemainingMin), minCell = Number(th.cellVoltageMin)
   if (isFinite(remaining) && telemetry.batteryRemaining !== null && telemetry.batteryRemaining !== undefined && isFinite(minRemaining)) {
    if (remaining < minRemaining) return "bad"
    if (remaining < minRemaining + 10) return "warn"
   }
   if (cells > 0 && isFinite(volts) && isFinite(minCell) && telemetry.batteryVoltage !== null && telemetry.batteryVoltage !== undefined) {
    if (volts / cells < minCell) return "bad"
    if (volts / cells < minCell + 0.15) return "warn"
   }
  }
  if (name === "link") {
   var lq = Number(telemetry.linkQuality), minLq = Number(th.linkQualityMin)
   if (telemetry.linkQuality !== null && telemetry.linkQuality !== undefined && isFinite(lq) && isFinite(minLq)) {
    if (lq < minLq) return "bad"
    if (lq < minLq + 15) return "warn"
   }
  }
  return ""
 }
 // A dropped element never covers another: it goes just below (or above) what it would cover.
 function freeSpot(name, x, y, w, h) {
  var gap = 6 * root.scaleFactor
  for (var tries = 0; tries < 12; tries++) {
   var hit = null
   for (var i = 0; i < root.children.length; i++) {
    var o = root.children[i], on = (o.objectName || "")
    if (on.indexOf("osd-") !== 0 || on === "osd-" + name || !o.visible || o.width <= 0) continue
    if (x < o.x + o.width && x + w > o.x && y < o.y + o.height && y + h > o.y) { hit = o; break }
   }
   if (hit === null) return [x, y]
   var below = hit.y + hit.height + gap
   y = below + h <= root.height ? below : Math.max(0, hit.y - gap - h)
   if (y === hit.y - gap - h && tries > 6) x = Math.min(root.width - w, hit.x + hit.width + gap)
  }
  return [x, y]
 }

 // Speed is always in km/h (owner decision): CRSF already sends km/h, MAVLink and MSP send m/s.
 function speedKmh(value) {
  if (value === undefined || value === null || value === "") return value
  var v = Number(value)
  if (!isFinite(v)) return value
  return telemetry.provider === "CRSF" ? v : v * 3.6
 }
 function gpsFixText(value) {
  if (value === undefined || value === null || value === "") return "—"
  var fix = Number(value)
  if (!isFinite(fix)) return "—"
  if (fix <= 1) return "немає"
  if (fix === 2) return "2D"
  return "3D"
 }
 function gpsFixDisplay() {
  if (telemetry.connected !== true) return "—"
  if ((telemetry.freshness || {}).gpsFix === false) return "застаріло"
  if (telemetry.gpsFix === undefined || telemetry.gpsFix === null || telemetry.gpsFix === "") return telemetryUnavailable("gpsFix")
  return gpsFixText(telemetry.gpsFix)
 }
 function homeArrow() {
  // Direction to home relative to the drone's current heading; only from fresh values.
  if (telemetry.connected !== true) return ""
  var freshness = telemetry.freshness || {}
  if (freshness.homeBearing === false || freshness.heading === false) return ""
  var bearing = Number(telemetry.homeBearing), heading = Number(telemetry.heading)
  if (telemetry.homeBearing === null || telemetry.homeBearing === undefined || telemetry.heading === null || telemetry.heading === undefined) return ""
  if (!isFinite(bearing) || !isFinite(heading)) return ""
  var relative = ((bearing - heading) % 360 + 360) % 360
  return " " + "↑↗→↘↓↙←↖".charAt(Math.round(relative / 45) % 8)
 }
 function linkDetails() {
  // Radio link quality (CRSF LQ %) and signal strength, only from fresh telemetry.
  return root.optionalTelemetryText("linkQuality", telemetry.linkQuality, "%", 0).replace(" · ", " · LQ ") +
   root.optionalTelemetryText("rssiDbm", telemetry.rssiDbm, " dBm", 0)
 }
 function linkLabel() {
  if (telemetry.connected === true) return "Телеметрія: зв’язок є"
  if (telemetry.connected === false) return "Телеметрія: немає зв’язку"
  return "Телеметрія: не підтверджена"
 }
 function centerPercent(name, axis, defaultValue) {
  var saved = positions[name]
  return saved && saved.length === 2 ? saved[axis] : defaultValue
 }
 function centeredLeft(name, itemWidth, defaultValue) {
  return Math.max(0, Math.min(root.width - itemWidth, root.width * centerPercent(name, 0, defaultValue) / 100 - itemWidth / 2))
 }
 function centeredTop(name, itemHeight, defaultValue) {
  return Math.max(0, Math.min(root.height - itemHeight, root.height * centerPercent(name, 1, defaultValue) / 100 - itemHeight / 2))
 }
 function hasLayoutIssue(name) {
  for (var i = 0; i < layoutIssues.length; i++) {
   var issue = layoutIssues[i]
   if (issue.name === name || issue.first === name || issue.second === name) return true
  }
  return false
 }
 function refreshLayoutIssues() {
  var items = []
  for (var i = 0; i < root.children.length; i++) {
   var item = root.children[i]
   var objectName = item.objectName || ""
   if (objectName.indexOf("osd-") !== 0 || !item.visible || item.width <= 0 || item.height <= 0) continue
   items.push({name: objectName.substring(4), item: item})
  }
  var issues = []
  for (var first = 0; first < items.length; first++) {
   var a = items[first]
   if (a.item.x < root.safeMarginX || a.item.y < root.safeMarginY ||
       a.item.x + a.item.width > root.width - root.safeMarginX ||
       a.item.y + a.item.height > root.height - root.safeMarginY) {
    issues.push({kind: "safe-area", name: a.name})
   }
   for (var second = first + 1; second < items.length; second++) {
    var b = items[second]
    if ((a.name === "reticle" && b.name === "horizon") || (a.name === "horizon" && b.name === "reticle")) continue
    var overlaps = a.item.x < b.item.x + b.item.width && a.item.x + a.item.width > b.item.x &&
      a.item.y < b.item.y + b.item.height && a.item.y + a.item.height > b.item.y
    if (overlaps) issues.push({kind: "overlap", first: a.name, second: b.name})
   }
  }
  layoutIssues = issues
 }

 property var tiles: [
  {name:"link", data:telemetry.connected === true, group:"top-left", defaultX:5, defaultY:5, text:root.linkLabel() + root.linkDetails()},
  {name:"arm", data:root.has("armed", telemetry.armed), group:"top-left", defaultX:5, defaultY:11, text:"ARM: " + (telemetry.connected !== true ? "—" : ((telemetry.freshness || {}).armed === false ? "застаріло" : (telemetry.armed === null || telemetry.armed === undefined ? "—" : (telemetry.armed ? "активний" : "вимкнений"))))},
  {name:"mode", data:root.has("flightMode", telemetry.flightMode), group:"top-left", defaultX:5, defaultY:17, text:"Режим: " + root.telemetryText("flightMode", telemetry.flightMode)},
  {name:"battery", data:root.has("batteryVoltage", telemetry.batteryVoltage), group:"top-right", defaultX:5, defaultY:23, text:"АКБ: " + root.telemetryText("batteryVoltage", telemetry.batteryVoltage, " В", 1) + root.optionalTelemetryText("batteryRemaining", telemetry.batteryRemaining, "%", 0)},
  {name:"gps", data:root.has("gpsFix", telemetry.gpsFix), group:"top-right", defaultX:5, defaultY:29, text:"GPS: " + root.gpsFixDisplay() + root.optionalTelemetryText("satellites", telemetry.satellites, " супутн.", 0)},
  {name:"altitude", data:root.has("altitude", telemetry.altitude), group:"bottom-left", defaultX:5, defaultY:35, text:"Висота: " + root.telemetryText("altitude", telemetry.altitude, " м", 0)},
  {name:"speed", data:root.has("groundSpeed", telemetry.groundSpeed), group:"bottom-left", defaultX:5, defaultY:41, text:"Швидкість: " + root.telemetryText("groundSpeed", root.speedKmh(telemetry.groundSpeed), " км/год", 0)},
  {name:"heading", data:root.has("heading", telemetry.heading), group:"bottom-left", defaultX:5, defaultY:47, text:"Напрямок: " + root.telemetryText("heading", telemetry.heading, "°", 0)},
  {name:"video", data:true, group:"top-right", defaultX:5, defaultY:53, text:"Відео: " + (video.streamId ? (video.state === "playing" ? "активне" : "перевіряється") : "немає")},
  {name:"starlink", data:root.starlinkAvailable || (root.editing && root.elementEnabled("starlink")), group:"top-right", defaultX:5, defaultY:65, text:root.starlinkLine()},
  {name:"starlinkQuality", data:root.starlinkAvailable && (root.starlinkStatus.obstructedPct !== undefined || root.starlinkStatus.dropPct !== undefined), group:"top-right", defaultX:5, defaultY:71, text:root.starlinkQualityLine()},
  {name:"homeDistance", data:root.has("homeDistance", telemetry.homeDistance), group:"bottom-left", defaultX:5, defaultY:59, text:"До точки повернення: " + root.telemetryText("homeDistance", telemetry.homeDistance, " м", 0) + root.homeArrow()}
 ]
 property var visibleTiles: root.tiles.filter(function(tileData) { return root.elementEnabled(tileData.name) && (root.editing || tileData.data) })
 function groupRank(tile) {
  var rank = 0
  for (var i = 0; i < visibleTiles.length; i++) {
   if (visibleTiles[i].name === tile.name) return rank
   if (visibleTiles[i].group === tile.group) rank++
  }
  return rank
 }
 function groupCount(group) {
  var count = 0
  for (var i = 0; i < visibleTiles.length; i++) if (visibleTiles[i].group === group) count++
  return count
 }
 function rightColumnCollides(tile) {
  // On a narrow screen a top-right tile would lie over the top-left column: it goes below it instead.
  var leftWidth = 0
  for (var i = 0; i < visibleTiles.length; i++)
   if (visibleTiles[i].group === "top-left") leftWidth = Math.max(leftWidth, tileWidths[visibleTiles[i].name] || 0)
  var ownWidth = tileWidths[tile.name] || 0
  return leftWidth > 0 && root.safeMarginX + leftWidth + 6 * root.scaleFactor > root.width - root.safeMarginX - ownWidth
 }
 function cornerPosition(tile, axis, itemExtent) {
  // Tiles stack from three corners; bottom-right stays free for the REC and menu buttons.
  if (root.width <= 0 || root.height <= 0) return 0
  if (axis === 0) {
   var left = tile.group === "top-right" ? root.width - root.safeMarginX - itemExtent : root.safeMarginX
   return left * 100 / root.width
  }
  var step = itemExtent + 6 * root.scaleFactor
  var rank = root.groupRank(tile)
  if (tile.group === "top-right" && root.rightColumnCollides(tile)) rank += root.groupCount("top-left")
  if (tile.group !== "bottom-left") return (root.safeMarginY + rank * step) * 100 / root.height
  var count = 0
  for (var i = 0; i < visibleTiles.length; i++) if (visibleTiles[i].group === tile.group) count++
  var top = root.height - root.safeMarginY - itemExtent - (count - 1 - rank) * step
  return top * 100 / root.height
 }
 function tilePosition(tile, axis, itemExtent) {
  var saved = positions[tile.name]
  if (saved && saved.length === 2) return saved[axis]
  if (corner === "corners") return cornerPosition(tile, axis, itemExtent)
  var value = axis === 0 ? tile.defaultX : tile.defaultY
  if (axis === 0 && corner.endsWith("right")) return (root.width - root.safeMarginX - itemExtent) * 100 / root.width
  if (axis === 1 && corner.startsWith("bottom")) return (root.height - root.safeMarginY - itemExtent - value * root.height / 100) * 100 / root.height
  return value
 }
 Repeater {
  // One tile per kind, made once: the list of tiles is rebuilt on every telemetry update (5 times a
  // second), and a model of that list re-created every tile — the one under the mouse too, which
  // cut every drag short. By count, each tile stays and only its text and visibility change.
  model: root.tiles.length
  delegate: Rectangle {
   id: tile
   required property int index
   readonly property var modelData: root.tiles[index] || ({name: "", text: "", data: false, group: "top-left", defaultX: 5, defaultY: 5})
   visible: root.tilesShown && root.elementEnabled(modelData.name) && (root.editing || modelData.data === true)
   objectName: "osd-" + modelData.name
   readonly property string tileText: label.text
   property bool moving: false
   property real movingX: 0
   property real movingY: 0
   width: Math.max(0, Math.min(root.width - 2 * root.safeMarginX, label.implicitWidth + 18))
   onWidthChanged: { var widths = Object.assign({}, root.tileWidths); widths[modelData.name] = width; root.tileWidths = widths }
   Component.onCompleted: { var widths = Object.assign({}, root.tileWidths); widths[modelData.name] = width; root.tileWidths = widths }
   height: label.implicitHeight + 14
   x: moving ? movingX : Math.min(Math.max(0, root.width - width), root.width * root.tilePosition(modelData, 0, width) / 100)
   y: moving ? movingY : Math.min(Math.max(0, root.height - height), root.height * root.tilePosition(modelData, 1, height) / 100)
   // Only the text on the video, never a frame (owner decision); while arranging, the element under
   // the mouse gets a light highlight and a hand cursor. The station itself never lets one lie on another.
   radius: 4
   color: root.editing && (mouse.containsMouse || tile.moving) ? "#3380c5ff" : "transparent"
   Text {
    id: label
    anchors.centerIn: parent
    text: tile.modelData.text
    color: root.levelColor(root.tileLevel(tile.modelData.name))
    style: root.outline ? Text.Outline : Text.Normal
    styleColor: "#cc000000"
    font.pixelSize: 13 * root.scaleFactor
    font.bold: true
    // Tabular digits: altitude, speed and battery do not jump sideways as they change.
    font.features: { "tnum": 1 }
    elide: Text.ElideRight
    width: Math.min(implicitWidth, Math.max(0, tile.width - 18))
   }
   MouseArea {
    id: mouse
    anchors.fill: parent
    enabled: root.editing
    hoverEnabled: true
    cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
    property real offsetX: 0
    property real offsetY: 0
    onPressed: function(event) { offsetX = event.x; offsetY = event.y; tile.movingX = tile.x; tile.movingY = tile.y; tile.moving = true }
    onPositionChanged: function(event) {
     if (!pressed) return
     var point = mapToItem(root, event.x, event.y)
     var px = root.onGrid(point.x - offsetX, root.width), py = root.onGrid(point.y - offsetY, root.height)
     // Anywhere on the screen, to the very edge.
     tile.movingX = Math.max(0, Math.min(root.width - tile.width, px))
     tile.movingY = Math.max(0, Math.min(root.height - tile.height, py))
    }
    onReleased: {
     var free = root.freeSpot(tile.modelData.name, tile.x, tile.y, tile.width, tile.height)
     var x = root.width > tile.width ? root.snapPercent(root.onGrid(free[0], root.width), root.width) : 0
     var y = root.height > tile.height ? root.snapPercent(root.onGrid(free[1], root.height), root.height) : 0
     root.positionChanged(tile.modelData.name, x, y)
     tile.moving = false
     root.guideX = -1; root.guideY = -1
    }
    onCanceled: { tile.moving = false; root.guideX = -1; root.guideY = -1 }
   }
  }
 }
 Item {
  id: landingCard
  objectName: "landingZoneCard"
  visible: root.landingShown && !root.editing
  z: 3
  width: 250 * root.scaleFactor
  height: content.implicitHeight + 18 * root.scaleFactor
  x: Math.max(root.safeMarginX, (root.width - width) / 2)
  y: root.safeMarginY + 4 * root.scaleFactor
  Rectangle {
   anchors.fill: parent
   radius: 8 * root.scaleFactor
   color: Qt.rgba(0, 0, 0, Math.min(0.85, root.opacityValue + 0.15))
   border.color: root.landingPrediction.available === true
    ? (root.landingPrediction.confidence === "good" ? root.good : root.warning)
    : "#8093a6"
   border.width: 1
  }
  ColumnLayout {
   id: content
   anchors.fill: parent
   anchors.margins: 8 * root.scaleFactor
   spacing: 3 * root.scaleFactor
   RowLayout {
    Layout.fillWidth: true
    Text {
     text: "Зона приземлення"
     color: root.foreground
     font.pixelSize: 12 * root.scaleFactor
     font.bold: true
     Layout.fillWidth: true
    }
    Text {
     objectName: "osdLandingConfidence"
     text: root.landingPrediction.confidenceText || ""
     color: root.landingPrediction.confidence === "good" ? root.good : root.warning
     font.pixelSize: 10 * root.scaleFactor
    }
   }
   Text {
    objectName: "osdLandingReason"
    visible: root.landingPrediction.available !== true
    text: "Прогноз недоступний: " + (root.landingPrediction.reasonText || "немає даних")
    color: root.foreground
    font.pixelSize: 11 * root.scaleFactor
    wrapMode: Text.WordWrap
    Layout.fillWidth: true
   }
   Canvas {
    id: landingDiagram
    objectName: "osdLandingDiagram"
    visible: root.landingPrediction.available === true
    Layout.preferredWidth: content.width
    Layout.preferredHeight: 64 * root.scaleFactor
    onPaint: {
     var ctx = getContext("2d")
     var w = width, h = height
     ctx.reset()
     if (w < 4 || h < 4) return
     var prediction = root.landingPrediction
     var cx = w / 2, cy = h / 2
     var extent = Math.max(Number(prediction.distance) + Number(prediction.semiMajor), 20)
     var k = Math.max(0.05, (Math.min(w, h) / 2 - 5 * root.scaleFactor) / extent)
     var semiMajor = Math.max(2, Number(prediction.semiMajor) * k)
     var semiMinor = Math.max(2, Number(prediction.semiMinor) * k)
     var bearing = Number(prediction.bearing) * Math.PI / 180
     var ex = cx + Number(prediction.east) * k
     var ey = cy - Number(prediction.north) * k
     // Uncertainty area: semi-transparent ellipse, its long side along the drift.
     ctx.beginPath()
     ctx.ellipse(ex, ey, semiMajor, semiMinor, bearing, 0, Math.PI * 2)
     ctx.fillStyle = prediction.confidence === "good" ? "rgba(53,224,161,0.22)" : "rgba(255,207,77,0.20)"
     ctx.fill()
     ctx.strokeStyle = prediction.confidence === "good" ? "#35e0a1" : "#ffcf70"
     ctx.lineWidth = Math.max(1, 1.4 * root.scaleFactor)
     ctx.stroke()
     // The drone: a dot with the drift direction.
     ctx.beginPath(); ctx.arc(cx, cy, 3 * root.scaleFactor, 0, Math.PI * 2)
     ctx.fillStyle = root.foreground; ctx.fill()
     ctx.beginPath()
     ctx.moveTo(cx, cy)
     ctx.lineTo(ex, ey)
     ctx.strokeStyle = "rgba(255,255,255,0.55)"
     ctx.lineWidth = Math.max(1, root.scaleFactor)
     ctx.stroke()
     // North is always up on this little map.
     ctx.fillStyle = "rgba(255,255,255,0.7)"
     ctx.font = (9 * root.scaleFactor) + "px sans-serif"
     ctx.fillText("Пн", 3 * root.scaleFactor, 10 * root.scaleFactor)
    }
   }
   Text {
    objectName: "osdLandingSummary"
    visible: root.landingPrediction.available === true
    text: (root.landingPrediction.distanceText || "") + " · " + (root.landingPrediction.bearingText || "")
    color: root.foreground
    font.pixelSize: 11 * root.scaleFactor
    font.bold: true
    Layout.fillWidth: true
   }
   Text {
    objectName: "osdLandingUncertainty"
    visible: root.landingPrediction.available === true
    text: (root.landingPrediction.uncertaintyText || "") + " · " + (root.landingPrediction.timeText || "")
    color: root.muted
    font.pixelSize: 10 * root.scaleFactor
    Layout.fillWidth: true
   }
   Text {
    objectName: "osdLandingWind"
    visible: root.landingPrediction.available === true
    text: root.landingPrediction.windText || ""
    color: root.muted
    font.pixelSize: 10 * root.scaleFactor
    Layout.fillWidth: true
   }
  }
 }
 LandingAreaMarker {
  objectName: "osdLandingMarker"
  anchors.fill: parent
  z: 5
  active: root.landingShown && !root.editing && !root.mapShown
  prediction: root.landingPrediction
  heading: Number(root.telemetry.heading)
  scaleFactor: root.scaleFactor
 }

 // The horizon line and the reticle: always in the centre of the picture (not movable), drawn as thin
 // lines with a dark edge so they show on any video; their look comes from the OSD settings.
 function markColor(name) {
  return name === "green" ? "#4cff7a" : (name === "yellow" ? "#ffd23f" : (name === "text" ? root.foreground : "#f4f7fb"))
 }
 function markSize(name) { return name === "small" ? 0.75 : (name === "large" ? 1.35 : 1.0) }
 function markLine(name) { return (name === "thin" ? 1 : (name === "thick" ? 3 : 2)) * Math.max(1, root.scaleFactor) }
 readonly property var reticleLook: Object.assign({shape: "cross", color: "white", size: "medium", thickness: "normal", opacity: 0.9}, (marks || {}).reticle || {})
 readonly property var horizonLook: Object.assign({type: "wings", color: "white", size: "medium", thickness: "normal", opacity: 0.8}, (marks || {}).horizon || {})
 Item {
  id: horizon
  objectName: "osd-horizon"
  visible: root.tilesShown && root.elementEnabled("horizon")
  z: 2
  width: Math.min(root.width * 0.6, 300 * root.scaleFactor * root.markSize(root.horizonLook.size))
  height: Math.min(root.height * 0.8, (root.horizonLook.type === "ladder" ? 260 : 120) * root.scaleFactor * root.markSize(root.horizonLook.size))
  x: (root.width - width) / 2
  y: (root.height - height) / 2
  opacity: root.horizonLook.opacity
  readonly property real pitch: Number(root.telemetry.pitch) || 0
  readonly property real roll: Number(root.telemetry.roll) || 0
  readonly property bool known: root.attitudeAvailable()
  Canvas {
   id: horizonCanvas
   objectName: "osd-horizon-canvas"
   // The whole picture: the line and the ladder go as far as the screen, not just the centre box
   // (owner, 2026-12-02: they hid behind an invisible wall at a steep pitch).
   x: -horizon.x; y: -horizon.y
   width: root.width; height: root.height
   property var look: root.horizonLook
   onLookChanged: requestPaint()
   onWidthChanged: requestPaint()
   onHeightChanged: requestPaint()
   Connections { target: horizon; function onPitchChanged() { horizonCanvas.requestPaint() } function onRollChanged() { horizonCanvas.requestPaint() } function onKnownChanged() { horizonCanvas.requestPaint() } }
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    var w = horizon.width, h = horizon.height, color = root.markColor(look.color), lw = root.markLine(look.thickness)
    var ppd = h / 60  // pixels per degree of pitch: ±30° fill the centre box
    ctx.save()
    ctx.beginPath(); ctx.rect(0, 0, width, height); ctx.clip()
    ctx.translate(horizon.x + w / 2, horizon.y + h / 2)
    if (horizon.known) { ctx.rotate(-horizon.roll * Math.PI / 180); ctx.translate(0, horizon.pitch * ppd) }
    var half = w / 2
    if (look.type === "skyground" && horizon.known) {  // the sky and ground tint stays in the centre box
     ctx.save()
     ctx.setTransform(1, 0, 0, 1, 0, 0)
     ctx.beginPath(); ctx.rect(horizon.x, horizon.y, w, h); ctx.clip()
     ctx.translate(horizon.x + w / 2, horizon.y + h / 2)
     ctx.rotate(-horizon.roll * Math.PI / 180); ctx.translate(0, horizon.pitch * ppd)
     ctx.fillStyle = "rgba(75,141,184,0.45)"; ctx.fillRect(-w * 2, -h * 3, w * 4, h * 3)
     ctx.fillStyle = "rgba(105,125,72,0.45)"; ctx.fillRect(-w * 2, 0, w * 4, h * 3)
     ctx.restore()
    }
    function stroke(drawFn) {
     ctx.lineCap = "round"
     ctx.strokeStyle = "rgba(0,0,0,0.55)"; ctx.lineWidth = lw + 2; ctx.beginPath(); drawFn(); ctx.stroke()
     ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.beginPath(); drawFn(); ctx.stroke()
    }
    var gap = w * 0.12
    stroke(function() {
     ctx.moveTo(-half * 0.95, 0); ctx.lineTo(-gap, 0); ctx.moveTo(gap, 0); ctx.lineTo(half * 0.95, 0)
     if (look.type === "wings") { ctx.moveTo(-half * 0.95, 0); ctx.lineTo(-half * 0.95, h * 0.06); ctx.moveTo(half * 0.95, 0); ctx.lineTo(half * 0.95, h * 0.06) }
    })
    if (look.type === "ladder" && horizon.known) {
     ctx.font = "bold " + Math.round(10 * root.scaleFactor) + "px sans-serif"
     for (var deg = -90; deg <= 90; deg += 10) {
      if (deg === 0 || Math.abs(deg - horizon.pitch) > 45) continue  // the rungs around the present pitch
      var y = -deg * ppd, len = half * 0.45
      stroke(function() {
       if (deg > 0) { ctx.moveTo(-len, y); ctx.lineTo(-gap, y); ctx.moveTo(gap, y); ctx.lineTo(len, y) }
       else for (var x = gap; x < len; x += 8) { ctx.moveTo(-x, y); ctx.lineTo(-Math.min(len, x + 4), y); ctx.moveTo(x, y); ctx.lineTo(Math.min(len, x + 4), y) }
      })
      ctx.fillStyle = color; ctx.fillText(String(Math.abs(deg)), len + 4, y + 4)
     }
    }
    ctx.restore()
   }
  }
  Text {
   objectName: "osd-horizon-unavailable"
   anchors.horizontalCenter: parent.horizontalCenter; anchors.top: parent.verticalCenter; anchors.topMargin: 8
   visible: !horizon.known
   text: "Нахил: немає даних"
   color: root.foreground
   style: Text.Outline; styleColor: "#99000000"
   font.pixelSize: 11 * root.scaleFactor
  }
 }
 Item {
  id: reticle
  objectName: "osd-reticle"
  visible: root.tilesShown && root.elementEnabled("reticle")
  z: 4
  width: 44 * root.scaleFactor * root.markSize(root.reticleLook.size)
  height: width
  x: (root.width - width) / 2
  y: (root.height - height) / 2
  opacity: root.reticleLook.opacity
  Canvas {
   objectName: "osd-reticle-canvas"
   anchors.fill: parent
   property var look: root.reticleLook
   onLookChanged: requestPaint()
   onWidthChanged: requestPaint()
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    var s = width, c = s / 2, lw = root.markLine(look.thickness), color = root.markColor(look.color)
    function both(drawFn, fill) {
     ctx.lineCap = "round"
     ctx.strokeStyle = "rgba(0,0,0,0.55)"; ctx.lineWidth = lw + 2; ctx.beginPath(); drawFn(); ctx.stroke()
     ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.beginPath(); drawFn(); ctx.stroke()
     if (fill) { ctx.fillStyle = color; ctx.beginPath(); drawFn(); ctx.fill() }
    }
    var dot = function() { ctx.arc(c, c, Math.max(1.5, lw * 1.2), 0, Math.PI * 2) }
    if (look.shape === "cross") {
     var g = s * 0.14
     both(function() { ctx.moveTo(c, 2); ctx.lineTo(c, c - g); ctx.moveTo(c, c + g); ctx.lineTo(c, s - 2); ctx.moveTo(2, c); ctx.lineTo(c - g, c); ctx.moveTo(c + g, c); ctx.lineTo(s - 2, c) })
     both(dot, true)
    } else if (look.shape === "dot") {
     both(function() { ctx.arc(c, c, Math.max(2, lw * 2), 0, Math.PI * 2) }, true)
    } else if (look.shape === "circle") {
     both(function() { ctx.arc(c, c, s * 0.36, 0, Math.PI * 2) })
     both(dot, true)
    } else if (look.shape === "brackets") {
     var a = s * 0.28, e = 3
     both(function() {
      ctx.moveTo(e, e + a); ctx.lineTo(e, e); ctx.lineTo(e + a, e)
      ctx.moveTo(s - e - a, e); ctx.lineTo(s - e, e); ctx.lineTo(s - e, e + a)
      ctx.moveTo(s - e, s - e - a); ctx.lineTo(s - e, s - e); ctx.lineTo(s - e - a, s - e)
      ctx.moveTo(e + a, s - e); ctx.lineTo(e, s - e); ctx.lineTo(e, s - e - a)
     })
    } else {
     // The flight path marker: a small ring with wings and a fin.
     var r = s * 0.16
     both(function() { ctx.moveTo(c + r, c); ctx.arc(c, c, r, 0, Math.PI * 2) })
     both(function() { ctx.moveTo(c - r, c); ctx.lineTo(c - r - s * 0.28, c); ctx.moveTo(c + r, c); ctx.lineTo(c + r + s * 0.28, c); ctx.moveTo(c, c - r); ctx.lineTo(c, c - r - s * 0.18) })
    }
   }
  }
 }
 Item {
  id: fcScreen
  objectName: "osdFcScreen"
  visible: root.fcShown
  anchors.fill: parent
  readonly property real cell: Math.min(width / Math.max(1, root.fcColumns), height / Math.max(1, root.fcRows))
  readonly property real charPx: cell * 0.9 * Math.min(1.4, root.scaleFactor)
  Column {
   anchors.centerIn: parent
   Repeater {
    model: root.fcLines
    delegate: Text {
     required property var modelData
     text: modelData
     width: fcScreen.cell * root.fcColumns
     height: fcScreen.cell
     color: root.textColor
     style: root.outline ? Text.Outline : Text.Normal
     styleColor: "#e6000000"
     font.family: "Consolas"
     font.pixelSize: fcScreen.charPx
     font.bold: true
     font.letterSpacing: Math.max(0, fcScreen.cell * 0.6 - fcScreen.charPx * 0.55)
    }
   }
  }
 }
 // The fine grid, barely visible, only while arranging.
 Canvas {
  objectName: "osdGrid"
  anchors.fill: parent
  visible: root.editing
  z: -1
  onWidthChanged: requestPaint()
  onHeightChanged: requestPaint()
  onVisibleChanged: if (visible) requestPaint()
  onPaint: {
   var ctx = getContext("2d")
   ctx.clearRect(0, 0, width, height)
   ctx.strokeStyle = "rgba(255,255,255,0.07)"
   ctx.lineWidth = 1
   ctx.beginPath()
   var sx = root.gridStep(width), sy = root.gridStep(height)
   for (var x = sx; x < width; x += sx) { ctx.moveTo(Math.round(x) + 0.5, 0); ctx.lineTo(Math.round(x) + 0.5, height) }
   for (var y = sy; y < height; y += sy) { ctx.moveTo(0, Math.round(y) + 0.5); ctx.lineTo(width, Math.round(y) + 0.5) }
   ctx.stroke()
  }
 }
 Rectangle { objectName: "osdGuideX"; visible: root.editing && root.guideX >= 0; x: root.guideX; y: 0; width: 1; height: root.height; color: "#80c5ff"; z: 20 }
 Rectangle { objectName: "osdGuideY"; visible: root.editing && root.guideY >= 0; x: 0; y: root.guideY; width: root.width; height: 1; color: "#80c5ff"; z: 20 }
 Timer {
   interval: 200
   repeat: true
   running: root.editing
   onTriggered: root.refreshLayoutIssues()
  }
}



