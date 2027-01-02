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
 // The link over IP (owner, 2.0.43 tests: with the controls over IP the radio's LQ/RSSI say nothing):
 // {pingMs, lossPct, jitterMs, kbps, hasStream, control} from the flight bar and the link doctor.
 property var ipLink: ({})
 property var ipControl: ({})  // cameraAgent.link: the controls over IP as the camera sees them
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
 // fc: the controller's own OSD screen when it sends one (tiles otherwise); both: the controller's screen and
 // the tiles; station: only the station's tiles.
 property string source: "fc"
 property string fontColor: "white"
 // The look of the station's own elements (station.osdStyle): «classic» = the tiles in the OSD font; «corners» /
 // «hud» / «rings» = icons and moving gauges (OsdIconStyle.qml) in place of the tiles it draws. The flight mode and
 // ARM are not drawn in an icon style: the controller's own OSD shows them (owner 2026-12-11).
 property string osdStyle: "classic"
 readonly property bool iconStyle: osdStyle === "corners" || osdStyle === "hud" || osdStyle === "rings"
 readonly property var iconHidden: ["battery", "link", "ipLink", "ipControl", "timeLeft", "gps", "altitude", "speed", "heading", "homeDistance", "starlink", "arm", "mode"]
 property bool outline: true
 // The flight controller's own OSD: shown as one picture drawn off the GUI thread («image://fcosd», fcOsd.frame).
 property bool fcActive: false
 property int fcFrame: 0
 property int fcColumns: 30
 property int fcRows: 16
 // Its look (station.osdFcLook, owner 2026-12-08): a real OSD font (osd_fonts; «auto» = the controller's own),
 // ink («font» = the font's own colours), added outline; the pilot's font (owner 2026-12-09) also for the tiles.
 property var fcLook: ({})
 // The controller's OSD screen itself (fcOsd: DisplayPortScreen) for its busy(): in «OSD польотника + OSD станції»
 // a station tile never lies over the controller's own elements (owner, live test 2026-12-09: «ALT» over the FC's
 // battery, «0KM» over its voltage). name → [x, y] of a tile moved off them; empty = every tile where it stands.
 property var fcScreen: null
 property var fcAvoid: ({})
 readonly property string fcInk: String(root.fcLook.ink || "font").replace("#", "")
 readonly property string fcOutline: root.fcLook.outline || "font"
 readonly property string fcFont: root.fcLook.font || "auto"
 // Read-only landing-area prediction of the station (see landing_zone.py). An empty object keeps
 // the overlay invisible; the card shows only when the pilot turned it on.
 property var landingZone: ({})
 // «Скільки ще летіти» (flightTimeLeft.state, flight_time_left.py): {available, text, osdText, level, rough, hint}.
 property var timeLeft: ({})
 // The compass tape's marks (osdCompass, osd_compass.py): home and the map's points with bearing and distance;
 // compassReason = why they are not shown («» = they are); compassNote = the tape's small note («позиція: Starlink»
 // without GPS, «немає позиції»); compassHome = home from the drone {distance, bearing} (from Starlink without GPS).
 property var compassMarks: []
 property string compassReason: ""
 property string compassNote: ""
 property var compassHome: ({})
 // Where the wind blows FROM (osdCompass.wind): {fromDeg, speedMs, source: fc|forecast, text}; {} = not known.
 property var compassWind: ({})
 // The tape's heading (osdCompass.headingSource / heading, osd_compass.compass_heading): «fc» = the controller's own
 // (followed at its full rate), «starlink» = the drone's dish less its mount angle (compassHeading), «» = none.
 property string compassHeadingSource: "fc"
 property real compassHeading: -1
 readonly property bool fcHeadingFresh: telemetry.connected === true && (telemetry.freshness || {}).heading !== false
  && telemetry.heading !== null && telemetry.heading !== undefined && telemetry.heading !== "" && isFinite(Number(telemetry.heading))
 // The drone's heading every heading-relative element uses (the compass tape, the arrow home); NaN = none.
 readonly property real droneHeading: compassHeadingSource === "fc" ? (fcHeadingFresh ? Number(telemetry.heading) : NaN)
  : (compassHeadingSource === "starlink" && telemetry.connected === true && compassHeading >= 0 ? compassHeading : NaN)
 // The OSD «КУРС» / «Напрямок» value: the same heading («» = none: a controller without a compass or GPS is not shown).
 readonly property var headingValue: isFinite(droneHeading) ? droneHeading : (compassHeadingSource === "fc" ? telemetry.heading : "")
 // What the pilot shows on the compass (OSD settings, marks.compassMarks.<kind>, each on unless false): cardinal
 // (ПН/СХ/ПД/ЗХ), degrees (30, 60, …), wind, home, landing, marks (the map's points), targets.
 function compassShows(kind) { var c = (root.marks || {}).compassMarks || {}; return c[kind] !== false }
 readonly property var compassShownMarks: {
  var out = []
  for (var i = 0; i < root.compassMarks.length; i++) {
   var m = root.compassMarks[i], kind = m.kind === "point" ? "marks" : (m.kind === "target" ? "targets" : m.kind)
   if (root.compassShows(kind)) out.push(m)
  }
  return out
 }
 // «ДОДОМУ»: the controller's own value; without its GPS, the one the station counts from the drone's Starlink dish.
 readonly property bool homeFromStation: !(telemetry.homeDistance !== undefined && telemetry.homeDistance !== null && telemetry.homeDistance !== "")
   && root.compassHome.distance !== undefined
 readonly property var homeDistanceValue: root.homeFromStation ? Math.round(root.compassHome.distance) : telemetry.homeDistance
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
 // «Авто» (the default, owner 2026-12-10): the controller's own OSD when it sends one, the station's tiles otherwise.
 readonly property bool fcFirst: source === "fc" || source === "auto"
 readonly property bool tilesShown: editing || source === "both" || source === "station" || (fcFirst && !fcActive)
 readonly property bool fcShown: !editing && (fcFirst || source === "both") && fcActive
 readonly property color textColor: fontColor === "yellow" ? "#ffe14d" : (fontColor === "green" ? "#5cf08f" : (fontColor === "cyan" ? "#6fe7ff" : "white"))
 property var positions: ({})
 property string corner: "corners"
 property var layoutIssues: []
 property var tileWidths: ({})
 readonly property real safeMarginX: Math.min(root.width * 0.04, 24 * scaleFactor)
 // The bottom of the station's banners (Main.qml topNotes, under the compass) or of the compass: the landing card stays
 // under them; the top corners' tiles too, but only when a banner is wider than the room between them.
 property real topInset: 0
 // The widest banner shown now (Main.qml topNotes.widest).
 property real bannerWidth: 0
 // Owner 2026-12-16 («Автоперевірка 2.1.31»: «Камера гаряча» covered the compass and the wind): the banners go under
 // the compass strip when it is at the top. 0 = no compass at the top.
 readonly property real compassBottom: compass.visible && compass.y + compass.height / 2 < root.height / 2 ? compass.y + compass.height : 0
 // The top corners' tiles stay where they are while the banners fit between them (or the compass, and the banners
 // under it, are already under them).
 readonly property bool cornersClear: compass.underCorners || bannerWidth <= compass.roomBetween
 readonly property real safeMarginY: Math.min(root.height * 0.04, 24 * scaleFactor)
 signal positionChanged(string name, real x, real y)

 function valueText(value, suffix, digits) {
  if (value === undefined || value === null || value === "") return "—"
  var number = Number(value)
  return (isFinite(number) ? number.toFixed(digits || 0).replace(".", ",") : String(value)) + (suffix || "")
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
    && name !== "starlink" && name !== "starlinkQuality" && name !== "starlinkSignal" && name !== "timeLeft"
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
 // Short (owner, 2.0.44): ping and loss only; the rest is in «Зв’язок». «IP⇄» when the controls go over IP.
 function ipLinkLine() {
  var l = root.ipLink || {}
  function num(v, d) { var n = Number(v); return isFinite(n) ? n.toFixed(d || 0).replace(".", ",") : "—" }
  var text = (l.control ? "IP⇄ " : "IP ") + (Number(l.pingMs) >= 0 ? num(l.pingMs) + " мс" : "—")
  return l.hasStream ? text + " · " + num(l.lossPct, 1) + "%" : text
 }
 function ipLinkLevel() {
  var l = root.ipLink || {}
  var loss = Number(l.lossPct), ping = Number(l.pingMs)
  if ((l.hasStream && loss >= 5) || ping >= 250) return "bad"
  if ((l.hasStream && loss >= 1) || ping >= 120) return "warn"
  return ""
 }
 // The controls over IP (P0.12 step 1): how long ago the camera got the last frame of the radio's channels
 // and how many frames were lost on the way; shown only while «Керування дроном через станцію» is on.
 function ipControlLine() {
  var c = root.ipControl || {}
  if (!c.answering) return "КЕР: камера не відповідає"
  if (c.state === "failsafe") return "КЕР: фейлсейв дрона"
  if (c.state === "hold") return "КЕР: зв’язку немає, тримаю"
  if (c.state === "idle") return "КЕР: чекаю канали"
  var age = Number(c.ageMs), loss = Number(c.lossPct)
  var text = "КЕР " + (c.ageMs !== null && c.ageMs !== undefined && isFinite(age) ? Math.round(age) + " мс" : "—")
  return c.lossPct !== null && c.lossPct !== undefined && isFinite(loss) ? text + " · " + loss.toFixed(1).replace(".", ",") + "%" : text
 }
 function ipControlLevel() {
  var c = root.ipControl || {}
  if (!c.answering || c.state === "failsafe" || c.state === "hold") return "bad"
  if (c.state === "idle") return "warn"
  var age = Number(c.ageMs), loss = c.lossPct === null || c.lossPct === undefined ? 0 : Number(c.lossPct)
  if ((isFinite(age) && age >= 300) || loss >= 5) return "bad"
  if ((isFinite(age) && age >= 100) || loss >= 1) return "warn"
  return ""
 }
 function starlinkQualityLine() {
  if (!root.starlinkAvailable) return "Starlink: якість"
  var status = root.starlinkStatus || {}
  function num(value) { var n = Number(value); return isFinite(n) ? String(Math.round(n * 10) / 10).replace(".", ",") : "—" }
  return "Starlink: небо " + num(status.obstructedPct) + "% · втрати " + num(status.dropPct) + "% · ↓ " + num(status.downMbps) + " ↑ " + num(status.upMbps)
 }
 function starlinkSignalLine() {
  if (!root.starlinkAvailable) return "Starlink: сигнал"
  var status = root.starlinkStatus || {}
  var signal = status.snrAboveNoise === undefined ? "—" : (status.snrPersistentlyLow ? "довго слабкий" : (status.snrAboveNoise ? "добрий" : "слабкий"))
  var gps = status.gpsSats === undefined || status.gpsSats === null ? "" : " · GPS " + (status.gpsValid ? status.gpsSats + " супутн." : "немає")
  return "Starlink: сигнал " + signal + gps
 }
 function attitudeAvailable() {
  var freshness = telemetry.freshness || {}
  return telemetry.connected === true && freshness.roll !== false && freshness.pitch !== false &&
    isFinite(Number(telemetry.roll)) && isFinite(Number(telemetry.pitch))
 }
 // The station's OSD grid (owner 2026-12-10 on 2.1.14: «зменшити відстань між рядками, елементи розставляються не
 // по сітці»): one cell = one character of the OSD font (2:3), one row = one line of text. Every tile is one row
 // high and whole cells wide, its top-left on a cell corner; a stack has no empty rows (placeTiles). The cell
 // follows the OSD's size, so a layout looks the same at every resolution; places are kept in percent and each
 // shown on its nearest cell.
 readonly property real cellH: Math.max(8, root.osdCellPx)
 readonly property real cellW: Math.max(6, Math.round(root.osdCellPx * 2 / 3))
 readonly property int gridCols: Math.max(1, Math.floor(root.width / root.cellW))
 readonly property int gridRows: Math.max(1, Math.floor(root.height / root.cellH))
 readonly property int marginCols: Math.ceil(root.safeMarginX / root.cellW - 0.001)
 readonly property int marginRows: Math.ceil(root.safeMarginY / root.cellH - 0.001)
 function onCellX(value) { return Math.round(value / root.cellW) * root.cellW }
 function onCellY(value) { return Math.round(value / root.cellH) * root.cellH }
 function snapPercent(value, extent) {
  if (extent <= 0) return 0
  return Math.max(0, Math.min(100, Math.round(value * 10000 / extent) / 100))
 }
 // Warning colour from the alert thresholds: red under the limit, amber close to it.
 function levelColor(level) { return level === "bad" ? "#ff6b6b" : (level === "warn" ? "#ffcf4d" : root.textColor) }
 function tileLevel(name) {
  if (name === "timeLeft") return root.timeLeft.available === true ? (root.timeLeft.level || "") : ""
  if (name === "ipLink") return root.ipLinkLevel()  // the IP link needs no flight controller
  if (name === "ipControl") return root.ipControlLevel()
  if (telemetry.connected !== true) return ""
  var th = thresholds || {}
  if (name === "battery") {
   // The voltage per cell is the battery warning (owner 2026-12-10: no «% заряду» threshold).
   var cells = Number(telemetry.cellCount) > 0 ? Number(telemetry.cellCount) : Number(th.cellCount), volts = Number(telemetry.batteryVoltage)
   var minCell = Number(th.cellVoltageMin)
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
 // «OSD польотника + OSD станції»: each shown tile, in order, at the nearest spot (whole cells of the controller's
 // grid away from where it stands) whose text covers none of the controller's drawn cells and no tile placed
 // before it; none within reach = it stays. Twice a second, not on every OSD frame; set only on a real change.
 readonly property bool fcAvoiding: root.fcShown && root.source === "both" && root.fcScreen !== null && root.fcScreen !== undefined
 function fcCovers(x, y, w, h) {
  var a = root.fcArea
  if (a.width <= 0 || a.height <= 0) return false
  return root.fcScreen.busy((x - a.x) / a.width, (y - a.y) / a.height, (x + w - a.x) / a.width, (y + h - a.y) / a.height)
 }
 property var fcStepsCache: []
 property string fcStepsKey: ""
 function placeAroundFc() {
  var moved = ({})
  if (root.fcAvoiding) {
   // Steps of the station's own cells (a moved tile stays on its grid), as far as 10 × 8 of the controller's.
   var cellW = root.cellW, cellH = root.cellH
   var reachX = Math.ceil(10 * root.fcArea.width / Math.max(1, root.fcColumns) / cellW)
   var reachY = Math.ceil(8 * root.fcArea.height / Math.max(1, root.fcRows) / cellH)
   // The sorted step list depends only on the cell size and reach: built once, not every 500 ms.
   var stepsKey = reachX + "x" + reachY + "@" + cellW + "x" + cellH
   if (root.fcStepsKey !== stepsKey) {
    var built = []
    for (var dy = -reachY; dy <= reachY; dy++)
     for (var dx = -reachX; dx <= reachX; dx++) built.push([dx, dy, dx * dx * cellW * cellW + dy * dy * cellH * cellH])
    built.sort(function(a, b) { return a[2] - b[2] })
    root.fcStepsCache = built
    root.fcStepsKey = stepsKey
   }
   var steps = root.fcStepsCache
   var placed = []
   for (var i = 0; i < root.children.length; i++) {
    var t = root.children[i]
    if (t.osdTile !== true || !t.visible || t.width <= 0) continue
    // The tile is its text (no padding): all of it must stay clear.
    var padX = 0, padY = 0
    var w = Math.max(1, t.width), h = Math.max(1, t.height)
    var spot = null
    for (var k = 0; k < steps.length && spot === null; k++) {
     var x = t.baseX + steps[k][0] * cellW, y = t.baseY + steps[k][1] * cellH
     if (x < 0 || y < 0 || x + t.width > root.width || y + t.height > root.height) continue
     var clash = false
     for (var p = 0; p < placed.length && !clash; p++) {
      var o = placed[p]
      clash = x < o[0] + o[2] && x + t.width > o[0] && y < o[1] + o[3] && y + t.height > o[1]
     }
     if (!clash && !root.fcCovers(x + padX, y + padY, w, h)) spot = [x, y]
    }
    if (spot === null) spot = [t.baseX, t.baseY]
    placed.push([spot[0], spot[1], t.width, t.height])
    if (spot[0] !== t.baseX || spot[1] !== t.baseY) moved[t.modelData.name] = [Math.round(spot[0]), Math.round(spot[1])]
   }
  }
  if (JSON.stringify(moved) !== JSON.stringify(root.fcAvoid)) root.fcAvoid = moved
 }
 Timer {
  objectName: "osdFcAvoidTimer"
  interval: 500
  repeat: true
  triggeredOnStart: true
  running: root.fcAvoiding
  onTriggered: root.placeAroundFc()
  onRunningChanged: if (!running) root.placeAroundFc()
 }
 function freeSpot(name, x, y, w, h) {
  var gap = 6 * root.scaleFactor
  for (var tries = 0; tries < 12; tries++) {
   var hit = null
   for (var i = 0; i < root.children.length; i++) {
    var o = root.children[i], on = (o.objectName || "")
    if (on.indexOf("osd-") !== 0 || on === "osd-" + name || !o.visible || o.width <= 0) continue
    if (on === "osd-horizon" || on === "osd-reticle") continue  // over the whole picture by design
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
  if (freshness.homeBearing === false) return ""
  var rawBearing = root.homeFromStation ? root.compassHome.bearing : telemetry.homeBearing
  var bearing = Number(rawBearing), heading = root.droneHeading
  if (rawBearing === null || rawBearing === undefined) return ""
  if (!isFinite(bearing) || !isFinite(heading)) return ""
  var relative = ((bearing - heading) % 360 + 360) % 360
  return " " + "↑↗→↘↓↙←↖".charAt(Math.round(relative / 45) % 8)
 }
 function linkDetails() {
  // Radio link quality (CRSF LQ %) and signal strength, only from fresh telemetry.
  return root.optionalTelemetryText("linkQuality", telemetry.linkQuality, "%", 0).replace(" · ", " · якість ") +
   root.optionalTelemetryText("rssiDbm", telemetry.rssiDbm, " дБм", 0)
 }
 function linkLabel() {
  if (telemetry.connected === true) return "Дані польотника: є"
  if (telemetry.connected === false) return "Дані польотника: немає"
  return "Дані польотника: не підтверджені"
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
 function refreshLayoutIssues() {
  var items = []
  for (var i = 0; i < root.children.length; i++) {
   var item = root.children[i]
   var objectName = item.objectName || ""
   if (objectName.indexOf("osd-") !== 0 || !item.visible || item.width <= 0 || item.height <= 0) continue
   // The centre marks lie over the whole picture by design.
   if (objectName === "osd-horizon" || objectName === "osd-reticle") continue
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
    var overlaps = a.item.x < b.item.x + b.item.width && a.item.x + a.item.width > b.item.x &&
      a.item.y < b.item.y + b.item.height && a.item.y + a.item.height > b.item.y
    if (overlaps) issues.push({kind: "overlap", first: a.name, second: b.name})
   }
  }
  layoutIssues = issues
 }

 // The tiles in the controller's own OSD font (owner 2026-12-09: «плитки станції тим самим шрифтом» → short Latin
 // lines, as a controller's OSD writes them: the OSD fonts have no Cyrillic). Without the image provider (tests,
 // a window without it) the Ukrainian text below is drawn as before.
 readonly property bool fontTiles: typeof osdTextFont !== "undefined" && osdTextFont === true
 // The pictures are asked for only once the overlay is built: the provider is Python, and asked while QML still
 // builds (Python's lock held by the caller) it would never get to run.
 property bool fontTilesReady: false
 Component.onCompleted: Qt.callLater(function() { root.fontTilesReady = true })
 readonly property real osdCellPx: Math.round(26 * root.scaleFactor)
 function osdNum(value, digits) { var n = Number(value); return isFinite(n) ? n.toFixed(digits || 0) : "-" }
 function osdValue(field, value, suffix, digits) {
  if (telemetry.connected !== true) return "-"
  if ((telemetry.freshness || {})[field] === false) return "ЗАСТАР"
  if (value === undefined || value === null || value === "") return "-"
  return osdNum(value, digits) + (suffix || "")
 }
 function osdOptional(field, value, prefix, suffix, digits) {
  if (telemetry.connected !== true || value === undefined || value === null || value === "") return ""
  return " " + prefix + osdValue(field, value, suffix, digits)
 }
 function osdLine(name) {
  var c, l, status
  switch (name) {
  case "link":
   if (telemetry.connected === false) return "ТЕЛЕМ НЕМАЄ"
   if (telemetry.connected !== true) return "ТЕЛЕМ ?"
   var radio = (root.osdOptional("linkQuality", telemetry.linkQuality, "ЯКІСТЬ ", "%", 0) + root.osdOptional("rssiDbm", telemetry.rssiDbm, "СИГН ", "ДБМ", 0)).trim()
   return radio !== "" ? radio : "ТЕЛЕМ ОК"
  case "arm":
   if (telemetry.connected !== true || telemetry.armed === null || telemetry.armed === undefined) return "МОТОРИ -"
   if ((telemetry.freshness || {}).armed === false) return "МОТОРИ ЗАСТАР"
   return telemetry.armed ? "МОТОРИ УВІМК" : "МОТОРИ ВИМК"
  case "mode":
   if (telemetry.connected !== true || telemetry.flightMode === undefined || telemetry.flightMode === null || telemetry.flightMode === "") return "РЕЖИМ -"
   return (telemetry.freshness || {}).flightMode === false ? "РЕЖИМ ЗАСТАР" : root.modeName(telemetry.flightMode)
  case "battery": return root.osdValue("batteryVoltage", telemetry.batteryVoltage, "В", 1) + root.osdOptional("batteryRemaining", telemetry.batteryRemaining, "", "%", 0)
  case "gps":
   var fix = root.gpsFixDisplay()
   return "GPS " + (fix === "3D" || fix === "2D" ? fix : "БЕЗ ФІКСУ") + root.osdOptional("satellites", telemetry.satellites, "СУПУТН ", "", 0)
  case "altitude": return "ВИС " + root.osdValue("altitude", telemetry.altitude, "М", 0)
  case "speed": return root.osdValue("groundSpeed", root.speedKmh(telemetry.groundSpeed), "КМ/ГОД", 0)
  case "heading": return "КУРС " + root.osdValue("heading", root.headingValue, "", 0)
  case "homeDistance": return "ДОДОМУ " + root.osdValue("homeDistance", root.homeDistanceValue, "М", 0)
  case "timeLeft": return root.timeLeft.available === true ? root.timeLeft.osdText : (root.timeLeftCounting() ? "ЛЕТІТИ ..." : "ЛЕТІТИ -")
  case "video": return video.streamId ? (video.state === "playing" ? "ВІДЕО ОК" : "ВІДЕО ЧЕКАЮ") : "ВІДЕО НЕМАЄ"
  case "ipLink":
   l = root.ipLink || {}
   var ip = (l.control ? "IP КЕР " : "IP ") + (Number(l.pingMs) >= 0 ? root.osdNum(l.pingMs) + "МС" : "-")
   return l.hasStream ? ip + " " + root.osdNum(l.lossPct, 1) + "%" : ip
  case "ipControl":
   c = root.ipControl || {}
   if (!c.answering) return "КЕР КАМЕРА МОВЧИТЬ"
   if (c.state === "failsafe") return "КЕР ФЕЙЛСЕЙВ"
   if (c.state === "hold") return "КЕР ТРИМАЮ"
   if (c.state === "idle") return "КЕР ЧЕКАЮ"
   var age = c.ageMs === null || c.ageMs === undefined ? "-" : root.osdNum(c.ageMs) + "МС"
   return "КЕР " + age + (c.lossPct === null || c.lossPct === undefined ? "" : " " + root.osdNum(c.lossPct, 1) + "%")
  case "starlink":
   if ((root.starlinkSafety || {}).blocked === true)
    return ({"updating": "СТАРЛІНК ОНОВЛЮЄТЬСЯ", "rebooting": "СТАРЛІНК ПЕРЕЗАПУСК", "reboot-required": "СТАРЛІНК ЧЕКАЄ ПЕРЕЗАПУСКУ",
             "faulted": "СТАРЛІНК ПОМИЛКА ОНОВЛЕННЯ"})[root.starlinkSafety.reason] || "СТАРЛІНК: ARM ЗАБОРОНЕНО"
   status = root.starlinkStatus || {}
   return "СТАРЛІНК" + (root.starlinkAvailable && isFinite(Number(status.latencyMs)) && status.latencyMs !== null ? " " + root.osdNum(status.latencyMs) + "МС" : "")
  case "starlinkQuality":
   status = root.starlinkStatus || {}
   return "СТАРЛІНК ПЕРЕШК " + root.osdNum(status.obstructedPct, 1) + "% ВТРАТ " + root.osdNum(status.dropPct, 1) + "%"
  case "starlinkSignal":
   status = root.starlinkStatus || {}
   var snr = status.snrAboveNoise === undefined ? "-" : (status.snrAboveNoise && !status.snrPersistentlyLow ? "ОК" : "СЛАБКИЙ")
   return "СТАРЛІНК СИГНАЛ " + snr + (status.gpsSats === undefined || status.gpsSats === null ? "" : " СУПУТН " + (status.gpsValid ? status.gpsSats : "-"))
  }
  return ""
 }
 // The controller's flight mode in Ukrainian (owner 2026-12-11: «українізуй осд станції»): Betaflight / INAV /
 // ArduPilot / PX4 names → short words; an unknown one stays as the controller wrote it. A trailing «*» (Betaflight's
 // CRSF «disarmed» mark) is kept.
 readonly property var modeWords: ({
  "ACRO": "АКРО", "ANGLE": "СТАБ", "ANGL": "СТАБ", "STAB": "СТАБ", "STABILIZE": "СТАБ", "STABILIZED": "СТАБ",
  "HORIZON": "ГОРИЗОНТ", "HOR": "ГОРИЗОНТ", "AIR": "ЕЙРМОД", "AIRMODE": "ЕЙРМОД", "ACRO TRAINER": "АКРО-ТРЕНЕР",
  "FAILSAFE": "ФЕЙЛСЕЙВ", "!FS!": "ФЕЙЛСЕЙВ", "FS": "ФЕЙЛСЕЙВ", "RTH": "ДОДОМУ", "RTL": "ДОДОМУ", "SMART_RTL": "ДОДОМУ",
  "SMARTRTL": "ДОДОМУ", "GPS RESCUE": "ДОДОМУ", "GPS_RESCUE": "ДОДОМУ", "RESC": "ДОДОМУ", "RETURN": "ДОДОМУ",
  "AUTO_RTL": "ДОДОМУ", "QRTL": "ДОДОМУ", "WRTH": "ДОДОМУ", "RTGS": "ДОДОМУ",
  "LAND": "ПОСАДКА", "LANDING": "ПОСАДКА", "ALT_HOLD": "ВИСОТА", "ALTHOLD": "ВИСОТА", "ALT HOLD": "ВИСОТА",
  "ALTCTL": "ВИСОТА", "LOITER": "УТРИМ", "POSHOLD": "УТРИМ", "POS HOLD": "УТРИМ", "POSCTL": "УТРИМ", "HOLD": "УТРИМ",
  "AUTO": "АВТО", "MISSION": "АВТО", "NAV WP": "АВТО", "GUIDED": "КЕРОВАНИЙ", "MANUAL": "РУЧНИЙ", "BRAKE": "ГАЛЬМО",
  "CIRCLE": "КОЛО", "SPORT": "СПОРТ", "DRIFT": "ДРЕЙФ", "FLIP": "ФЛІП", "AUTOTUNE": "АВТОНАЛАШТ", "THROW": "КИДОК",
  "TAKEOFF": "ЗЛІТ", "FOLLOW": "СЛІДУЮ", "CRUISE": "КРУЇЗ", "COURSE HOLD": "КУРС", "TURTLE": "ЧЕРЕПАХА",
  "FLIP OVER AFTER CRASH": "ЧЕРЕПАХА", "HEADFREE": "БЕЗ НОСА", "PASSTHRU": "НАПРЯМУ", "PASS": "НАПРЯМУ"
 })
 function modeName(mode) {
  var text = String(mode === undefined || mode === null ? "" : mode).trim()
  var star = text.length > 1 && text.charAt(text.length - 1) === "*"
  var key = (star ? text.slice(0, -1) : text).trim().toUpperCase()
  var word = root.modeWords[key]
  return word === undefined ? text : word + (star ? "*" : "")
 }
 function timeLeftCounting() { return String(root.timeLeft.hint || "").indexOf("Рахую") === 0 }
 function timeLeftLine() {
  var t = root.timeLeft || {}
  if (t.available !== true) return "Летіти ще: " + (root.timeLeftCounting() ? "рахую…" : "—")
  return "Летіти ще: " + (t.rough ? "≈" : "") + t.text + (t.rough ? " (за напругою)" : "")
 }
 function osdInk(name) { return String(root.levelColor(root.tileLevel(name))).replace("#", "").slice(-6) }
 // One snapshot of the drone changes a dozen values, each with its own signal, and every signal rebuilt the whole list
 // with every tile (115-230 ms on the screen's thread at the first data). The first one that matters here now only
 // marks the list; it is rebuilt once, at the end of the same call (TelemetryFields.told). ``tiles`` takes only a new
 // list: a binding that gives the same one again would still wake every tile.
 property var tiles: []
 onTilesNextChanged: if (root.tilesNext !== root.tiles) root.tiles = root.tilesNext
 readonly property var tilesNext: {
  if (telemetry.telling && telemetry.telling()) { var end = telemetry.told; return root.tiles }
  return [
  {name:"link", data:telemetry.connected === true, group:"top-left", defaultX:5, defaultY:5, text:root.linkLabel() + root.linkDetails()},
  {name:"arm", data:root.has("armed", telemetry.armed), group:"top-left", defaultX:5, defaultY:11, text:"Мотори: " + (telemetry.connected !== true ? "—" : ((telemetry.freshness || {}).armed === false ? "застаріло" : (telemetry.armed === null || telemetry.armed === undefined ? "—" : (telemetry.armed ? "увімкнені" : "вимкнені"))))},
  {name:"mode", data:root.has("flightMode", telemetry.flightMode), group:"top-left", defaultX:5, defaultY:17, text:"Режим: " + root.modeName(root.telemetryText("flightMode", telemetry.flightMode))},
  {name:"battery", data:root.has("batteryVoltage", telemetry.batteryVoltage), group:"top-right", defaultX:5, defaultY:23, text:"АКБ: " + root.telemetryText("batteryVoltage", telemetry.batteryVoltage, " В", 1) + root.optionalTelemetryText("batteryRemaining", telemetry.batteryRemaining, "%", 0)},
  {name:"gps", data:root.has("gpsFix", telemetry.gpsFix), group:"top-right", defaultX:5, defaultY:29, text:"GPS: " + root.gpsFixDisplay() + root.optionalTelemetryText("satellites", telemetry.satellites, " супутн.", 0)},
  {name:"altitude", data:root.has("altitude", telemetry.altitude), group:"bottom-left", defaultX:5, defaultY:35, text:"Висота: " + root.telemetryText("altitude", telemetry.altitude, " м", 0)},
  {name:"speed", data:root.has("groundSpeed", telemetry.groundSpeed), group:"bottom-left", defaultX:5, defaultY:41, text:"Швидкість: " + root.telemetryText("groundSpeed", root.speedKmh(telemetry.groundSpeed), " км/год", 0)},
  {name:"heading", data:root.has("heading", root.headingValue), group:"bottom-left", defaultX:5, defaultY:47, text:"Напрямок: " + root.telemetryText("heading", root.headingValue, "°", 0)},
  {name:"video", data:true, group:"top-right", defaultX:5, defaultY:53, text:"Відео: " + (video.streamId ? (video.state === "playing" ? "активне" : "перевіряється") : "немає")},
  {name:"starlink", data:root.starlinkAvailable || (root.editing && root.elementEnabled("starlink")), group:"top-right", defaultX:5, defaultY:65, text:root.starlinkLine()},
  {name:"starlinkQuality", data:root.starlinkAvailable && (root.starlinkStatus.obstructedPct !== undefined || root.starlinkStatus.dropPct !== undefined), group:"top-right", defaultX:5, defaultY:71, text:root.starlinkQualityLine()},
  {name:"starlinkSignal", data:root.starlinkAvailable && root.starlinkStatus.snrAboveNoise !== undefined, group:"top-right", defaultX:5, defaultY:77, text:root.starlinkSignalLine()},
  {name:"ipLink", data:Number((root.ipLink || {}).pingMs) >= 0 || (root.ipLink || {}).hasStream === true, group:"top-left", defaultX:5, defaultY:83, text:root.ipLinkLine()},
  {name:"ipControl", data:(root.ipControl || {}).on === true, group:"top-left", defaultX:5, defaultY:89, text:root.ipControlLine()},
  {name:"homeDistance", data:root.has("homeDistance", root.homeDistanceValue), group:"bottom-left", defaultX:5, defaultY:59, text:"До точки повернення: " + root.telemetryText("homeDistance", root.homeDistanceValue, " м", 0) + root.homeArrow()},
  // Shown while flying even before it knows (then «рахую…» / «—»); the mouse over it tells what it is based on.
  {name:"timeLeft", data:(root.timeLeft || {}).available === true || (telemetry.connected === true && telemetry.armed === true), group:"top-right", defaultX:5, defaultY:95, text:root.timeLeftLine(), hint:(root.timeLeft || {}).hint || ""}
  ]
 }
 property var visibleTiles: root.tiles.filter(function(tileData) { return root.elementEnabled(tileData.name) && (root.editing || tileData.data) })
 // The order of a corner's stack (owner 2026-12-10): what belongs together stands together — the controls and the
 // link, then mode and ARM; battery, time left, GPS; altitude, speed, heading, home.
 readonly property var stackOrder: ["ipControl", "ipLink", "link", "mode", "arm", "battery", "timeLeft", "gps", "video",
  "starlink", "starlinkQuality", "starlinkSignal", "altitude", "speed", "heading", "homeDistance"]
 function stackRank(name) { var i = root.stackOrder.indexOf(name); return i < 0 ? root.stackOrder.length : i }
 // name → [column, row] of every shown tile. The pilot's own places first (top to bottom, each on its nearest cell),
 // then the rest stacked in their corners one row apart; a tile never shares a row's cells with another — it takes
 // the first free row below (else above), so an old stack saved closer than a row comes out packed, in its order.
 readonly property var tilePlaces: root.placeTiles(root.width, root.height, root.cellW, root.cellH, root.positions,
  root.corner, root.visibleTiles, root.tileWidths)
 function placeTiles(w, h, cw, ch, saved, corner, shown, widths) {
  var out = ({})
  if (w <= 0 || h <= 0) return out
  var cols = root.gridCols, rows = root.gridRows, mc = root.marginCols, mr = root.marginRows
  var taken = []
  function span(name) { return Math.max(1, Math.min(cols, Math.round((widths[name] || cw) / cw))) }
  function clear(c, r, n) {
   for (var i = 0; i < taken.length; i++) {
    var t = taken[i]
    if (t[1] === r && c < t[0] + t[2] && c + n > t[0]) return false
   }
   return true
  }
  function put(name, c, r, n) {
   c = Math.max(0, Math.min(cols - n, c)); r = Math.max(0, Math.min(rows - 1, r))
   // Down first (a stack keeps its order), up only when nothing below is free.
   var row = -1
   for (var down = r; down < rows && row < 0; down++) if (clear(c, down, n)) row = down
   for (var up = r - 1; up >= 0 && row < 0; up--) if (clear(c, up, n)) row = up
   if (row >= 0) r = row
   taken.push([c, r, n]); out[name] = [c, r]
  }
  var own = [], rest = []
  for (var i = 0; i < shown.length; i++) {
   var p = saved[shown[i].name]
   if (p && p.length === 2) own.push(shown[i]); else rest.push(shown[i])
  }
  own.sort(function(a, b) { return saved[a.name][1] - saved[b.name][1] || saved[a.name][0] - saved[b.name][0] })
  for (i = 0; i < own.length; i++) {
   var pos = saved[own[i].name]
   put(own[i].name, Math.round(pos[0] * w / 100 / cw), Math.round(pos[1] * h / 100 / ch), span(own[i].name))
  }
  rest.sort(function(a, b) { return root.stackRank(a.name) - root.stackRank(b.name) })
  var groups = {"top-left": [], "top-right": [], "bottom-left": [], "bottom-right": []}
  for (i = 0; i < rest.length; i++) groups[corner === "corners" ? rest[i].group : corner].push(rest[i])
  var leftCols = 0
  for (i = 0; i < groups["top-left"].length; i++) leftCols = Math.max(leftCols, span(groups["top-left"][i].name))
  var order = ["top-left", "top-right", "bottom-left", "bottom-right"]
  for (var g = 0; g < order.length; g++) {
   var list = groups[order[g]]
   for (i = 0; i < list.length; i++) {
    var n = span(list[i].name)
    var c = order[g].indexOf("right") > 0 ? cols - mc - n : mc
    var r = order[g].indexOf("top") === 0 ? mr + i : rows - mr - list.length + i
    // On a narrow screen the top-right stack would lie over the top-left one: it goes below it instead.
    if (corner === "corners" && order[g] === "top-right" && leftCols > 0 && mc + leftCols + 1 > c) r += groups["top-left"].length
    put(list[i].name, c, r, n)
   }
  }
  return out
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
     && !(root.iconStyle && root.iconHidden.indexOf(modelData.name) >= 0)
   objectName: "osd-" + modelData.name
   readonly property string tileText: label.text
   property bool moving: false
   property real movingX: 0
   property real movingY: 0
   // A tile an icon style draws builds no line and no picture.
   readonly property string osdText: root.fontTiles && !(root.iconStyle && root.iconHidden.indexOf(modelData.name) >= 0) ? root.osdLine(modelData.name) : ""
   readonly property real contentWidth: root.fontTiles ? osdText.length * root.cellW : label.implicitWidth
   // Whole cells, at most the screen between its margins.
   readonly property int cells: Math.max(1, Math.min(Math.max(1, root.gridCols - 2 * root.marginCols), Math.ceil(contentWidth / root.cellW - 0.01)))
   width: cells * root.cellW
   onWidthChanged: { var widths = Object.assign({}, root.tileWidths); widths[modelData.name] = width; root.tileWidths = widths }
   Component.onCompleted: { var widths = Object.assign({}, root.tileWidths); widths[modelData.name] = width; root.tileWidths = widths }
   height: root.cellH
   readonly property bool osdTile: true
   readonly property var place: root.tilePlaces[modelData.name] || [root.marginCols, root.marginRows]
   readonly property real baseX: place[0] * root.cellW
   readonly property real baseY: place[1] * root.cellH
   readonly property var avoided: root.fcAvoid[modelData.name]
   x: moving ? movingX : (avoided ? avoided[0] : baseX)
   y: moving ? movingY : (avoided ? avoided[1] : baseY)
   // Only the text on the video, never a frame (owner decision); while arranging, the element under
   // the mouse gets a light highlight and a hand cursor. The station itself never lets one lie on another.
   radius: 4
   color: root.editing && (mouse.containsMouse || tile.moving) ? "#3380c5ff" : "transparent"
   Image {
    objectName: "osdTileText"
    visible: root.fontTiles
    // Left edge and top on the tile's first cell: every line starts on the same column.
    x: 0; y: 0
    width: Math.min(tile.contentWidth, tile.width); height: root.cellH
    asynchronous: true
    retainWhileLoading: true
    smooth: true
    fillMode: Image.Stretch
    source: root.fontTiles && root.fontTilesReady && tile.osdText !== "" ? "image://osdtext/" + root.osdInk(tile.modelData.name) + "/" + root.fcOutline + "/" + Math.round(root.osdCellPx) + "/" + root.fcFont + "/" + encodeURIComponent(tile.osdText) : ""
   }
   PlainText {
    id: label
    visible: !root.fontTiles
    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    text: tile.modelData.text
    color: root.levelColor(root.tileLevel(tile.modelData.name))
    style: root.outline ? Text.Outline : Text.Normal
    styleColor: "#cc000000"
    font.pixelSize: 13 * root.scaleFactor
    font.bold: true
    // Tabular digits: altitude, speed and battery do not jump sideways as they change.
    font.features: { "tnum": 1 }
    elide: Text.ElideRight
    width: Math.min(implicitWidth, tile.width)
   }
   // What the value is based on and what is missing (only «Скільки ще летіти» has one).
   HoverHint { objectName: "osdTileHint"; visible: !root.editing && (tile.modelData.hint || "") !== ""; text: tile.modelData.hint || ""; delay: 400; below: true }
   MouseArea {
    id: mouse
    anchors.fill: parent
    enabled: root.editing
    // Hidden in flight: a disabled MouseArea still sets its cursor (owner 2026-12-15: «мишка міняє скін»).
    visible: root.editing
    hoverEnabled: true
    cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
    property real offsetX: 0
    property real offsetY: 0
    onPressed: function(event) { offsetX = event.x; offsetY = event.y; tile.movingX = tile.x; tile.movingY = tile.y; tile.moving = true }
    onPositionChanged: function(event) {
     if (!pressed) return
     var point = mapToItem(root, event.x, event.y)
     var px = root.onCellX(point.x - offsetX), py = root.onCellY(point.y - offsetY)
     // Anywhere on the screen, to the very edge, cell by cell.
     tile.movingX = Math.max(0, Math.min((root.gridCols - tile.cells) * root.cellW, px))
     tile.movingY = Math.max(0, Math.min((root.gridRows - 1) * root.cellH, py))
    }
    onReleased: {
     var free = root.freeSpot(tile.modelData.name, tile.x, tile.y, tile.width, tile.height)
     var x = root.width > tile.width ? root.snapPercent(Math.min((root.gridCols - tile.cells) * root.cellW, root.onCellX(free[0])), root.width) : 0
     var y = root.height > tile.height ? root.snapPercent(Math.min((root.gridRows - 1) * root.cellH, root.onCellY(free[1])), root.height) : 0
     root.positionChanged(tile.modelData.name, x, y)
     tile.moving = false
     root.guideX = -1; root.guideY = -1
    }
    onCanceled: { tile.moving = false; root.guideX = -1; root.guideY = -1 }
   }
  }
 }
 Loader {
  objectName: "osdIconStyle"
  anchors.fill: parent
  active: root.iconStyle
  visible: root.tilesShown
  z: 1
  sourceComponent: OsdIconStyle { osd: root; style: root.osdStyle }
 }
 Item {
  id: landingCard
  objectName: "landingZoneCard"
  visible: root.landingShown && !root.editing
  z: 3
  width: 250 * root.scaleFactor
  height: content.implicitHeight + 18 * root.scaleFactor
  x: Math.max(root.safeMarginX, (root.width - width) / 2)
  y: Math.max(root.safeMarginY, root.topInset) + 4 * root.scaleFactor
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
    PlainText {
     text: "Зона приземлення"
     color: root.foreground
     font.pixelSize: 12 * root.scaleFactor
     font.bold: true
     Layout.fillWidth: true
    }
    PlainText {
     objectName: "osdLandingConfidence"
     visible: root.landingPrediction.available === true  // else the line below says it once
     text: root.landingPrediction.confidenceText || ""
     color: root.landingPrediction.confidence === "good" ? root.good : root.warning
     font.pixelSize: 11 * root.scaleFactor
    }
   }
   PlainText {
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
     ctx.font = (11 * root.scaleFactor) + "px sans-serif"
     // Without a compass the rough estimate is relative to the nose: «Ніс» is up then.
     ctx.fillText(prediction.frame === "body" ? "Ніс" : "Пн", 3 * root.scaleFactor, 11 * root.scaleFactor)
    }
   }
   PlainText {
    objectName: "osdLandingSummary"
    visible: root.landingPrediction.available === true
    text: (root.landingPrediction.distanceText || "") + " · " + (root.landingPrediction.bearingText || "")
    color: root.foreground
    font.pixelSize: 11 * root.scaleFactor
    font.bold: true
    Layout.fillWidth: true
   }
   PlainText {
    objectName: "osdLandingUncertainty"
    visible: root.landingPrediction.available === true
    text: (root.landingPrediction.uncertaintyText || "") + " · " + (root.landingPrediction.timeText || "")
    color: root.muted
    font.pixelSize: 11 * root.scaleFactor
    Layout.fillWidth: true
   }
   PlainText {
    objectName: "osdLandingWind"
    visible: root.landingPrediction.available === true
    text: root.landingPrediction.windText || ""
    color: root.muted
    font.pixelSize: 11 * root.scaleFactor
    Layout.fillWidth: true
   }
  }
 }
 LandingAreaMarker {
  objectName: "osdLandingMarker"
  // Over the whole frame: its lens angle counts across the frame, the part cut off by «Заповнити» included.
  x: root.videoRect.x
  y: root.videoRect.y
  width: root.videoRect.width
  height: root.videoRect.height
  z: 5
  active: root.landingShown && !root.editing && !root.mapShown
  prediction: root.landingPrediction
  // The rough (tilt) estimate names the heading it used (0 = relative to the nose without a compass).
  heading: isFinite(Number(root.landingPrediction.markerHeading))
   ? Number(root.landingPrediction.markerHeading) : Number(root.telemetry.heading)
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
 readonly property var horizonLook: Object.assign({type: "wings", color: "white", size: "medium", thickness: "normal", opacity: 0.8, tilt: 0}, (marks || {}).horizon || {})
 // The camera's lens (as LandingAreaMarker): 120° across the frame, the usual FPV lens on the SSC30KQ cameras. The
 // horizon lies where the real one is in the picture: its distance from the centre = f·tan(how far the camera looks
 // above the horizon), f from the lens and the video's width, with the camera's up-tilt (card 5) counted in.
 readonly property real lensHfovDeg: 120
 Item {
  id: horizon
  objectName: "osd-horizon"
  visible: root.tilesShown && root.elementEnabled("horizon")
  z: 2
  width: root.width; height: root.height
  clip: true
  opacity: root.horizonLook.opacity
  readonly property string type: root.horizonLook.type
  readonly property real cx: root.videoRect.x + root.videoRect.width / 2
  readonly property real cy: root.videoRect.y + root.videoRect.height / 2
  // Half the line's length: the OSD scale and the mark's size.
  readonly property real half: Math.min(root.width * 0.3, 150 * root.scaleFactor * root.markSize(root.horizonLook.size))
  readonly property real focal: Math.max(1, root.videoRect.width / 2 / Math.tan(root.lensHfovDeg * Math.PI / 360))
  readonly property real ppd: focal * Math.PI / 180
  readonly property real lw: root.markLine(root.horizonLook.thickness)
  readonly property real fontPx: Math.max(9, 11 * root.scaleFactor * root.markSize(root.horizonLook.size))
  readonly property color ink: root.markColor(root.horizonLook.color)
  readonly property real pitch: Number(root.telemetry.pitch) || 0
  readonly property real roll: Number(root.telemetry.roll) || 0
  readonly property bool known: root.attitudeAvailable()
  // How far the camera looks above the horizon (body x forward; the camera tilted up by «tilt»).
  readonly property real elevation: {
   var t = (Number(root.horizonLook.tilt) || 0) * Math.PI / 180
   var p = pitch * Math.PI / 180, r = roll * Math.PI / 180
   var e = known ? Math.asin(Math.max(-1, Math.min(1, Math.cos(t) * Math.sin(p) + Math.sin(t) * Math.cos(r) * Math.cos(p)))) : t
   return Math.max(-85, Math.min(85, e * 180 / Math.PI))
  }
  // Pixels below the centre (along the turned picture) where the horizon lies.
  readonly property real offset: focal * Math.tan(elevation * Math.PI / 180)
  // What stays on the screen: drawn again only when the look or the size changes. Every ``key`` is a text: a list is a new
  // one each time something is told, the same or not (the compass scale was drawn three times at every opening).
  Canvas {
   id: horizonFixed
   objectName: "osd-horizon-fixed"
   anchors.fill: parent
   property string key: [horizon.type, horizon.cx, horizon.cy, horizon.half, horizon.lw, String(horizon.ink), horizon.fontPx].join()
   onKeyChanged: requestPaint()
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    markPainter.horizonFixed(ctx, horizon.type, horizon.cx, horizon.cy, horizon.half, horizon.ink, horizon.lw, horizon.fontPx)
   }
  }
  // What turns and moves with the drone: drawn once, then only turned and moved on the GPU (smooth at the
  // screen's frame rate between the telemetry's 10–20 updates a second).
  Item {
   id: attitude
   objectName: "osd-horizon-attitude"
   x: horizon.cx; y: horizon.cy
   width: 0; height: 0
   rotation: horizon.known ? -horizon.roll : 0
   Behavior on rotation { RotationAnimation { duration: 50; direction: RotationAnimation.Shortest } }
   // The line: drawn once, moved along the turned picture.
   Canvas {
    id: horizonCanvas
    objectName: "osd-horizon-canvas"
    readonly property real span: Math.hypot(root.width, root.height) / 2 + 8
    readonly property real reachX: horizon.type === "hud" ? span : horizon.half * 1.15 + 4
    width: Math.ceil(2 * reachX); height: Math.ceil(4 * Math.max(4, horizon.half * 0.06) + 16)
    x: -width / 2
    y: -height / 2 + offsetShown
    property real offsetShown: horizon.offset
    Behavior on offsetShown { NumberAnimation { duration: 50 } }
    property string key: [horizon.type, horizon.half, horizon.lw, String(horizon.ink), width, height].join()
    onKeyChanged: requestPaint()
    onPaint: {
     var ctx = getContext("2d")
     ctx.reset()
     ctx.translate(width / 2, height / 2)
     markPainter.horizonMoving(ctx, horizon.type, horizon.half, horizon.ppd, horizon.ink, horizon.lw, horizon.fontPx, span, "line")
    }
   }
   // The pitch ladder: only the rungs within ±24° of the picture's centre are seen (as a HUD), so
   // it never fills the picture; the window stays on the centre while the ladder slides through it.
   Item {
    objectName: "osd-horizon-ladder-window"
    visible: markPainter.ladderStyle(horizon.type)
    readonly property real reach: 24 * horizon.ppd
    width: 2 * (horizon.half * 0.42 + 4 * horizon.fontPx); height: 2 * reach
    x: -width / 2; y: -height / 2
    clip: true
    Canvas {
     id: ladderCanvas
     objectName: "osd-horizon-ladder"
     width: parent.width; height: Math.ceil(2 * 82 * horizon.ppd)
     x: 0
     y: parent.height / 2 - height / 2 + horizonCanvas.offsetShown
     property string key: [horizon.type, horizon.half, horizon.ppd, horizon.lw, String(horizon.ink), horizon.fontPx, width, height, parent.visible].join()
     onKeyChanged: if (parent.visible) requestPaint()
     onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      ctx.translate(width / 2, height / 2)
      markPainter.horizonMoving(ctx, horizon.type, horizon.half, horizon.ppd, horizon.ink, horizon.lw, horizon.fontPx, 0, "ladder")
     }
    }
   }
  }
  // The roll pointer on the fixed scale, turned with the drone.
  Canvas {
   objectName: "osd-horizon-pointer"
   visible: horizon.known && markPainter.hasRollScale(horizon.type)
   width: 2 * horizon.half + 4; height: width
   x: horizon.cx - width / 2; y: horizon.cy - height / 2
   rotation: attitude.rotation
   property string key: [horizon.half, String(horizon.ink)].join()
   onKeyChanged: requestPaint()
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    markPainter.rollPointer(ctx, width / 2, height / 2, horizon.half, horizon.ink)
   }
  }
  PlainText {
   objectName: "osd-horizon-unavailable"
   x: horizon.cx - width / 2; y: horizon.cy + 8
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
  x: root.videoRect.x + root.videoRect.width / 2 - width / 2
  y: root.videoRect.y + root.videoRect.height / 2 - height / 2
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
    markPainter.reticle(ctx, look.shape, width, root.markColor(look.color), root.markLine(look.thickness))
   }
  }
 }
 // The compass tape (2.1.14): the drone's heading at the top centre, home and the pilot's map points on it at their
 // bearing from the drone with their distance; one off the tape = an arrow at its edge. The scale is drawn once and
 // slid on the GPU, so it turns smoothly. No heading or no GPS: grey, with the reason under it.
 Item {
  id: compass
  objectName: "osd-compass"
  readonly property real k: root.scaleFactor
  visible: root.tilesShown && root.elementEnabled("compass") && (root.editing || telemetry.connected === true)
  z: 3
  // Between the top corners' tiles; when they leave too little room, under them.
  readonly property real cornerWidth: {
   var widest = 0
   for (var i = 0; i < root.visibleTiles.length; i++) {
    var t = root.visibleTiles[i]
    if ((t.group === "top-left" || t.group === "top-right") && !root.positions[t.name]) widest = Math.max(widest, root.tileWidths[t.name] || 0)
   }
   return widest
  }
  readonly property real roomBetween: root.width - 2 * (root.marginCols * root.cellW + cornerWidth + 8 * k)
  readonly property bool underCorners: roomBetween < 220 * k
  readonly property real cornersBottom: {
   var bottom = 0
   for (var i = 0; i < root.children.length; i++) {
    var c = root.children[i]
    if (c.osdTile === true && c.visible && c.y < root.height / 2 && (c.modelData.group === "top-left" || c.modelData.group === "top-right")) bottom = Math.max(bottom, c.y + c.height)
   }
   return bottom
  }
  width: Math.min(root.width * 0.6, 440 * k, underCorners ? root.width - 2 * root.safeMarginX : roomBetween)
  height: 76 * k
  // The words beside the box and under the marks: read over a bright sky, whatever the OSD's scale.
  readonly property real smallFont: Math.max(13, 13 * k)
  x: moving ? movingX : root.centeredLeft("compass", width, 50)
  // Never pushed down by the station's banners: they go under it (owner 2026-12-16, «Автоперевірка 2.1.31»).
  y: moving ? movingY : root.centeredTop("compass", height, root.height > 0 ? (Math.max(root.safeMarginY, underCorners ? cornersBottom + 4 * k : 0) + height / 2) * 100 / root.height : 6)
  property bool moving: false
  property real movingX: 0
  property real movingY: 0
  readonly property real span: 100  // degrees across the tape
  readonly property real ppd: width / span
  readonly property bool hasHeading: isFinite(root.droneHeading)
  readonly property string reason: !hasHeading ? (telemetry.connected === true ? "немає напрямку" : "немає даних з польотника") : root.compassReason
  // Grey only without a heading: no position hides the marks, the tape itself is still right.
  readonly property bool grey: !hasHeading
  readonly property color ink: grey ? "#a9b4bf" : root.textColor
  // The heading followed by the shortest way round, eased over one telemetry step.
  property real shown: 0
  property bool started: false
  readonly property real target: root.droneHeading
  onTargetChanged: {
   if (!hasHeading || !isFinite(target)) return
   if (!started) { started = true; shownAnim.enabled = false; shown = target; shownAnim.enabled = true; return }
   var now = ((shown % 360) + 360) % 360
   shown = shown + ((target - now + 540) % 360 - 180)
  }
  Behavior on shown { id: shownAnim; NumberAnimation { duration: 80 } }
  readonly property real heading: ((shown % 360) + 360) % 360
  // Owner 2026-12-15: no band behind the scale (white ticks with a dark edge, as the rest of the OSD); the heading a
  // bigger number in a small box with the pointer under it, above the scale; the marks under the scale; no long words.
  readonly property real boxHeight: 20 * k
  readonly property real pointerHeight: 6 * k
  readonly property real tapeTop: boxHeight + pointerHeight
  readonly property real tapeHeight: 20 * k
  readonly property real marksTop: tapeTop + tapeHeight + 1 * k
  function rel(bearing) { return ((Number(bearing) - compass.heading + 540) % 360) - 180 }
  Item {
   objectName: "osd-compass-tape"
   x: 0; y: compass.tapeTop; width: parent.width; height: compass.tapeHeight
   clip: true
   opacity: compass.grey ? 0.55 : 1
   Canvas {
    id: compassScale
    objectName: "osd-compass-scale"
    // −60…420°: wherever the heading is, the window shows a whole piece.
    width: Math.ceil(480 * compass.ppd); height: parent.height
    x: Math.round((compass.width / 2 - (compass.heading + 60) * compass.ppd) * 2) / 2
    property string key: [compass.ppd, height, String(compass.ink), compass.k, root.compassShows("cardinal"), root.compassShows("degrees")].join()
    onKeyChanged: requestPaint()
    onPaint: {
     var ctx = getContext("2d")
     ctx.reset()
     var names = {0: "ПН", 90: "СХ", 180: "ПД", 270: "ЗХ", 360: "ПН"}
     var lw = Math.max(1, compass.k)
     var top = 1.5 * compass.k  // the ticks hang from the pointer's side; their dark edge stays inside
     for (var d = -60; d <= 420; d += 5) {
      var x = (d + 60) * compass.ppd, deg = ((d % 360) + 360) % 360
      var len = d % 30 === 0 ? 7 : (d % 10 === 0 ? 5 : 3)
      markPainter.strokeBoth(ctx, String(compass.ink), lw, function() { ctx.moveTo(x, top); ctx.lineTo(x, top + len * compass.k) }, false)
      if (d % 30 === 0) {
       var cardinal = names[deg] !== undefined
       var text = cardinal && root.compassShows("cardinal") ? names[deg] : String(deg)
       if (cardinal ? !root.compassShows("cardinal") && !root.compassShows("degrees") : !root.compassShows("degrees")) continue
       markPainter.label(ctx, text, x, height * 0.68, deg === 0 ? "#ff8f80" : String(compass.ink), (deg % 90 === 0 ? 11 : 10) * compass.k, "center")
      }
     }
    }
   }
  }
  // The heading: a bigger number in a small box, its pointer down into the scale.
  Rectangle {
   id: compassBox
   objectName: "osd-compass-box"
   width: Math.max(40 * compass.k, headingText.implicitWidth + 12 * compass.k); height: compass.boxHeight
   x: (compass.width - width) / 2; y: 0
   radius: 3 * compass.k
   color: "#a6000000"
   border.width: Math.max(1, compass.k); border.color: compass.grey ? "#a9b4bf" : root.textColor
   PlainText {
    id: headingText
    objectName: "osd-compass-heading"
    anchors.centerIn: parent
    text: compass.hasHeading ? Math.round(compass.heading) % 360 + "°" : "—"
    color: compass.ink
    style: Text.Outline; styleColor: "#cc000000"
    font.pixelSize: 15 * compass.k; font.bold: true
    font.features: { "tnum": 1 }
   }
  }
  Canvas {
   objectName: "osd-compass-pointer"
   z: 2
   width: 12 * compass.k; height: compass.pointerHeight + 1
   x: (compass.width - width) / 2; y: compass.boxHeight - 1
   property string key: [String(compass.ink), width, height].join()
   onKeyChanged: requestPaint()
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    ctx.beginPath(); ctx.moveTo(1, 0); ctx.lineTo(width - 1, 0); ctx.lineTo(width / 2, height - 1); ctx.closePath()
    ctx.fillStyle = String(compass.ink); ctx.fill(); ctx.strokeStyle = "rgba(0,0,0,0.6)"; ctx.lineWidth = 1; ctx.stroke()
   }
  }
  // The wind: an arrow over the scale where it blows FROM (pointing down the way it blows), its speed at the box's
  // left («вітер 6 м/с», «· прогноз» when it is the forecast, not the controller's own estimate).
  readonly property bool windShown: hasHeading && root.compassShows("wind") && root.compassWind.fromDeg !== undefined
  Canvas {
   id: windArrow
   objectName: "osd-compass-wind"
   visible: compass.windShown
   readonly property real r: compass.rel(root.compassWind.fromDeg)
   readonly property real limit: compass.span / 2 - 4
   readonly property int edge: r > limit ? 1 : (r < -limit ? -1 : 0)
   width: 12 * compass.k; height: 9 * compass.k
   x: compass.width / 2 + Math.max(-limit, Math.min(limit, r)) * compass.ppd - width / 2
   y: compass.tapeTop - height + 2 * compass.k
   property string key: [width, edge].join()
   onKeyChanged: requestPaint()
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    var w = width, h = height
    ctx.beginPath()
    if (edge !== 0) { ctx.moveTo(w / 2 + edge * w * 0.45, h / 2); ctx.lineTo(w / 2 - edge * w * 0.35, 1); ctx.lineTo(w / 2 - edge * w * 0.35, h - 1) }
    else { ctx.moveTo(1, 1); ctx.lineTo(w / 2, h * 0.38); ctx.lineTo(w - 1, 1); ctx.lineTo(w / 2, h - 1) }
    ctx.closePath()
    ctx.fillStyle = "#9fd8ff"; ctx.fill(); ctx.lineWidth = 1.2; ctx.strokeStyle = "rgba(0,0,0,0.75)"; ctx.stroke()
   }
  }
  Column {
   objectName: "osd-compass-wind-text"
   visible: compass.windShown
   readonly property string text: windSpeed.text + (windKind.text ? " · " + windKind.text : "")
   anchors.left: parent.left
   y: Math.max(0, (compass.boxHeight - height) / 2)
   width: Math.max(0, (compass.width - compassBox.width) / 2 - 4 * compass.k)
   spacing: -2 * compass.k
   // Two lines above the scale with any system font: a taller one only loses its empty space.
   readonly property real lineRoom: Math.max(compass.smallFont, compass.tapeTop / 2)
   PlainText {
    id: windSpeed
    height: Math.min(implicitHeight, parent.lineRoom); verticalAlignment: Text.AlignVCenter
    width: parent.width; elide: Text.ElideRight
    text: root.compassWind.speedMs !== undefined ? "вітер " + Math.round(Number(root.compassWind.speedMs)) + " м/с" : ""
    color: "#9fd8ff"
    style: Text.Outline; styleColor: "black"
    font.pixelSize: compass.smallFont; font.bold: true
   }
   PlainText {
    id: windKind
    height: Math.min(implicitHeight, parent.lineRoom); verticalAlignment: Text.AlignVCenter
    visible: text !== ""
    width: parent.width; elide: Text.ElideRight
    text: root.compassWind.source === "forecast" ? "прогноз" : ""
    color: "#9fd8ff"
    style: Text.Outline; styleColor: "black"
    font.pixelSize: compass.smallFont
   }
  }
  // A few words at the box's right, never under it: «позиція: Starlink» (where the position comes from without GPS,
  // not a warning), «немає позиції», «немає напрямку».
  PlainText {
   objectName: "osd-compass-note"
   readonly property string words: !compass.hasHeading ? "немає напрямку" : root.compassNote
   visible: words !== ""
   text: words
   anchors.right: parent.right
   width: Math.min(implicitWidth, Math.max(0, (compass.width - compassBox.width) / 2 - 4 * compass.k))
   elide: Text.ElideRight
   y: (compass.boxHeight - height) / 2
   color: !compass.hasHeading ? root.warning : (root.compassNote.indexOf("Starlink") >= 0 ? root.textColor : "#a9b4bf")
   style: Text.Outline; styleColor: "black"
   font.pixelSize: compass.smallFont; font.bold: true
  }
  // Home and the map's points.
  Repeater {
   model: compass.hasHeading ? root.compassShownMarks : []
   delegate: Item {
    id: mark
    required property var modelData
    readonly property real r: compass.rel(modelData.bearing)
    readonly property real limit: compass.span / 2 - 4
    readonly property int edge: r > limit ? 1 : (r < -limit ? -1 : 0)
    readonly property bool home: modelData.kind === "home"
    objectName: "osd-compass-mark-" + (home ? "home" : modelData.name)
    z: home ? 2 : 1
    width: 1; height: 1
    x: compass.width / 2 + Math.max(-limit, Math.min(limit, r)) * compass.ppd
    y: compass.marksTop
    readonly property bool landing: modelData.kind === "landing"
    readonly property color tint: home ? "#5cf08f" : (landing ? "#ffb14a" : "#6fe7ff")
    Canvas {
     objectName: "osd-compass-icon"
     width: 12 * compass.k; height: 12 * compass.k
     x: -width / 2; y: 0
     property string key: [mark.home, mark.landing, mark.edge, String(mark.tint), width].join()
     onKeyChanged: requestPaint()
     onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      var w = width, h = height
      ctx.beginPath()
      if (mark.edge !== 0) {  // off the tape: an arrow to the side to turn
       var e = mark.edge
       ctx.moveTo(w / 2 + e * w * 0.45, h / 2); ctx.lineTo(w / 2 - e * w * 0.35, h * 0.1); ctx.lineTo(w / 2 - e * w * 0.35, h * 0.9)
      } else if (mark.landing) {  // a ring with a dot: where it would come down
       ctx.moveTo(w - 1.5, h / 2); ctx.arc(w / 2, h / 2, w / 2 - 1.5, 0, Math.PI * 2)
       ctx.moveTo(w / 2 + w * 0.15, h / 2); ctx.arc(w / 2, h / 2, w * 0.15, 0, Math.PI * 2, true)
      } else if (mark.home) {  // a little house
       ctx.moveTo(w / 2, 1); ctx.lineTo(w - 1, h * 0.48); ctx.lineTo(w * 0.8, h * 0.48); ctx.lineTo(w * 0.8, h - 1)
       ctx.lineTo(w * 0.2, h - 1); ctx.lineTo(w * 0.2, h * 0.48); ctx.lineTo(1, h * 0.48)
      } else {  // a diamond
       ctx.moveTo(w / 2, 1); ctx.lineTo(w - 2, h / 2); ctx.lineTo(w / 2, h - 1); ctx.lineTo(2, h / 2)
      }
      ctx.closePath()
      ctx.fillStyle = String(mark.tint); ctx.fill()
      ctx.lineWidth = 1.2; ctx.strokeStyle = "rgba(0,0,0,0.75)"; ctx.stroke()
     }
    }
    PlainText {
     objectName: "osd-compass-label"
     text: (mark.home ? "Дім" : mark.modelData.name) + " · " + mark.modelData.distanceText
     x: mark.edge > 0 ? -width + 6 * compass.k : (mark.edge < 0 ? -6 * compass.k : -width / 2)
     y: 11 * compass.k
     color: mark.tint
     style: Text.Outline; styleColor: "black"
     font.pixelSize: compass.smallFont; font.bold: true
     font.features: { "tnum": 1 }
    }
   }
  }
  // Moved like the tiles while arranging (its centre is kept).
  Rectangle { anchors.fill: parent; visible: root.editing && (compassMouse.containsMouse || compass.moving); radius: 4; color: "#3380c5ff" }
  MouseArea {
   id: compassMouse
   anchors.fill: parent
   enabled: root.editing
   visible: root.editing  // in flight the compass leaves the cursor alone
   hoverEnabled: true
   cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
   property real offsetX: 0
   property real offsetY: 0
   onPressed: function(event) { offsetX = event.x; offsetY = event.y; compass.movingX = compass.x; compass.movingY = compass.y; compass.moving = true }
   onPositionChanged: function(event) {
    if (!pressed) return
    var point = mapToItem(root, event.x, event.y)
    compass.movingX = Math.max(0, Math.min(root.width - compass.width, root.onCellX(point.x - offsetX)))
    compass.movingY = Math.max(0, Math.min(root.height - compass.height, root.onCellY(point.y - offsetY)))
   }
   onReleased: {
    root.positionChanged("compass", root.snapPercent(compass.x + compass.width / 2, root.width), root.snapPercent(compass.y + compass.height / 2, root.height))
    compass.moving = false
   }
   onCanceled: compass.moving = false
  }
 }
 MarkPainter { id: markPainter }
 // The item that shows the video under this OSD (a VideoOutput, or an Image standing in for it), null = none.
 property Item videoItem: null
 // Where the video's picture lies in this overlay: the controller's OSD grid covers exactly it, edge to edge
 // (owner, 2026-12-07: «завжди осд на ввесь екран»), following the letterbox of the fit and the window; the
 // whole overlay when there is no video (no frame yet, the item hidden).
 // The whole video frame in this overlay: the picture with «Вписати» (bars around it), bigger than the overlay with
 // «Заповнити» (its edges cut off); the whole overlay when there is no video (no frame yet, the item hidden).
 readonly property rect videoRect: {
  var v = root.videoItem
  var mine = Qt.rect(0, 0, root.width, root.height)
  if (!v || !v.visible || v.width <= 0 || v.height <= 0) return mine
  var r = Qt.rect(0, 0, v.width, v.height)
  if (v.contentRect !== undefined && v.contentRect.width > 0 && v.contentRect.height > 0) r = v.contentRect
  else if (v.paintedWidth !== undefined && v.paintedWidth > 0 && v.paintedHeight > 0)
   r = Qt.rect((v.width - v.paintedWidth) / 2, (v.height - v.paintedHeight) / 2, v.paintedWidth, v.paintedHeight)
  // Moves and resizes of either item make it count again (mapFromItem itself is not watched).
  var moved = v.x + v.y + root.x + root.y + root.width + root.height
  var p = root.mapFromItem(v, r.x, r.y)
  return Qt.rect(p.x, p.y, r.width, r.height)
 }
 // Where the video's picture is SEEN in this overlay: the controller's OSD grid covers exactly it, edge to edge
 // (owner, 2026-12-07: «завжди осд на ввесь екран»), following the letterbox of «Вписати», the cut edges of
 // «Заповнити» and the window.
 readonly property rect fcArea: {
  var v = root.videoItem
  var mine = Qt.rect(0, 0, root.width, root.height)
  if (!v || !v.visible || v.width <= 0 || v.height <= 0) return mine
  var r = root.videoRect
  // Only the part inside the video item (a filled picture is bigger than it).
  var box = root.mapFromItem(v, 0, 0)
  var left = Math.max(box.x, r.x), top = Math.max(box.y, r.y)
  var right = Math.min(box.x + v.width, r.x + r.width), bottom = Math.min(box.y + v.height, r.y + r.height)
  if (right - left < 2 || bottom - top < 2) return mine
  return Qt.rect(left, top, right - left, bottom - top)
 }
 // A cell's shape (width / height × 1000) once the grid covers fcArea: the picture is drawn in that shape, so
 // it is stretched evenly and the characters keep theirs (osd_displayport.cell_width).
 readonly property int fcCellShape: Math.round(1000 * (fcArea.width / Math.max(1, root.fcColumns)) / Math.max(1, fcArea.height / Math.max(1, root.fcRows)))
 // A cell's height on the screen (in steps of 6 px, so a resize redraws seldom): the font sheet nearest to it is used.
 readonly property int fcCellPx: Math.max(6, Math.round(fcArea.height / Math.max(1, root.fcRows) / 6) * 6)
 Item {
  id: fcScreen
  objectName: "osdFcScreen"
  visible: root.fcShown
  x: root.fcArea.x
  y: root.fcArea.y
  width: root.fcArea.width
  height: root.fcArea.height
  Image {
   objectName: "osdFcPicture"
   anchors.fill: parent
   asynchronous: true
   retainWhileLoading: true
   cache: false
   smooth: true
   fillMode: Image.Stretch
   source: root.fcShown ? "image://fcosd/" + root.fcFrame + "/" + root.fcInk + "/" + root.fcOutline + "/" + root.fcCellShape + "/" + root.fcFont + "/" + root.fcCellPx : ""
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
  // The grid is the OSD's own cells: it follows the OSD size.
  readonly property real stepX: root.cellW
  readonly property real stepY: root.cellH
  onStepXChanged: requestPaint()
  onStepYChanged: requestPaint()
  onPaint: {
   var ctx = getContext("2d")
   ctx.clearRect(0, 0, width, height)
   ctx.strokeStyle = "rgba(255,255,255,0.07)"
   ctx.lineWidth = 1
   ctx.beginPath()
   var sx = root.cellW, sy = root.cellH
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



