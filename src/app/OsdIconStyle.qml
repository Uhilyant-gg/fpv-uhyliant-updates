pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes

// The station's OSD in an icon style (owner 2026-12-11: «мінімум тексту, максимум зрозумілих динамічних значків»;
// three concepts approved): «Кутки» (corners, like DJI goggles), «HUD» (speed and height on moving tapes, like a
// fighter's HUD), «Кільця» (ring gauges, like a car or a watch). Every value is an icon and a number; the icons
// move with the value (the battery drains, link bars drop, the home arrow turns, the tapes scroll, the rings close).
// White with a soft dark edge; amber / red and a slow blink only on a problem (the overlay's thresholds); words
// only in the critical alerts the station already shows above the video. Nothing the controller's own OSD shows
// as a state (flight mode, ARM) is drawn here. A value the station does not have is not drawn — in «Розставити
// елементи» it shows grey. The pilot's on/off and his places for each element work as with the tiles.
Item {
 id: layer
 required property Item osd
 property string style: "corners"
 anchors.fill: parent

 readonly property var tel: osd.telemetry || ({})
 readonly property real u: 1.2 * osd.scaleFactor * Math.max(0.8, Math.min(1.7, osd.height / 720))
 readonly property color ink: osd.textColor
 readonly property color halo: "#b3000000"
 readonly property color amber: "#ffc233"
 readonly property color red: "#ff5a4d"
 readonly property color dim: "#8c9aa8"
 readonly property real margin: Math.max(osd.safeMarginX, 14 * layer.u)
 readonly property real gap: 8 * layer.u
 // The OSD's own figures font: Fira Sans Condensed SemiBold (SIL OFL 1.1, fonts/fira), a clear DIN-like face
 // with Ukrainian letters.
 FontLoader { id: figures; source: "fonts/fira/FiraSansCondensed-SemiBold.ttf" }
 readonly property string family: figures.status === FontLoader.Ready ? figures.name : "Segoe UI"

 function levelInk(level) { return level === "bad" ? layer.red : (level === "warn" ? layer.amber : layer.ink) }
 function num(v) { var n = Number(v); return v !== undefined && v !== null && v !== "" && isFinite(n) ? n : NaN }
 function fresh(field) { return osd.telemetry.connected === true && (osd.telemetry.freshness || {})[field] !== false }
 function value(field) { return layer.fresh(field) ? layer.num(layer.tel[field]) : NaN }
 function fmt(n, digits) { return isFinite(n) ? n.toFixed(digits || 0).replace(".", ",") : "—" }

 // ---------------------------------------------------------------- values
 readonly property real cells: Number(layer.tel.cellCount) > 0 ? Number(layer.tel.cellCount) : Number((osd.thresholds || {}).cellCount)
 readonly property real volts: layer.value("batteryVoltage")
 readonly property real cellVolts: layer.cells > 0 && isFinite(layer.volts) ? layer.volts / layer.cells : NaN
 // The charge: the controller's own % when it sends one, else a rough one from the cell voltage (3.3…4.2 V).
 readonly property real batteryPct: {
  var p = layer.value("batteryRemaining")
  if (isFinite(p)) return Math.max(0, Math.min(100, p))
  if (isFinite(layer.cellVolts)) return Math.max(0, Math.min(100, (layer.cellVolts - 3.3) / 0.9 * 100))
  return NaN
 }
 readonly property real lq: layer.value("linkQuality")
 readonly property real pingMs: Number((osd.ipLink || {}).pingMs) >= 0 ? Number(osd.ipLink.pingMs) : NaN
 readonly property int pingBars: !isFinite(layer.pingMs) ? 0 : (layer.pingMs <= 60 ? 4 : (layer.pingMs <= 120 ? 3 : (layer.pingMs <= 250 ? 2 : 1)))
 readonly property real sats: layer.value("satellites")
 readonly property bool gpsFix: Number(layer.tel.gpsFix) >= 2 && layer.fresh("gpsFix")
 readonly property real altitude: layer.value("altitude")
 readonly property real speed: { var v = layer.value("groundSpeed"); return isFinite(v) ? Number(osd.speedKmh(v)) : NaN }
 readonly property real heading: layer.value("heading")
 readonly property real homeM: layer.value("homeDistance")
 // Home's direction from the nose (degrees, clockwise), NaN when unknown.
 readonly property real homeRel: {
  var b = layer.value("homeBearing"), h = layer.heading
  return isFinite(b) && isFinite(h) ? ((b - h) % 360 + 360) % 360 : NaN
 }
 readonly property var flt: osd.timeLeft || ({})
 // The ring of «Скільки ще летіти» closes from the most seen in this flight.
 property real leftMax: 0
 readonly property real leftS: layer.flt.available === true ? Number(layer.flt.seconds) : NaN
 onLeftSChanged: if (isFinite(layer.leftS) && layer.leftS > layer.leftMax) layer.leftMax = layer.leftS
 readonly property var control: osd.ipControl || ({})
 readonly property var sl: osd.starlinkStatus || ({})

 // ---------------------------------------------------------------- what each element shows
 // name → is there something to show (never a made-up value).
 function hasData(name) {
  switch (name) {
  case "battery": return isFinite(layer.volts) || isFinite(layer.batteryPct)
  case "link": return isFinite(layer.lq)
  case "ipLink": return isFinite(layer.pingMs)
  case "ipControl": return layer.control.on === true
  case "timeLeft": return layer.flt.available === true
  case "gps": return osd.telemetry.connected === true && (isFinite(layer.sats) || layer.tel.gpsFix !== undefined)
  case "altitude": return isFinite(layer.altitude)
  case "speed": return isFinite(layer.speed)
  case "heading": return isFinite(layer.heading) && !osd.elementEnabled("compass")
  case "homeDistance": return isFinite(layer.homeM)
  case "starlink": return osd.starlinkAvailable === true
  }
  return false
 }
 readonly property var drawn: ["battery", "link", "ipLink", "ipControl", "timeLeft", "gps", "altitude", "speed", "heading", "homeDistance", "starlink"]

 // ---------------------------------------------------------------- where each element stands
 // Per style: corner stacks (top ones grow down, bottom ones up; «row» grows to the right) and the tapes.
 readonly property var layouts: ({
  corners: {tl: ["battery", "link", "ipLink", "ipControl"], tr: ["timeLeft", "gps", "starlink"],
            bl: ["heading", "speed", "altitude"], br: ["homeDistance"]},
  hud: {tl: ["link", "ipLink", "ipControl", "gps"], tr: ["timeLeft", "starlink"], bl: ["heading", "battery"],
        br: ["homeDistance"], tapeL: ["speed"], tapeR: ["altitude"]},
  rings: {tl: ["altitude", "speed", "heading"], tr: ["gps", "starlink", "link", "ipControl"],
          row: ["battery", "ipLink", "timeLeft"], br: ["homeDistance"]}
 })
 property var sizes: ({})
 function noteSize(name, w, h) {
  var s = layer.sizes[name]
  if (s && s[0] === w && s[1] === h) return
  var next = Object.assign({}, layer.sizes); next[name] = [w, h]; layer.sizes = next
 }
 function shownNow(name) { return osd.elementEnabled(name) && (osd.editing || layer.hasData(name)) }
 // Which elements stand now, as one string: the places below are worked out again only when it (or a size)
 // changes, not on every telemetry update.
 readonly property string shownKey: layer.drawn.filter(function(n) { return layer.shownNow(n) }).join(",")
 function shownIn(name) { return ("," + layer.shownKey + ",").indexOf("," + name + ",") >= 0 }
 // name → [x, y]: the pilot's own place when he set one, else the style's stack.
 readonly property var places: {
  var out = ({}), L = layer.layouts[layer.style] || layer.layouts.corners
  var W = osd.width, H = osd.height, m = layer.margin, g = layer.gap
  function size(n) { return layer.sizes[n] || [0, 0] }
  function stack(list, fromTop, rightSide) {
   var y = fromTop ? Math.max(m, osd.cornersClear ? 0 : osd.topInset) : H - m
   for (var i = 0; i < list.length; i++) {
    var n = list[i]
    if (!layer.shownIn(n)) continue
    var s = size(n)
    if (!fromTop) y -= s[1]
    out[n] = [rightSide ? W - m - s[0] : m, y]
    y = fromTop ? y + s[1] + g : y - g
   }
  }
  stack(L.tl || [], true, false); stack(L.tr || [], true, true)
  stack(L.bl || [], false, false); stack(L.br || [], false, true)
  var x = m
  for (var i = 0; i < (L.row || []).length; i++) {
   var n = L.row[i]
   if (!layer.shownIn(n)) continue
   var s = size(n)
   out[n] = [x, H - m - s[1]]; x += s[0] + g * 2
  }
  for (i = 0; i < (L.tapeL || []).length; i++) { s = size(L.tapeL[i]); out[L.tapeL[i]] = [W * 0.2 - s[0], (H - s[1]) / 2] }
  for (i = 0; i < (L.tapeR || []).length; i++) { s = size(L.tapeR[i]); out[L.tapeR[i]] = [W * 0.8, (H - s[1]) / 2] }
  return out
 }
 function placeOf(name, w, h) {
  var p = osd.positions[name]
  if (p && p.length === 2) return [Math.max(0, Math.min(osd.width - w, p[0] * osd.width / 100)), Math.max(0, Math.min(osd.height - h, p[1] * osd.height / 100))]
  return layer.places[name] || [layer.margin, layer.margin]
 }
 function kindOf(name) {
  var L = layer.layouts[layer.style] || ({})
  if ((L.tapeL || []).indexOf(name) >= 0 || (L.tapeR || []).indexOf(name) >= 0) return "tape"
  if ((L.row || []).indexOf(name) >= 0) return "ring"
  if (layer.style === "rings" && name === "homeDistance") return "rose"
  return "icon"
 }

 // ---------------------------------------------------------------- building blocks
 component Figure: PlainText {
  property bool small: false
  // (fallbacks: while the style is being switched off, the layer's values are gone before its texts)
  property color tint: layer.ink || "white"
  color: tint
  font.family: layer.family || "sans-serif"
  font.pixelSize: (small ? 14 : 25) * layer.u
  font.weight: small ? Font.Medium : Font.DemiBold
  // Figures of one width: a changing number never makes its element jump or the stack move.
  font.features: { "tnum": 1 }
  style: Text.Outline
  styleColor: layer.halo || "black"
 }
 // A stroke with a soft dark edge under it (two paths: the edge, then the ink).
 component Stroke: Shape {
  id: stroke
  property string d: ""
  property color tint: layer.ink
  property real w: 2.2 * layer.u
  preferredRendererType: Shape.GeometryRenderer
  ShapePath { strokeColor: layer.halo; strokeWidth: stroke.w + 2.6 * layer.u; fillColor: "transparent"; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin; PathSvg { path: stroke.d } }
  ShapePath { strokeColor: stroke.tint; strokeWidth: stroke.w; fillColor: "transparent"; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin; PathSvg { path: stroke.d } }
 }
 component Solid: Shape {
  id: solid
  property string d: ""
  property color tint: layer.ink
  preferredRendererType: Shape.GeometryRenderer
  ShapePath { strokeColor: layer.halo; strokeWidth: 2.4 * layer.u; fillColor: solid.tint; joinStyle: ShapePath.RoundJoin; PathSvg { path: solid.d } }
 }
 component Battery: Item {
  id: bat
  property real pct: 0
  property color tint: layer.ink
  width: 46 * layer.u; height: 22 * layer.u
  Rectangle { anchors.fill: body; anchors.margins: -1.5 * layer.u; radius: 4 * layer.u; color: "transparent"; border.color: layer.halo; border.width: 1.8 * layer.u }
  Rectangle { id: body; width: parent.width - 4 * layer.u; height: parent.height; radius: 3 * layer.u; color: "transparent"; border.color: bat.tint; border.width: 2 * layer.u }
  Rectangle { x: body.width; y: parent.height * 0.3; width: 4 * layer.u; height: parent.height * 0.4; radius: 1; color: bat.tint }
  Rectangle {
   x: 3.5 * layer.u; y: 3.5 * layer.u; height: parent.height - 7 * layer.u; radius: 1.5 * layer.u; color: bat.tint
   width: Math.max(isFinite(bat.pct) && bat.pct > 0 ? 2 * layer.u : 0, (body.width - 7 * layer.u) * (isFinite(bat.pct) ? bat.pct : 0) / 100)
  }
 }
 component Bars: Row {
  id: bars
  property int lit: 0
  property color tint: layer.ink
  readonly property real uu: layer.u
  readonly property color edge: layer.halo
  spacing: 2.5 * layer.u
  Repeater {
   model: 4
   Rectangle {
    required property int index
    y: 20 * bars.uu - height
    width: 4.5 * bars.uu; height: 20 * bars.uu * (index + 1) / 4; radius: 1
    color: index < bars.lit ? bars.tint : "transparent"
    border.color: index < bars.lit ? bars.edge : "#80ffffff"; border.width: 1
   }
  }
  height: 20 * bars.uu
 }
 component Ring: Item {
  id: ring
  property real frac: 0
  property color tint: layer.ink
  property string big: ""
  property string unit: ""
  width: 80 * layer.u; height: 92 * layer.u
  readonly property real r: 34 * layer.u
  Shape {
   anchors.fill: parent
   preferredRendererType: Shape.GeometryRenderer
   ShapePath { strokeColor: "#66000000"; strokeWidth: 5.5 * layer.u; fillColor: "transparent"; capStyle: ShapePath.RoundCap
    PathAngleArc { centerX: ring.width / 2; centerY: ring.r + 4 * layer.u; radiusX: ring.r; radiusY: ring.r; startAngle: 135; sweepAngle: 270 } }
   ShapePath { strokeColor: "#73ffffff"; strokeWidth: 2.5 * layer.u; fillColor: "transparent"; capStyle: ShapePath.RoundCap
    PathAngleArc { centerX: ring.width / 2; centerY: ring.r + 4 * layer.u; radiusX: ring.r; radiusY: ring.r; startAngle: 135; sweepAngle: 270 } }
   ShapePath { strokeColor: layer.halo; strokeWidth: 7.5 * layer.u; fillColor: "transparent"; capStyle: ShapePath.RoundCap
    PathAngleArc { centerX: ring.width / 2; centerY: ring.r + 4 * layer.u; radiusX: ring.r; radiusY: ring.r; startAngle: 135; sweepAngle: 270 * Math.max(0.001, Math.min(1, ring.frac)) } }
   ShapePath { strokeColor: ring.tint; strokeWidth: 5 * layer.u; fillColor: "transparent"; capStyle: ShapePath.RoundCap
    PathAngleArc { centerX: ring.width / 2; centerY: ring.r + 4 * layer.u; radiusX: ring.r; radiusY: ring.r; startAngle: 135; sweepAngle: 270 * Math.max(0.001, Math.min(1, ring.frac)) } }
  }
  Figure { anchors.horizontalCenter: parent.horizontalCenter; y: ring.r + 4 * layer.u - height / 2; text: ring.big; tint: ring.tint; font.pixelSize: 23 * layer.u }
  Figure { anchors.horizontalCenter: parent.horizontalCenter; y: 2 * ring.r - 4 * layer.u; text: ring.unit; small: true; font.pixelSize: 12 * layer.u; tint: "#d9ffffff" }
 }
 // A vertical ladder: the ticks scroll with the value, the value boxed at the middle.
 component Tape: Item {
  id: tape
  property real val: 0
  property real step: 10
  property string unit: ""
  property bool rightSide: false
  readonly property real uu: layer.u
  readonly property color edge: layer.halo
  width: 92 * layer.u; height: Math.min(360 * layer.u, osd.height * 0.42)
  readonly property real ppu: height / (tape.step * 6)
  readonly property real base: Math.floor(tape.val / tape.step) * tape.step
  Rectangle { x: tape.rightSide ? 0 : tape.width - 1.2 * layer.u; width: 1.2 * layer.u; height: tape.height; color: "#80ffffff" }
  Item {
   anchors.fill: parent
   clip: true
   Repeater {
    model: 13
    Item {
     required property int index
     readonly property real v: tape.base + (index - 6) * tape.step / 2
     readonly property bool major: Math.round(v / tape.step * 2) % 2 === 0
     y: tape.height / 2 - (v - tape.val) * tape.ppu
     x: 0; width: tape.width; height: 1
     Rectangle {
      x: tape.rightSide ? 0 : tape.width - width; y: -1; height: 2 * tape.uu; radius: 1
      width: (parent.major ? 12 : 6) * tape.uu; color: "#e6ffffff"
      border.color: tape.edge; border.width: 0.5
     }
     Figure {
      visible: parent.major && Math.abs(parent.v - tape.val) > tape.step * 0.6
      small: true; text: Math.round(parent.v); tint: "#ccffffff"; font.pixelSize: 12 * tape.uu
      y: -height / 2
      x: tape.rightSide ? 16 * tape.uu : tape.width - 16 * tape.uu - width
     }
    }
   }
  }
  Rectangle {
   id: box
   width: 62 * layer.u; height: 32 * layer.u; radius: 4 * layer.u
   x: tape.rightSide ? 14 * layer.u : tape.width - 14 * layer.u - width
   y: (tape.height - height) / 2
   color: "#73000000"; border.color: layer.ink; border.width: 1.6 * layer.u
   Figure { anchors.centerIn: parent; text: layer.fmt(tape.val, 0); font.pixelSize: 22 * layer.u }
  }
  Figure { anchors.horizontalCenter: box.horizontalCenter; y: box.y + box.height + 2 * layer.u; text: tape.unit; small: true; font.pixelSize: 12 * layer.u; tint: "#d9ffffff" }
 }

 // ---------------------------------------------------------------- the elements
 component Element: Item {
  id: el
  property string name: ""
  property string level: ""
  property bool grey: !layer.hasData(el.name)
  objectName: "osdStyle-" + el.name
  readonly property color tint: el.grey ? layer.dim : layer.levelInk(el.level)
  visible: layer.shownNow(el.name)
  // The drawing goes into «box»; the element is as big as what it draws.
  default property alias content: box.data
  width: box.childrenRect.width
  height: box.childrenRect.height
  onWidthChanged: layer.noteSize(el.name, width, height)
  onHeightChanged: layer.noteSize(el.name, width, height)
  Component.onCompleted: layer.noteSize(el.name, width, height)
  Item { id: box; width: childrenRect.width; height: childrenRect.height }
  property bool moving: false
  property real movingX: 0
  property real movingY: 0
  readonly property var place: layer.placeOf(el.name, el.width, el.height)
  x: moving ? movingX : place[0]
  y: moving ? movingY : place[1]
  // A problem blinks slowly; nothing moves while all is well.
  SequentialAnimation on opacity {
   running: el.visible && el.level !== "" && !osd.editing
   loops: Animation.Infinite
   alwaysRunToEnd: true
   NumberAnimation { to: 0.55; duration: 450; easing.type: Easing.InOutQuad }
   NumberAnimation { to: 1.0; duration: 450; easing.type: Easing.InOutQuad }
  }
  Rectangle { anchors.fill: parent; anchors.margins: -4; radius: 4; visible: osd.editing; color: drag.containsMouse || el.moving ? "#3380c5ff" : "transparent"; border.color: "#5580c5ff"; border.width: 1 }
  MouseArea {
   id: drag
   anchors.fill: parent; anchors.margins: -4
   enabled: osd.editing
   visible: osd.editing  // in flight no hand cursor over the OSD
   hoverEnabled: true
   cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
   property real ox: 0
   property real oy: 0
   onPressed: function(e) { ox = e.x; oy = e.y; el.movingX = el.x; el.movingY = el.y; el.moving = true }
   onPositionChanged: function(e) {
    if (!pressed) return
    var p = mapToItem(layer, e.x, e.y)
    el.movingX = Math.max(0, Math.min(layer.width - el.width, p.x - ox))
    el.movingY = Math.max(0, Math.min(layer.height - el.height, p.y - oy))
   }
   onReleased: {
    osd.positionChanged(el.name, osd.snapPercent(el.movingX, layer.width), osd.snapPercent(el.movingY, layer.height))
    el.moving = false
   }
   onCanceled: el.moving = false
  }
 }

 Element {
  id: battery
  name: "battery"
  level: osd.tileLevel("battery")
  Item {
   visible: layer.kindOf("battery") === "icon"
   width: visible ? batRow.width : 0; height: visible ? batRow.height + batCell.height : 0
   Row {
    id: batRow
    spacing: 8 * layer.u
    Battery { anchors.verticalCenter: parent.verticalCenter; pct: layer.batteryPct; tint: battery.tint }
    Figure { text: isFinite(layer.batteryPct) ? Math.round(layer.batteryPct) + "%" : layer.fmt(layer.volts, 1) + "В"; tint: battery.tint }
   }
   Figure {
    id: batCell
    y: batRow.height
    small: true; tint: battery.level !== "" ? battery.tint : "#e6ffffff"
    text: isFinite(layer.cellVolts) ? layer.fmt(layer.cellVolts, 2) + "В" : (isFinite(layer.batteryPct) && isFinite(layer.volts) ? layer.fmt(layer.volts, 1) + "В" : "")
   }
  }
  Ring {
   visible: layer.kindOf("battery") === "ring"
   width: visible ? 80 * layer.u : 0; height: visible ? 92 * layer.u : 0
   frac: isFinite(layer.batteryPct) ? layer.batteryPct / 100 : 0
   tint: battery.tint
   big: isFinite(layer.batteryPct) ? String(Math.round(layer.batteryPct)) : layer.fmt(layer.volts, 1)
   unit: isFinite(layer.cellVolts) ? layer.fmt(layer.cellVolts, 2) + "В" : (isFinite(layer.batteryPct) ? "%" : "В")
  }
 }
 // The radio link: an antenna and its quality in bars and %.
 Element {
  id: link
  name: "link"
  level: osd.tileLevel("link")
  Row {
   spacing: 7 * layer.u
   Stroke { width: 16 * layer.u; height: 22 * layer.u; tint: link.tint
    d: "M %1 %2 L %1 %3 M %4 %5 Q %1 %6 %7 %5".arg(8 * layer.u).arg(21 * layer.u).arg(7 * layer.u).arg(1.5 * layer.u).arg(4 * layer.u).arg(-2 * layer.u).arg(14.5 * layer.u) }
   Bars { lit: isFinite(layer.lq) ? Math.max(1, Math.ceil(layer.lq / 25)) : 0; tint: link.tint }
   Figure { text: isFinite(layer.lq) ? Math.round(layer.lq) + "%" : "—"; tint: link.tint }
  }
 }
 // The link over IP: bars by the delay, the delay in ms (in «Кільця»: a ring that empties as the delay grows).
 Element {
  id: ipLink
  name: "ipLink"
  level: osd.tileLevel("ipLink")
  Row {
   visible: layer.kindOf("ipLink") === "icon"
   width: visible ? implicitWidth : 0; height: visible ? implicitHeight : 0
   spacing: 7 * layer.u
   Bars { anchors.verticalCenter: parent.verticalCenter; lit: layer.pingBars; tint: ipLink.tint }
   Figure { text: isFinite(layer.pingMs) ? String(Math.round(layer.pingMs)) : "—"; tint: ipLink.tint }
   Figure { anchors.baseline: parent.children[1].baseline; text: "мс"; small: true; tint: ipLink.tint }
  }
  Ring {
   visible: layer.kindOf("ipLink") === "ring"
   width: visible ? 80 * layer.u : 0; height: visible ? 92 * layer.u : 0
   frac: isFinite(layer.pingMs) ? 1 - Math.min(400, layer.pingMs) / 400 : 0
   tint: ipLink.tint; big: isFinite(layer.pingMs) ? String(Math.round(layer.pingMs)) : "—"; unit: "мс"
  }
 }
 // The controls over IP: a stick and how fresh the last control frame on the camera is.
 Element {
  id: ipControl
  name: "ipControl"
  level: !layer.control.answering || layer.control.state === "failsafe" ? "bad" : osd.tileLevel("ipControl")
  Row {
   spacing: 7 * layer.u
   Stroke { width: 20 * layer.u; height: 22 * layer.u; tint: ipControl.tint
    d: "M %1 %2 L %1 %3 M %4 %5 L %6 %5 M %1 %3 m -4 0 a 4 4 0 1 0 8 0 a 4 4 0 1 0 -8 0".arg(10 * layer.u).arg(18 * layer.u).arg(7 * layer.u).arg(2 * layer.u).arg(20 * layer.u).arg(18 * layer.u) }
   Figure {
    tint: ipControl.tint
    text: !layer.control.answering ? "—" : (layer.control.state === "failsafe" ? "!" : (layer.control.ageMs === null || layer.control.ageMs === undefined ? "—" : String(Math.round(Number(layer.control.ageMs)))))
   }
   Figure { anchors.baseline: parent.children[1].baseline; text: "мс"; small: true; tint: ipControl.tint; visible: layer.control.answering === true && layer.control.state !== "failsafe" }
  }
 }
 // «Скільки ще летіти»: an hourglass and the time (in «Кільця»: a ring that closes as the time runs out).
 Element {
  id: timeLeft
  name: "timeLeft"
  level: osd.tileLevel("timeLeft")
  Row {
   visible: layer.kindOf("timeLeft") === "icon"
   width: visible ? implicitWidth : 0; height: visible ? implicitHeight : 0
   spacing: 7 * layer.u
   Stroke { anchors.verticalCenter: parent.verticalCenter; width: 16 * layer.u; height: 22 * layer.u; tint: timeLeft.tint
    d: "M %1 %2 L %3 %2 M %1 %4 L %3 %4 M %5 %2 L %6 %7 L %5 %4 M %6 %2 L %5 %7 L %6 %4".arg(1 * layer.u).arg(1.5 * layer.u).arg(15 * layer.u).arg(20.5 * layer.u).arg(3 * layer.u).arg(13 * layer.u).arg(11 * layer.u) }
   Figure { text: layer.flt.available === true ? (layer.flt.rough ? "≈" : "") + layer.flt.text : "—"; tint: timeLeft.tint }
  }
  Ring {
   visible: layer.kindOf("timeLeft") === "ring"
   width: visible ? 80 * layer.u : 0; height: visible ? 92 * layer.u : 0
   frac: isFinite(layer.leftS) && layer.leftMax > 0 ? layer.leftS / layer.leftMax : 0
   tint: timeLeft.tint; big: layer.flt.available === true ? String(layer.flt.text) : "—"; unit: "летіти"
  }
 }
 // Satellites: grey without a fix.
 Element {
  id: gps
  name: "gps"
  grey: !layer.hasData("gps") || !layer.gpsFix
  Row {
   spacing: 6 * layer.u
   Stroke { anchors.verticalCenter: parent.verticalCenter; width: 26 * layer.u; height: 20 * layer.u; tint: gps.tint; w: 1.8 * layer.u
    d: "M %1 %2 L %3 %4 L %5 %6 L %7 %8 Z M %9 %10 L %11 %12 M %13 %14 L %15 %16".arg(10 * layer.u).arg(10 * layer.u).arg(13 * layer.u).arg(7 * layer.u).arg(16 * layer.u).arg(10 * layer.u).arg(13 * layer.u).arg(13 * layer.u)
       .arg(2 * layer.u).arg(18 * layer.u).arg(9 * layer.u).arg(11 * layer.u).arg(17 * layer.u).arg(9 * layer.u).arg(24 * layer.u).arg(2 * layer.u) }
   Figure { text: isFinite(layer.sats) ? String(Math.round(layer.sats)) : "—"; tint: gps.tint }
  }
 }
 Element {
  id: altitude
  name: "altitude"
  Row {
   visible: layer.kindOf("altitude") === "icon"
   width: visible ? implicitWidth : 0; height: visible ? implicitHeight : 0
   spacing: 6 * layer.u
   Stroke { anchors.verticalCenter: parent.verticalCenter; width: 16 * layer.u; height: 22 * layer.u; tint: altitude.tint
    d: "M %1 %2 L %1 %3 M %4 %5 L %1 %3 L %6 %5 M %7 %8 L %9 %8".arg(8 * layer.u).arg(18 * layer.u).arg(2 * layer.u).arg(3 * layer.u).arg(7 * layer.u).arg(13 * layer.u).arg(1 * layer.u).arg(21 * layer.u).arg(15 * layer.u) }
   Figure { text: layer.fmt(layer.altitude, 0); tint: altitude.tint; font.pixelSize: 29 * layer.u }
   Figure { anchors.baseline: parent.children[1].baseline; text: "м"; small: true; tint: altitude.tint }
  }
  Tape { visible: layer.kindOf("altitude") === "tape"; width: visible ? 92 * layer.u : 0; height: visible ? Math.min(360 * layer.u, osd.height * 0.42) : 0
         val: isFinite(layer.altitude) ? layer.altitude : 0; step: 20; unit: "м"; rightSide: true }
 }
 Element {
  id: speed
  name: "speed"
  Row {
   visible: layer.kindOf("speed") === "icon"
   width: visible ? implicitWidth : 0; height: visible ? implicitHeight : 0
   spacing: 6 * layer.u
   Item {
    anchors.verticalCenter: parent.verticalCenter
    width: 22 * layer.u; height: 22 * layer.u
    Stroke { anchors.fill: parent; tint: speed.tint
     d: "M %1 %2 A %3 %3 0 1 1 %4 %2".arg(3 * layer.u).arg(17 * layer.u).arg(9 * layer.u).arg(19 * layer.u) }
    // The needle moves with the speed (0…150 km/h).
    Rectangle { x: 11 * layer.u - width / 2; y: 13 * layer.u - height; width: 2.2 * layer.u; height: 8 * layer.u; radius: 1; color: speed.tint
     border.color: layer.halo; border.width: 0.6
     transformOrigin: Item.Bottom; rotation: -110 + 220 * Math.min(1, Math.max(0, isFinite(layer.speed) ? layer.speed / 150 : 0)) }
   }
   Figure { text: layer.fmt(layer.speed, 0); tint: speed.tint; font.pixelSize: 29 * layer.u }
   Figure { anchors.baseline: parent.children[1].baseline; text: "км/год"; small: true; tint: speed.tint }
  }
  Tape { visible: layer.kindOf("speed") === "tape"; width: visible ? 92 * layer.u : 0; height: visible ? Math.min(360 * layer.u, osd.height * 0.42) : 0
         val: isFinite(layer.speed) ? layer.speed : 0; step: 10; unit: "км/год"; rightSide: false }
 }
 // The heading as a small turning compass (only when the compass tape is off).
 Element {
  id: heading
  name: "heading"
  Row {
   spacing: 6 * layer.u
   Item {
    anchors.verticalCenter: parent.verticalCenter
    width: 22 * layer.u; height: 22 * layer.u
    Rectangle { anchors.fill: parent; radius: width / 2; color: "transparent"; border.color: layer.halo; border.width: 3.5 * layer.u }
    Rectangle { anchors.fill: parent; anchors.margins: 1; radius: width / 2; color: "transparent"; border.color: heading.tint; border.width: 1.6 * layer.u }
    Solid { anchors.fill: parent; tint: layer.red; rotation: isFinite(layer.heading) ? -layer.heading : 0
     d: "M %1 %2 L %3 %4 L %5 %4 Z".arg(11 * layer.u).arg(3 * layer.u).arg(8 * layer.u).arg(11 * layer.u).arg(14 * layer.u) }
   }
   Figure { text: isFinite(layer.heading) ? Math.round(layer.heading) % 360 + "°" : "—"; tint: heading.tint }
  }
 }
 // Home: a house, an arrow turning towards it from the nose, the distance (in «Кільця»: inside a small compass rose).
 Element {
  id: home
  name: "homeDistance"
  readonly property string dist: !isFinite(layer.homeM) ? "—" : (layer.homeM < 1000 ? Math.round(layer.homeM) + "м" : layer.fmt(layer.homeM / 1000, layer.homeM < 10000 ? 1 : 0) + "км")
  Row {
   visible: layer.kindOf("homeDistance") === "icon"
   width: visible ? implicitWidth : 0; height: visible ? implicitHeight : 0
   spacing: 8 * layer.u
   Stroke { anchors.verticalCenter: parent.verticalCenter; width: 16 * layer.u; height: 16 * layer.u; tint: home.tint; w: 1.8 * layer.u
    d: "M %1 %2 L %3 %1 L %4 %2 M %5 %6 L %5 %4 L %7 %4 L %7 %6".arg(1 * layer.u).arg(7 * layer.u).arg(8 * layer.u).arg(15 * layer.u).arg(3 * layer.u).arg(6 * layer.u).arg(13 * layer.u) }
   Solid {
    anchors.verticalCenter: parent.verticalCenter
    visible: isFinite(layer.homeRel)
    width: 30 * layer.u; height: 30 * layer.u; tint: home.tint
    rotation: isFinite(layer.homeRel) ? layer.homeRel : 0
    d: "M %1 %2 L %3 %4 L %1 %5 L %6 %4 Z".arg(15 * layer.u).arg(2 * layer.u).arg(25 * layer.u).arg(27 * layer.u).arg(21 * layer.u).arg(5 * layer.u)
   }
   Figure { text: home.dist; tint: home.tint; font.pixelSize: 29 * layer.u }
  }
  Row {
   visible: layer.kindOf("homeDistance") === "rose"
   width: visible ? implicitWidth : 0; height: visible ? implicitHeight : 0
   spacing: 8 * layer.u
   Figure { anchors.verticalCenter: parent.verticalCenter; text: home.dist; tint: home.tint }
   Item {
    width: 84 * layer.u; height: 84 * layer.u
    Rectangle { anchors.fill: parent; anchors.margins: 4 * layer.u; radius: width / 2; color: "#33000000"; border.color: "#80ffffff"; border.width: 1.4 * layer.u }
    // North on the rose turns with the drone; the arrow points home from the nose (up = ahead).
    Figure { small: true; text: "ПН"; font.pixelSize: 11 * layer.u; tint: "#d9ffffff"
     x: parent.width / 2 - width / 2 + Math.sin(-(isFinite(layer.heading) ? layer.heading : 0) * Math.PI / 180) * 30 * layer.u
     y: parent.height / 2 - height / 2 - Math.cos(-(isFinite(layer.heading) ? layer.heading : 0) * Math.PI / 180) * 30 * layer.u }
    Solid {
     anchors.centerIn: parent
     visible: isFinite(layer.homeRel)
     width: 40 * layer.u; height: 40 * layer.u; tint: home.tint
     rotation: isFinite(layer.homeRel) ? layer.homeRel : 0
     d: "M %1 %2 L %3 %4 L %1 %5 L %6 %4 Z".arg(20 * layer.u).arg(3 * layer.u).arg(33 * layer.u).arg(36 * layer.u).arg(28 * layer.u).arg(7 * layer.u)
    }
   }
  }
 }
 // The Starlink dish: its delay; red while it updates or reboots (take-off ban).
 Element {
  id: starlink
  name: "starlink"
  level: (osd.starlinkSafety || {}).blocked === true ? "bad" : ""
  Row {
   spacing: 6 * layer.u
   Stroke { anchors.verticalCenter: parent.verticalCenter; width: 22 * layer.u; height: 22 * layer.u; tint: starlink.tint
    d: "M %1 %2 L %3 %4 M %5 %6 Q %7 %7 %8 %9 M %10 %11 L %12 %13".arg(4 * layer.u).arg(15 * layer.u).arg(17 * layer.u).arg(2 * layer.u)
       .arg(3 * layer.u).arg(4 * layer.u).arg(8 * layer.u).arg(18 * layer.u).arg(19 * layer.u).arg(11 * layer.u).arg(11 * layer.u).arg(11 * layer.u).arg(21 * layer.u) }
   Figure { text: (osd.starlinkSafety || {}).blocked === true ? "!" : (isFinite(Number(layer.sl.latencyMs)) && layer.sl.latencyMs !== null ? String(Math.round(Number(layer.sl.latencyMs))) : "—"); tint: starlink.tint }
   Figure { anchors.baseline: parent.children[1].baseline; text: "мс"; small: true; tint: starlink.tint; visible: (osd.starlinkSafety || {}).blocked !== true }
  }
 }
}
