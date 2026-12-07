import QtQuick
import QtQuick.Controls
import QtCore
import QtLocation
import QtPositioning

// Satellite map (Esri World Imagery) for a flight window. Mouse wheel zooms, dragging pans.
// Tiles are kept on this PC, so places already seen open without the internet.
// The drone is drawn from its flight controller's GPS: an arrow along its heading, the trail it
// flew (kept by the station: flightTrack) and its home point (can be hidden). Without a fresh position
// the arrow stays where the drone was last seen, grey, with the seconds since. "Follow" keeps it in the middle (dragging the map turns
// following off); "Course up" turns the map so the drone flies up the screen.
Item {
 id: root
 clip: true
 property var telemetry: (typeof telemetryRuntime !== "undefined" && telemetryRuntime) ? telemetryRuntime.fields : ({})
 // The drone's position: the flight controller's GPS first; the Starlink dish's own position when
 // there is no GPS (Starlink stopped giving it in May 2026; it shows up by itself if it comes back).
 readonly property bool fcHasDrone: telemetry.connected === true && isFinite(Number(telemetry.latitude)) && isFinite(Number(telemetry.longitude))
                                    && telemetry.latitude !== null && telemetry.longitude !== null
                                    // a stale position is the last known one: grey, where the trail ends
                                    && (telemetry.freshness || {}).latitude !== false && (telemetry.freshness || {}).longitude !== false
 readonly property var starlinkPosition: (typeof starlinkDish !== "undefined" && starlinkDish) ? starlinkDish.position : ({})
 readonly property bool trackKnown: typeof flightTrack !== "undefined" && flightTrack !== null
 // The last known position (the link, the telemetry or the GPS lost): kept until the flight screen is left.
 readonly property bool lastKnown: !fcHasDrone && trackKnown && flightTrack.hasPosition
 readonly property bool fromStarlink: !fcHasDrone && !lastKnown && starlinkPosition.lat !== undefined
 readonly property bool hasDrone: fcHasDrone || lastKnown || fromStarlink
 readonly property var drone: fcHasDrone ? QtPositioning.coordinate(Number(telemetry.latitude), Number(telemetry.longitude))
                            : (lastKnown ? QtPositioning.coordinate(flightTrack.latitude, flightTrack.longitude)
                            : (fromStarlink ? QtPositioning.coordinate(starlinkPosition.lat, starlinkPosition.lon) : QtPositioning.coordinate()))
 readonly property int lostSeconds: lastKnown ? Math.max(1, flightTrack.lostSeconds) : 0
 readonly property bool telemetryHome: isFinite(Number(telemetry.homeLatitude)) && telemetry.homeLatitude !== null && telemetry.homeLatitude !== undefined
 readonly property bool hasHome: telemetryHome || (trackKnown && flightTrack.hasHome)
 readonly property var home: telemetryHome ? QtPositioning.coordinate(Number(telemetry.homeLatitude), Number(telemetry.homeLongitude))
                           : (hasHome ? QtPositioning.coordinate(flightTrack.homeLatitude, flightTrack.homeLongitude) : QtPositioning.coordinate())
 // Without the flight controller's heading: the dish's azimuth less its angle to the nose, once known.
 readonly property real dishHeading: (typeof starlinkDish !== "undefined" && starlinkDish && starlinkDish.droneHeading !== undefined) ? starlinkDish.droneHeading : -1
 readonly property bool fcHeading: fcHasDrone && isFinite(Number(telemetry.heading)) && telemetry.heading !== null
 // The flight controller's heading only once it matches the GPS direction of travel (a drone without a
 // compass may report a wrong one); else the dish's; the flight controller's unchecked one is the last resort.
 readonly property int fcTrusted: trackKnown && flightTrack.fcHeadingTrusted !== undefined ? flightTrack.fcHeadingTrusted : -1
 readonly property real heading: fcHeading && fcTrusted === 1 ? Number(telemetry.heading)
                                : (dishHeading >= 0 ? dishHeading
                                : (fcHeading ? Number(telemetry.heading) : (lastKnown ? flightTrack.heading : 0)))
 // The trail always reaches the arrow: the station's points (one line, added to point by point: rebuilding
 // thousands of points on every telemetry sample froze the station), then a short piece to the drone now.
 property int drawnCount: 0
 property int drawnRevision: -1
 function syncTrail() {
  if (!trackKnown) return
  var n = flightTrack.count
  if (flightTrack.revision !== drawnRevision || n < drawnCount) {
   var all = flightTrack.pointsFrom(0), path = []
   for (var i = 0; i < all.length; i++) path.push(QtPositioning.coordinate(all[i].lat, all[i].lon))
   trailLine.path = path
   drawnRevision = flightTrack.revision
   drawnCount = all.length
   return
  }
  if (n === drawnCount) return
  var add = flightTrack.pointsFrom(drawnCount)
  for (var j = 0; j < add.length; j++) trailLine.addCoordinate(QtPositioning.coordinate(add[j].lat, add[j].lon))
  drawnCount += add.length
 }
 Connections { target: root.trackKnown ? flightTrack : null; function onTrailChanged() { root.syncTrail() } }
 Component.onCompleted: syncTrail()
 readonly property var tailPath: {
  if (!fcHasDrone || drawnCount === 0) return []
  var last = trailLine.coordinateAt(drawnCount - 1)
  return [last, drone]
 }
 // A click on coordinates copies them: MGRS as written (left), latitude, longitude (right).
 property string copiedText: ""
 function copy(text) { if (!marksAvailable || text === "") return; mapMarks.copyText(text); copiedText = text; copiedTimer.restart() }
 Timer { id: copiedTimer; interval: 1600; onTriggered: root.copiedText = "" }
 // Every time the map opens it follows the drone; panning by hand turns that off until pressed again.
 property bool follow: true
 readonly property bool marksAvailable: typeof mapMarks !== "undefined" && mapMarks !== null
 property bool marksOpen: false
 // The buttons on the left show only under the mouse (set by the window; the points panel keeps them).
 property bool controlsShown: true
 // For checks: where the map looks and how it is turned.
 readonly property real centerLatitude: view.map.center.latitude
 readonly property real centerLongitude: view.map.center.longitude
 readonly property real mapBearing: view.map.bearing
 readonly property int trailLength: drawnCount + (tailPath.length > 0 ? 1 : 0)
 readonly property real zoom: view.map.zoomLevel
 function panTo(lat, lon) { view.map.center = QtPositioning.coordinate(lat, lon) }
 // A typed point (or one picked in the list): the map goes there close enough to see the ground,
 // and the station loads the area around it first, so it is not black.
 function showPoint(lat, lon) {
  follow = false
  if (view.map.zoomLevel < 15) view.map.zoomLevel = 15
  view.map.center = QtPositioning.coordinate(lat, lon)
  if (typeof mapTiles !== "undefined" && mapTiles) mapTiles.prefetchAround(lat, lon)
 }
 function showLastMark() { var m = mapMarks.marks; if (m.length) showPoint(m[m.length - 1].lat, m[m.length - 1].lon) }
 // A point the pilot put on the map goes into the flight log (its name and MGRS; not the drone's place).
 function logLastMark() {
  var m = mapMarks.marks
  if (m.length && typeof blackBox !== "undefined" && blackBox) blackBox.note("Точка на карті: " + m[m.length - 1].name + " · " + m[m.length - 1].mgrs)
 }
 // When the drone's position first comes, the map goes to it even if it was moved before.
 onHasDroneChanged: if (hasDrone) { follow = true; Qt.callLater(centreOnDrone) }

 Settings {
  id: saved
  // Its own small file: the station's other settings are not touched.
  location: StandardPaths.writableLocation(StandardPaths.AppLocalDataLocation) + "/flight-map.ini"
  category: "flightMap"
  property real lat: 48.5
  property real lon: 31.2
  property real zoom: 6
  property bool courseUp: false
  property bool showHome: true
 }

 Plugin {
  id: satellite
  name: "osm"
  // The station's own map server on this PC keeps every tile it once loaded and fills the area
  // around the drone ahead of time; without it the map asks Esri directly.
  PluginParameter { name: "osm.mapping.custom.host"; value: typeof mapTiles !== "undefined" && mapTiles ? mapTiles.url : "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/%z/%y/%x" }
  PluginParameter { name: "osm.mapping.providersrepository.disabled"; value: true }
  // A real folder path from the station (a file:// URL turned into a path breaks on Windows: "/C:/...").
  PluginParameter { name: "osm.mapping.cache.directory"; value: typeof mapTilesDir !== "undefined" ? mapTilesDir : StandardPaths.writableLocation(StandardPaths.AppLocalDataLocation).toString().replace("file://", "") + "/map-tiles" }
  PluginParameter { name: "osm.useragent"; value: "FPV-Uhyliant-ground-station" }
 }

 // Once a second the map follows the drone (the trail itself is kept by the station).
 Timer {
  interval: 1000
  repeat: true
  running: root.hasDrone && root.follow
  triggeredOnStart: true
  onTriggered: root.centreOnDrone()
 }

 // Never see-through: while tiles load (or swapped over the video) the map is dark, not the video.
 Rectangle { anchors.fill: parent; color: "#0b1420" }

 // The map itself, without Qt's MapView: that one keeps sliding after the mouse is let go (a flick
 // throws the map several times the drag) and tilts it on a two-finger move. Here the place under
 // the pointer stays under it while dragging, and the map stops where it is let go.
 Item {
  id: view
  objectName: "flightMapView"
  anchors.fill: parent
  property alias map: map
  Component.onDestruction: { saved.lat = map.center.latitude; saved.lon = map.center.longitude; saved.zoom = map.zoomLevel }
  Map {
   id: map
   anchors.fill: parent
   plugin: satellite
   activeMapType: supportedMapTypes.length > 0 ? supportedMapTypes[supportedMapTypes.length - 1] : null
   center: QtPositioning.coordinate(saved.lat, saved.lon)
   zoomLevel: saved.zoom
   bearing: saved.courseUp && root.hasDrone ? root.heading : 0
   copyrightsVisible: false
   DragHandler {
    id: panHandler
    objectName: "flightMapPan"
    target: null
    acceptedButtons: Qt.LeftButton
    dragThreshold: 2
    property point last
    onActiveChanged: if (active) last = centroid.pressPosition
    onCentroidChanged: {
     if (!active) return
     var p = centroid.position
     map.pan(last.x - p.x, last.y - p.y)
     last = p
    }
   }
   PinchHandler {
    // Two fingers on a touch screen: zoom around the fingers (no tilt, no turn).
    target: null
    rotationAxis.enabled: false
    property real startZoom
    onActiveChanged: if (active) startZoom = map.zoomLevel
    onActiveScaleChanged: map.zoomLevel = Math.max(map.minimumZoomLevel, Math.min(map.maximumZoomLevel, startZoom + Math.log2(activeScale)))
   }
  }

  MapPolyline {
   id: trailLine
   objectName: "flightMapTrail"
   parent: view.map
   line.width: 3
   line.color: "#ccffb84d"
  }
  MapPolyline { // from the last kept point to where the drone is now
   parent: view.map
   line.width: 3
   line.color: "#ccffb84d"
   path: root.tailPath
  }
  MapItemView {
   parent: view.map
   model: root.marksAvailable ? mapMarks.marks : []
   delegate: MapQuickItem {
    required property var modelData
    coordinate: QtPositioning.coordinate(modelData.lat, modelData.lon)
    anchorPoint.x: pin.width / 2
    anchorPoint.y: pin.height
    sourceItem: Item {
     id: pin
     width: Math.max(24, label.implicitWidth + 10); height: 34
     Rectangle {
      anchors.horizontalCenter: parent.horizontalCenter
      width: parent.width; height: 22; radius: 6
      color: "#e6ff6678"; border.color: "white"; border.width: 1.5
      Text { id: label; anchors.centerIn: parent; text: modelData.name; color: "white"; font.bold: true; font.pixelSize: 12 }
     }
     Rectangle { anchors.horizontalCenter: parent.horizontalCenter; y: 22; width: 2; height: 12; color: "white" }
    }
   }
  }
  MapQuickItem {
   objectName: "flightMapHome"
   parent: view.map
   visible: root.hasHome && saved.showHome
   coordinate: root.home
   anchorPoint.x: homeMark.width / 2
   anchorPoint.y: homeMark.height / 2
   sourceItem: Rectangle {
    id: homeMark
    width: 22; height: 22; radius: 11
    color: "#e627d59a"; border.color: "white"; border.width: 2
    Text { anchors.centerIn: parent; text: "H"; color: "#06130d"; font.bold: true; font.pixelSize: 12 }
   }
  }
  MapQuickItem {
   objectName: "flightMapDrone"
   parent: view.map
   visible: root.hasDrone
   coordinate: root.drone
   // The drone's point is the notch between the arrow's tail wings (owner, 2.0.45: the trail comes out from
   // between the tail), so the trail never runs under the arrow; the ring has it in its centre.
   anchorPoint.x: arrow.width / 2
   anchorPoint.y: arrow.pivotY
   sourceItem: Canvas {
    id: arrow
    property bool round: root.fromStarlink && root.dishHeading < 0
    property bool lost: root.lastKnown
    readonly property real pivotY: round ? 15 : 21
    onRoundChanged: requestPaint()
    onLostChanged: requestPaint()
    width: 30; height: 30
    // Turned along the heading round that point, against the map's own turn.
    transform: Rotation { origin.x: 15; origin.y: arrow.pivotY; angle: root.heading - view.map.bearing }
    onPaint: {
     var ctx = getContext("2d")
     ctx.reset()
     ctx.beginPath()
     // From Starlink there is no heading: a ring instead of an arrow.
     if (round) ctx.arc(15, 15, 10, 0, Math.PI * 2)
     else { ctx.moveTo(15, 2); ctx.lineTo(27, 27); ctx.lineTo(15, 21); ctx.lineTo(3, 27); ctx.closePath() }
     ctx.fillStyle = lost ? "#9aa4ae" : "#ffb84d"; ctx.fill()
     ctx.lineWidth = 2; ctx.strokeStyle = "#0b1420"; ctx.stroke()
    }
   }
  }
  MapQuickItem { // the seconds since the drone was last seen, beside the grey arrow
   objectName: "flightMapLostSeconds"
   parent: view.map
   visible: root.lastKnown
   coordinate: root.drone
   anchorPoint.x: -18
   anchorPoint.y: lostText.implicitHeight / 2 + 2
   sourceItem: Rectangle {
    width: lostText.implicitWidth + 8; height: lostText.implicitHeight + 4; radius: 4
    color: "#cc0b1420"
    Text { id: lostText; anchors.centerIn: parent; text: root.lostSeconds + " с"; color: "#d5dde5"; font.pixelSize: 11; font.bold: true }
   }
  }
 }

 // Zoom with the mouse wheel or the laptop touchpad while the pointer is over the map: the place
 // under the pointer stays where it is; while following, the map zooms around the drone.
 // (Qt's own map takes only a mouse wheel on Windows, not a touchpad.)
 Item {
  objectName: "flightMapWheel"
  anchors.fill: parent
  z: 1
  TapHandler {
   // A right click on a flag opens its menu (copy, delete); elsewhere it marks the place:
   // the station names it and shows its MGRS. The flag is checked first, so it always wins.
   objectName: "flightMapRightClick"
   acceptedButtons: Qt.RightButton
   enabled: root.marksAvailable
   onTapped: function(eventPoint) {
    if (root.openMarkMenuAt(eventPoint.position)) return
    var c = view.map.toCoordinate(eventPoint.position, false)
    if (c.isValid && mapMarks.addAt(c.latitude, c.longitude)) root.logLastMark()
   }
  }
  TapHandler {
   // A left click on a flag opens the same menu; on the map itself it does nothing (dragging pans).
   acceptedButtons: Qt.LeftButton
   enabled: root.marksAvailable
   onTapped: function(eventPoint) { root.openMarkMenuAt(eventPoint.position) }
  }
  WheelHandler {
   acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
   target: null
   onWheel: function(event) {
    var steps = event.angleDelta.y !== 0 ? event.angleDelta.y / 120 : event.pixelDelta.y / 60
    if (steps === 0) return
    root.zoomAt(steps, point.position)
    event.accepted = true
   }
  }
 }
 // The flag under a point of the map (its label and its pole, as drawn), the closest when they overlap; -1 if none.
 function markAt(position) {
  if (!marksAvailable) return -1
  var m = mapMarks.marks, best = -1, bestDistance = 1e9
  for (var i = 0; i < m.length; i++) {
   var p = view.map.fromCoordinate(QtPositioning.coordinate(m[i].lat, m[i].lon), false)
   if (!isFinite(p.x) || !isFinite(p.y)) continue
   var half = Math.max(12, String(m[i].name).length * 4 + 5) + 4
   var dx = position.x - p.x, dy = position.y - p.y
   if (Math.abs(dx) > half || dy < -38 || dy > 4) continue
   var d = dx * dx + (dy + 17) * (dy + 17)
   if (d < bestDistance) { bestDistance = d; best = i }
  }
  return best
 }
 // For checks: where a flag's label is drawn on the screen.
 function markPoint(index) {
  var m = mapMarks.marks[index]
  var p = view.map.fromCoordinate(QtPositioning.coordinate(m.lat, m.lon), false)
  return Qt.point(p.x, p.y - 23)
 }
 function openMarkMenuAt(position) {
  var i = markAt(position)
  if (i < 0) return false
  markMenu.mark = mapMarks.marks[i]
  markMenu.popup(root, position.x, position.y)
  return true
 }
 function zoomAt(steps, position) {
  var map = view.map
  var level = Math.max(map.minimumZoomLevel, Math.min(map.maximumZoomLevel, map.zoomLevel + steps))
  if (root.follow && root.hasDrone) {
   map.zoomLevel = level
   centreOnDrone()
   return
  }
  var under = map.toCoordinate(position, false)
  map.zoomLevel = level
  if (under.isValid) { centring = true; map.alignCoordinateToPoint(under, position); centring = false }
 }

 // Panning by hand turns following off; the pilot turns it back on with the button.
 // A move of the centre that the station did not make and that is not a zoom is the pilot's pan.
 property bool centring: false
 property real zoomedAt: 0
 function centreOnDrone() {
  centring = true
  // From a country-wide view straight to where the drone is: streets and fields.
  if (view.map.zoomLevel < 13) view.map.zoomLevel = 16
  view.map.center = root.drone
  centring = false
 }
 Connections {
  target: view.map
  function onZoomLevelChanged() { root.zoomedAt = Date.now(); viewSettled.restart() }
  function onCenterChanged() { if (!root.centring && root.follow) Qt.callLater(root.checkPan); viewSettled.restart() }
  function onWidthChanged() { viewSettled.restart() }
  function onHeightChanged() { viewSettled.restart() }
 }
 // Once the view stops moving: the station fetches what the window shows, and one level closer.
 Timer {
  id: viewSettled
  interval: 600
  onTriggered: {
   if (typeof mapTiles === "undefined" || !mapTiles) return
   var box = view.map.visibleRegion.boundingGeoRectangle()
   if (!box.isValid) return
   mapTiles.prefetchView(box.topLeft.latitude, box.topLeft.longitude, box.bottomRight.latitude, box.bottomRight.longitude, view.map.zoomLevel)
  }
 }
 function checkPan() { if (Date.now() - zoomedAt > 300) root.follow = false }

 Column {
  z: 2
  visible: root.controlsShown || root.marksOpen
  anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 6
  anchors.topMargin: 28  // below the window's own handle strip
  spacing: 4
  component MapButton: Button {
   property bool on: false
   width: 34; height: 30; padding: 0
   font.pixelSize: 14
   background: Rectangle { radius: 6; color: parent.on ? "#e01d3a2f" : (parent.hovered ? "#e040566e" : "#cc132235"); border.color: parent.on ? "#27d59a" : "#5f7f9e" }
   contentItem: Text { text: parent.text; font: parent.font; color: "#f4f7fb"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
  }
  MapButton {
   objectName: "flightMapFollow"
   text: "⌖"
   on: root.follow
   enabled: root.hasDrone
   opacity: enabled ? 1 : 0.5
   onClicked: { root.follow = !root.follow; if (root.follow) root.centreOnDrone() }
   HoverHint { text: root.follow ? "Карта стежить за дроном. Перетягніть карту, щоб роздивитися інше місце." : "Стежити за дроном"; delay: 500 }
  }
  MapButton {
   objectName: "flightMapCourseUp"
   text: saved.courseUp ? "↑" : "N"
   on: saved.courseUp
   onClicked: saved.courseUp = !saved.courseUp
   HoverHint { text: saved.courseUp ? "Карта повертається за курсом дрона. Натисніть — північ угорі." : "Північ угорі. Натисніть — карта за курсом дрона."; delay: 500 }
  }
  MapButton {
   objectName: "flightMapShowHome"
   text: "H"
   on: saved.showHome
   onClicked: saved.showHome = !saved.showHome
   HoverHint { text: saved.showHome ? "Точку дому показано. Натисніть — сховати." : "Точку дому сховано. Натисніть — показати."; delay: 500 }
  }
  MapButton {
   objectName: "flightMapZoomIn"
   text: "+"
   onClicked: root.zoomAt(1, Qt.point(view.width / 2, view.height / 2))
   HoverHint { text: "Ближче (або колесо миші над картою)"; delay: 500 }
  }
  MapButton {
   objectName: "flightMapZoomOut"
   text: "−"
   onClicked: root.zoomAt(-1, Qt.point(view.width / 2, view.height / 2))
   HoverHint { text: "Далі (або колесо миші над картою)"; delay: 500 }
  }
  MapButton {
   objectName: "flightMapMarks"
   visible: root.marksAvailable
   text: "⚑"
   on: root.marksOpen
   onClicked: root.marksOpen = !root.marksOpen
   HoverHint { text: "Точки на карті: додати за координатами MGRS або правим кліком по карті. Видалити — правий клік по прапорцю або ✕ у списку."; delay: 500 }
  }
 }

 Rectangle {
  objectName: "flightMapAhead"
  visible: typeof mapTiles !== "undefined" && mapTiles && mapTiles.downloading
  anchors.horizontalCenter: parent.horizontalCenter
  anchors.bottom: parent.bottom; anchors.bottomMargin: 18
  width: aheadText.implicitWidth + 16; height: aheadText.implicitHeight + 8; radius: 6
  color: "#cc0b1420"
  Text { id: aheadText; anchors.centerIn: parent; text: parent.visible ? mapTiles.text : ""; color: "#dddddd"; font.pixelSize: 11 }
 }

 Rectangle {
  objectName: "flightMapNoDrone"
  visible: !root.hasDrone && !(typeof mapTiles !== "undefined" && mapTiles && mapTiles.downloading)
  anchors.horizontalCenter: parent.horizontalCenter
  anchors.bottom: parent.bottom; anchors.bottomMargin: 18
  width: noDrone.implicitWidth + 16; height: noDrone.implicitHeight + 8; radius: 6
  color: "#cc0b1420"
  Text { id: noDrone; anchors.centerIn: parent; text: "Чекаю координати від польотника"; color: "#dddddd"; font.pixelSize: 11 }
 }
 Rectangle {
  objectName: "flightMapFromStarlink"
  visible: root.fromStarlink
  anchors.horizontalCenter: parent.horizontalCenter
  anchors.top: parent.top; anchors.topMargin: 28
  width: fromStarlinkText.implicitWidth + 16; height: fromStarlinkText.implicitHeight + 8; radius: 6
  color: "#cc0b1420"
  Text { id: fromStarlinkText; anchors.centerIn: parent; text: "Позиція з антени Starlink (GPS польотника немає)"; color: "#ffb84d"; font.pixelSize: 11 }
 }

 Rectangle {
  objectName: "flightMapMarksPanel"
  visible: root.marksOpen && root.marksAvailable
  z: 3
  anchors.left: parent.left; anchors.leftMargin: 46
  anchors.top: parent.top; anchors.topMargin: 28
  width: Math.min(300, parent.width - 56)
  height: Math.min(parent.height - 40, marksColumn.implicitHeight + 16)
  radius: 8
  color: "#ee0b1420"; border.color: "#5f7f9e"
  Column {
   id: marksColumn
   anchors.fill: parent; anchors.margins: 8
   spacing: 6
   Row {
    spacing: 6
    TextField {
     id: mgrsField
     objectName: "flightMapMgrsField"
     width: marksColumn.width - addButton.width - 6
     placeholderText: "MGRS, напр. 36U UA 24182 91607"
     font.pixelSize: 12
     onAccepted: if (mapMarks.addMgrs(text, "")) { text = ""; root.showLastMark(); root.logLastMark() }
    }
    Button { id: addButton; objectName: "flightMapMgrsAdd"; text: "＋"; width: 34; onClicked: if (mapMarks.addMgrs(mgrsField.text, "")) { mgrsField.text = ""; root.showLastMark(); root.logLastMark() } }
   }
   Text { id: marksMessage; visible: root.marksAvailable && mapMarks.message !== ""; text: root.marksAvailable ? mapMarks.message : ""; color: "#b7c8da"; font.pixelSize: 11; wrapMode: Text.Wrap; width: marksColumn.width }
   // The list scrolls; «Прибрати всі» under it is always in sight.
   Flickable {
    id: marksList
    width: marksColumn.width
    height: Math.max(0, Math.min(marksListColumn.implicitHeight,
                                 root.height - 56 - mgrsField.height - (marksMessage.visible ? marksMessage.height + 6 : 0) - clearArea.height - 12))
    contentHeight: marksListColumn.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar { policy: marksList.contentHeight > marksList.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
    Column {
     id: marksListColumn
     spacing: 6
   Repeater {
    model: root.marksAvailable ? mapMarks.marks : []
    delegate: Row {
     required property var modelData
     spacing: 6
     Button {
      width: marksColumn.width - 34
      height: 26; padding: 2
      contentItem: Text { text: modelData.name + "   " + modelData.mgrs; color: "#f4f7fb"; font.pixelSize: 12; elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter }
      background: Rectangle { radius: 4; color: parent.hovered ? "#22364b" : "transparent" }
      // A click shows the point and copies its MGRS; the right button copies latitude, longitude.
      onClicked: { root.showPoint(modelData.lat, modelData.lon); root.copy(modelData.mgrs) }
      TapHandler { acceptedButtons: Qt.RightButton; onTapped: root.copy(mapMarks.decimalOf(modelData.lat, modelData.lon)) }
     }
     Button { width: 28; height: 26; text: "✕"; onClicked: mapMarks.remove(modelData.index) }
    }
   }
    }
   }
   Item {
    id: clearArea
    readonly property int count: root.marksAvailable ? mapMarks.marks.length : 0
    visible: count > 0
    width: marksColumn.width
    height: visible ? (root.clearAsked ? clearAsk.implicitHeight : clearButton.height) : 0
    Button {
     id: clearButton
     objectName: "flightMapMarksClear"
     visible: !root.clearAsked
     width: parent.width; height: 28
     text: "Прибрати всі (" + clearArea.count + ")"
     font.pixelSize: 12
     onClicked: root.clearAsked = true
    }
    Column {
     id: clearAsk
     visible: root.clearAsked
     width: parent.width
     spacing: 4
     Text { text: "Прибрати всі " + clearArea.count + " точок з карти?"; color: "#f4f7fb"; font.pixelSize: 12; font.bold: true; wrapMode: Text.Wrap; width: parent.width }
     Row {
      spacing: 6
      Button { objectName: "flightMapMarksClearYes"; text: "Так"; width: 70; height: 28; onClicked: { root.clearAsked = false; mapMarks.clear() } }
      Button { objectName: "flightMapMarksClearNo"; text: "Ні"; width: 70; height: 28; onClicked: root.clearAsked = false }
     }
    }
   }
  }
 }

 // A flag's menu (a click on it on the map).
 Menu {
  id: markMenu
  objectName: "flightMapMarkMenu"
  property var mark: ({})
  padding: 4
  background: Rectangle { implicitWidth: 270; color: "#f80b1420"; border.color: "#5f7f9e"; radius: 8 }
  component MarkMenuItem: MenuItem {
   id: markItem
   property color textColor: "#f4f7fb"
   font.pixelSize: 12
   padding: 6; leftPadding: 10; rightPadding: 10
   contentItem: Text { text: markItem.text; font: markItem.font; color: markItem.enabled ? markItem.textColor : "#9fb2c6"; elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { implicitWidth: 262; implicitHeight: 28; radius: 4; color: markItem.highlighted ? "#22364b" : "transparent" }
  }
  MarkMenuItem { enabled: false; text: "Точка " + (markMenu.mark.name || "") + " · " + (markMenu.mark.mgrs || "") }
  MarkMenuItem { objectName: "flightMapMarkCopyMgrs"; text: "Скопіювати MGRS"; onTriggered: root.copy(markMenu.mark.mgrs) }
  MarkMenuItem { objectName: "flightMapMarkCopyLatLon"; text: "Скопіювати координати"; onTriggered: root.copy(mapMarks.decimalOf(markMenu.mark.lat, markMenu.mark.lon)) }
  MarkMenuItem {
   objectName: "flightMapMarkDelete"
   text: "Видалити точку"
   textColor: "#ff9a9a"
   // The point by its place and name: the list may have changed while the menu was open.
   onTriggered: {
    var m = mapMarks.marks
    for (var i = 0; i < m.length; i++)
     if (m[i].name === markMenu.mark.name && m[i].lat === markMenu.mark.lat && m[i].lon === markMenu.mark.lon) { mapMarks.remove(i); return }
   }
  }
 }

 // «Точку 3 видалено · Скасувати» for 5 s after a removal.
 property bool clearAsked: false
 onMarksOpenChanged: clearAsked = false
 Timer { id: undoTimer; interval: 5000; onTriggered: if (root.marksAvailable) mapMarks.dropUndo() }
 Connections { target: root.marksAvailable ? mapMarks : null; function onChanged() { if (mapMarks.undoText !== "") undoTimer.restart() } }
 Rectangle {
  objectName: "flightMapUndo"
  visible: root.marksAvailable && mapMarks.undoText !== ""
  z: 4
  anchors.horizontalCenter: parent.horizontalCenter
  anchors.bottom: parent.bottom; anchors.bottomMargin: 56
  width: undoRow.implicitWidth + 16; height: undoRow.implicitHeight + 10; radius: 6
  color: "#ee0b1420"; border.color: "#5f7f9e"
  Row {
   id: undoRow
   anchors.centerIn: parent
   spacing: 10
   Text { anchors.verticalCenter: parent.verticalCenter; text: root.marksAvailable ? mapMarks.undoText : ""; color: "#f4f7fb"; font.pixelSize: 12 }
   Button { objectName: "flightMapUndoButton"; text: "Скасувати"; height: 26; font.pixelSize: 12; onClicked: { undoTimer.stop(); mapMarks.undoRemove() } }
  }
 }

 // The wind at the drone's height: an arrow to where it blows, speed and gusts (no warnings).
 Rectangle {
  objectName: "flightMapWind"
  readonly property bool windAvailable: typeof windRuntime !== "undefined" && windRuntime !== null && windRuntime.available
  visible: windAvailable
  z: 2
  anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 6
  anchors.topMargin: 28
  width: windRow.implicitWidth + 12; height: 30; radius: 6
  color: "#cc0b1420"; border.color: "#5f7f9e"
  Row {
   id: windRow
   anchors.centerIn: parent
   spacing: 6
   Text {
    text: "➜"
    color: "#7fd3ff"; font.pixelSize: 16; font.bold: true
    // Where the wind blows to, turned with the map.
    rotation: parent.parent.windAvailable ? windRuntime.wind.fromDeg + 180 - 90 - view.map.bearing : 0
   }
   Text {
    anchors.verticalCenter: parent.verticalCenter
    text: parent.parent.windAvailable ? (String(windRuntime.wind.speedMs).replace(".", ",") + " м/с" + (windRuntime.wind.gustMs ? " · пориви " + String(windRuntime.wind.gustMs).replace(".", ",") : "") + " · " + windRuntime.wind.levelM + " м") : ""
    color: "#f4f7fb"; font.pixelSize: 12; font.bold: true
   }
  }
  HoverHint { text: parent.windAvailable ? windRuntime.text + ". Прогноз Open-Meteo для точки дрона." : ""; delay: 500 }
 }

 Rectangle {
  id: droneMgrsBox
  objectName: "flightMapDroneMgrs"
  visible: root.hasDrone && root.marksAvailable
  // Clear of the window's resize corner.
  anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.leftMargin: 24
  width: droneMgrs.implicitWidth + 10; height: droneMgrs.implicitHeight + 4
  color: "#99000000"
  readonly property string mgrs: root.marksAvailable && root.hasDrone ? mapMarks.mgrsOf(root.drone.latitude, root.drone.longitude) : ""
  Text { id: droneMgrs; anchors.centerIn: parent; text: parent.mgrs !== "" ? "Дрон: " + parent.mgrs : ""; color: "#f4f7fb"; font.pixelSize: 11; font.bold: true }
  // A click copies the coordinates as written (MGRS); the right button copies latitude, longitude.
  MouseArea {
   anchors.fill: parent
   acceptedButtons: Qt.LeftButton | Qt.RightButton
   cursorShape: Qt.PointingHandCursor
   onClicked: function(mouse) { root.copy(mouse.button === Qt.RightButton ? mapMarks.decimalOf(root.drone.latitude, root.drone.longitude) : parent.mgrs) }
  }
  HoverHint { text: "Клік — скопіювати координати MGRS. Правий клік — широту й довготу."; delay: 500 }
 }
 Rectangle { // «Скопійовано ✓» for a moment after a copy
  objectName: "flightMapCopied"
  visible: root.copiedText !== ""
  anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 26
  width: copiedLabel.implicitWidth + 16; height: copiedLabel.implicitHeight + 8; radius: 6
  color: "#e01d3a2f"; border.color: "#27d59a"
  Text { id: copiedLabel; anchors.centerIn: parent; text: "Скопійовано ✓  " + root.copiedText; color: "#f4f7fb"; font.pixelSize: 11 }
 }

 Rectangle { // the imagery's credit; in a narrow window it sits above the drone's coordinates
  objectName: "flightMapCredit"
  readonly property bool crowded: droneMgrsBox.visible && droneMgrsBox.x + droneMgrsBox.width + width + 6 > root.width
  anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.bottomMargin: crowded ? droneMgrsBox.height + 2 : 0
  width: credit.implicitWidth + 8; height: credit.implicitHeight + 2
  color: "#99000000"
  Text { id: credit; anchors.centerIn: parent; text: "© Esri, Maxar, Earthstar Geographics"; color: "#dddddd"; font.pixelSize: 9 }
 }
}
