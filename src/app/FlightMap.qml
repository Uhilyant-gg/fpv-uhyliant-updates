import QtQuick
import QtQuick.Controls
import QtCore
import QtLocation
import QtPositioning

// Satellite map (Esri World Imagery) for a flight window. Mouse wheel zooms, dragging pans.
// Tiles are kept on this PC, so places already seen open without the internet.
// Its look is the ⚙ of the «Мапа» tile (mapTiles): «Супутник» or «Схема», layers ticked over it (roads, names
// and borders) and «Яскравість мапи»; the dimming darkens only the map's picture, never the drone, trail or marks.
// The drone is drawn from its flight controller's GPS: an arrow along its heading, the trail it
// flew (kept by the station: flightTrack) and its home point (can be hidden). Without a fresh position
// the arrow stays where the drone was last seen, grey, with the seconds since. "Follow" keeps it in the middle (dragging the map turns
// following off); "Course up" turns the map so the drone flies up the screen.
Item {
 id: root
 clip: true
 property var telemetry: (typeof telemetryRuntime !== "undefined" && telemetryRuntime) ? telemetryRuntime.fields : ({})
 // The drone's position: the flight controller's GPS first; the Starlink dish's own position when there is no GPS
 // fix (gps_source.py; the dish may not give it: then the map says why in one line).
 // Without a GPS fix the flight controller's numbers are no place (often 0, 0: the map flew to the ocean, owner
 // 2026-12-10): the drone is not drawn until the fix comes.
 readonly property bool noFix: telemetry.connected === true && telemetry.gpsFix !== undefined && telemetry.gpsFix !== null && Number(telemetry.gpsFix) < 2
 readonly property bool fcHasDrone: telemetry.connected === true && !noFix && isFinite(Number(telemetry.latitude)) && isFinite(Number(telemetry.longitude))
                                    && telemetry.latitude !== null && telemetry.longitude !== null
                                    && !(Number(telemetry.latitude) === 0 && Number(telemetry.longitude) === 0)
                                    // a stale position is the last known one: grey, where the trail ends
                                    && (telemetry.freshness || {}).latitude !== false && (telemetry.freshness || {}).longitude !== false
 readonly property var starlinkPosition: (typeof starlinkDish !== "undefined" && starlinkDish) ? starlinkDish.position : ({})
 readonly property bool trackKnown: typeof flightTrack !== "undefined" && flightTrack !== null
 // The last known position (the link, the telemetry or the GPS lost): kept until the flight screen is left.
 // Starlink before the last known point: without a GPS fix the dish IS the drone's position (it feeds the trail too).
 readonly property bool fromStarlink: !fcHasDrone && starlinkPosition.lat !== undefined
 readonly property bool lastKnown: !fcHasDrone && !fromStarlink && trackKnown && flightTrack.hasPosition
 readonly property bool gpsKnown: typeof gpsSource !== "undefined" && gpsSource !== null
 readonly property bool hasDrone: fcHasDrone || lastKnown || fromStarlink
 // Why there are no coordinates, when the station knows (no GPS module: «немає модуля GPS: …»).
 function noCoordsText() { return gpsKnown && gpsSource.noGps ? gpsSource.text : "" }
 readonly property var drone: fcHasDrone ? QtPositioning.coordinate(Number(telemetry.latitude), Number(telemetry.longitude))
                            : (lastKnown ? QtPositioning.coordinate(flightTrack.latitude, flightTrack.longitude)
                            : (fromStarlink ? QtPositioning.coordinate(starlinkPosition.lat, starlinkPosition.lon) : QtPositioning.coordinate()))
 readonly property int lostSeconds: lastKnown ? Math.max(1, flightTrack.lostSeconds) : 0
 readonly property bool telemetryHome: isFinite(Number(telemetry.homeLatitude)) && telemetry.homeLatitude !== null && telemetry.homeLatitude !== undefined
 readonly property bool hasHome: telemetryHome || (trackKnown && flightTrack.hasHome)
 readonly property var home: telemetryHome ? QtPositioning.coordinate(Number(telemetry.homeLatitude), Number(telemetry.homeLongitude))
                           : (hasHome ? QtPositioning.coordinate(flightTrack.homeLatitude, flightTrack.homeLongitude) : QtPositioning.coordinate())
 // One heading for everything that turns with the drone (osdCompass.headingSource, osd_compass.compass_heading; owner
 // 2026-12-15): the controller's with a compass or proven by GPS travel, else the drone's dish less its mount angle,
 // else the controller's with a GPS fix, else none (a ring instead of an arrow). «fc» follows the controller's own value.
 readonly property bool compassKnown: typeof osdCompass !== "undefined" && osdCompass !== null
 readonly property string headingSource: compassKnown ? osdCompass.headingSource : ""
 readonly property bool fcHeadingFresh: isFinite(Number(telemetry.heading)) && telemetry.heading !== null && telemetry.heading !== undefined
 readonly property bool hasHeading: lastKnown || (headingSource === "fc" && fcHeadingFresh) || (headingSource === "starlink" && osdCompass.heading >= 0)
 readonly property real heading: lastKnown ? flightTrack.heading
                                : (headingSource === "fc" && fcHeadingFresh ? Number(telemetry.heading)
                                : (headingSource === "starlink" && osdCompass.heading >= 0 ? osdCompass.heading : 0))
 // The trail always reaches the arrow: the station's points (one line, added to point by point: rebuilding
 // thousands of points on every telemetry sample froze the station), then a short piece to the drone now.
 property int drawnCount: 0
 property int drawnRevision: -1
 readonly property var overlays: lookKnown ? mapTiles.overlays : null
 readonly property var weatherPoints: overlays && overlays.anyWeather ? overlays.weatherPoints : []
 readonly property var obstacleItems: overlays ? overlays.obstacleItems : []
 readonly property var obstacleLines: obstacleItems.filter(function(o) { return o.kind === "line" })
 readonly property var obstaclePoints: obstacleItems.filter(function(o) { return o.kind === "tower" })
 // Trail shown / its length (the ⚙ of the «Мапа» tile: «Слід дрона», «2 хв | 10 хв | Весь політ»).
 readonly property bool showTrail: lookKnown ? mapTiles.showTrail : true
 readonly property int trailMinutes: lookKnown ? mapTiles.trailMinutes : 0
 onShowTrailChanged: { drawnRevision = -1; syncTrail() }
 onTrailMinutesChanged: { drawnRevision = -1; syncTrail() }
 function syncTrail() {
  if (!trackKnown) return
  if (!showTrail) {  // nothing drawn, nothing rebuilt
   if (drawnCount > 0) { trailLine.path = []; drawnCount = 0 }
   return
  }
  if (trailMinutes > 0) {  // the last minutes only: the line is taken again (thinned by the station) every few seconds
   var recent = flightTrack.recentPoints(trailMinutes), part = []
   for (var k = 0; k < recent.length; k++) part.push(QtPositioning.coordinate(recent[k].lat, recent[k].lon))
   trailLine.path = part
   drawnCount = part.length
   drawnRevision = -2
   return
  }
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
 Connections {
  target: root.trackKnown ? flightTrack : null
  function onTrailChanged() {
   // Full trail: only the new points are added. Last minutes: the line is taken again, at most twice a second.
   if (root.trailMinutes === 0 || flightTrack.count === 0) root.syncTrail()
   else if (!trailThrottle.running) trailThrottle.start()
  }
 }
 Timer { id: trailThrottle; interval: 500; onTriggered: root.syncTrail() }
 Timer { interval: 2000; repeat: true; running: root.trackKnown && root.showTrail && root.trailMinutes > 0; onTriggered: root.syncTrail() }
 Component.onCompleted: syncTrail()
 // Also to the last known place (the drawn line may skip the last few metres of a long flight).
 readonly property var tailPath: {
  if (!showTrail || !(fcHasDrone || lastKnown) || drawnCount === 0) return []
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
 // The points list stays open or closed as the pilot left it (owner, 2026-12-08: the station remembers everything).
 property bool marksOpen: saved.marksOpen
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
  if (m.length && typeof blackBox !== "undefined" && blackBox) blackBox.note("Точка на мапі: " + m[m.length - 1].name + " · " + m[m.length - 1].mgrs)
 }
 // When the drone's position first comes, the map goes to it even if it was moved before.
 onHasDroneChanged: if (hasDrone) { follow = true; Qt.callLater(centreOnDrone, true) }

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
  property bool marksOpen: false
 }
 // Where the map looks is written a moment after it stops moving too, not only when it closes (a crash or a
 // power cut keeps it).
 Timer {
  id: viewSave
  interval: 1500
  onTriggered: { saved.lat = map.center.latitude; saved.lon = map.center.longitude; saved.zoom = map.zoomLevel }
 }

 // The station's own map server on this PC (mapTiles: every layer's address) keeps every tile it once loaded and
 // fills the area around the drone ahead of time; without it the map asks Esri directly. Qt's own cache: a real
 // folder path from the station (a file:// URL turned into a path breaks on Windows: "/C:/...").
 // The map's look, the same in every open map window (the station keeps it in this map's own file).
 readonly property bool lookKnown: typeof mapTiles !== "undefined" && mapTiles !== null
 readonly property string baseMap: lookKnown ? mapTiles.baseMap : "imagery"
 readonly property var layers: lookKnown ? mapTiles.layers : []
 readonly property int dim: lookKnown ? mapTiles.dim : 0
 readonly property var baseChoices: lookKnown ? mapTiles.baseChoices
     : [{ key: "imagery", url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/%z/%y/%x", cache: "" }]
 readonly property var layerChoices: lookKnown ? mapTiles.layerChoices : []
 readonly property string cacheRoot: typeof mapTilesDir !== "undefined" ? mapTilesDir : StandardPaths.writableLocation(StandardPaths.AppLocalDataLocation).toString().replace("file://", "") + "/map-tiles"
 // Every picture layer is this much wider than the map on each side (cut off by it). Qt asks for a tile only once it is
 // on the map's view and shows nothing there until it has it: a dark strip blinked at the small map's edge while the map
 // moved a little (owner, 2.1.50). With one tile spare the next ones are loaded before they are seen.
 readonly property int overscan: 256

 // One picture layer of the map (the base or a layer over it): Qt's own map with its own tile cache, turned and
 // zoomed exactly with the map the drone is drawn on (same centre, spare edges all round); it takes no mouse.
 component TileLayer: Map {
  required property var choice
  required property Map master  // the map the drone is drawn on (an inline component sees no ids of this file)
  required property string cacheRoot
  property bool base: false
  objectName: "flightMapLayer_" + choice.key
  enabled: false
  color: base ? "#0b1420" : "transparent"
  copyrightsVisible: false
  plugin: Plugin {
   name: "osm"
   PluginParameter { name: "osm.mapping.custom.host"; value: choice.url }
   PluginParameter { name: "osm.mapping.providersrepository.disabled"; value: true }
   PluginParameter { name: "osm.mapping.cache.directory"; value: choice.cache === "" ? cacheRoot : cacheRoot + "/" + choice.cache }
   PluginParameter { name: "osm.useragent"; value: "FPV-Uhyliant-ground-station" }
  }
  activeMapType: supportedMapTypes.length > 0 ? supportedMapTypes[supportedMapTypes.length - 1] : null
  // Followed by hand, not by bindings: after the window was resized/snapped Qt kept this map's picture for the old
  // size (tiles only on part of it: a black strip), and a binding does not fire when the master's centre did not change.
  function follow() {
   if (!master) return
   center = master.center
   zoomLevel = master.zoomLevel
   bearing = master.bearing
  }
  Component.onCompleted: follow()
  onWidthChanged: Qt.callLater(follow)
  onHeightChanged: Qt.callLater(follow)
  Connections {
   target: master
   function onCenterChanged() { follow() }
   function onZoomLevelChanged() { follow() }
   function onBearingChanged() { follow() }
   function onWidthChanged() { Qt.callLater(follow) }
   function onHeightChanged() { Qt.callLater(follow) }
  }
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
  // The base (only the chosen one is loaded), then the ticked layers in a fixed order, then the dimming.
  Repeater {
   model: root.baseChoices
   delegate: Loader {
    id: baseLoader
    required property var modelData
    anchors.fill: parent
    anchors.margins: -root.overscan
    active: root.baseMap === modelData.key
    sourceComponent: Component { TileLayer { choice: baseLoader.modelData; master: map; cacheRoot: root.cacheRoot; base: true } }
   }
  }
  Repeater {
   model: root.layerChoices
   delegate: Loader {
    id: layerLoader
    required property var modelData
    anchors.fill: parent
    anchors.margins: -root.overscan
    active: root.layers.indexOf(modelData.key) >= 0
    sourceComponent: Component { TileLayer { choice: layerLoader.modelData; master: map; cacheRoot: root.cacheRoot } }
   }
  }
  Rectangle {
   // «Яскравість мапи» (the dimming, for night flights): over the map's picture, under the drone, its trail, home and marks.
   objectName: "flightMapDim"
   anchors.fill: parent
   color: "black"
   opacity: root.dim / 100
   visible: root.dim > 0
  }
  // The map the drone, trail, home and marks are drawn on: no picture of its own (the layers above are it).
  Map {
   id: map
   objectName: "flightMapItems"
   anchors.fill: parent
   plugin: Plugin { name: "itemsoverlay" }
   color: "transparent"
   // Never so far out that the world is smaller than the picture layers: Qt would zoom them in on their own.
   minimumZoomLevel: Math.log2((Math.max(width, height, 1) + 2 * root.overscan) / 256)
   // Never deeper than Esri has real pictures where the map looks (else its grey «Map data not yet available»).
   maximumZoomLevel: root.lookKnown ? mapTiles.detailZoom : 19
   // A view saved at 0, 0 (an older station followed a drone without a GPS fix there): the overview instead.
   readonly property bool savedNowhere: Math.abs(saved.lat) < 1 && Math.abs(saved.lon) < 1
   center: savedNowhere ? QtPositioning.coordinate(48.5, 31.2) : QtPositioning.coordinate(saved.lat, saved.lon)
   zoomLevel: savedNowhere ? 6 : saved.zoom
   onCenterChanged: viewSave.restart()
   onZoomLevelChanged: viewSave.restart()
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

  // On the map, lowest first: weather, the trail, power lines and obstacles, the points, home, the drone. Each has its z:
  // items moved by a «parent:» binding lie in the reverse order (the trail ran over the drone's arrow; bench 2.1.53, F11).
  MapPolyline {
   id: trailLine
   objectName: "flightMapTrail"
   parent: view.map
   z: 0.2
   visible: root.showTrail
   line.width: 3
   line.color: "#ccffb84d"
  }
  MapPolyline { // from the last kept point to where the drone is now
   parent: view.map
   z: 0.3
   line.width: 3
   line.color: "#ccffb84d"
   path: root.tailPath
  }
  // Weather (Open-Meteo): a grid of points over the view; each switch draws its own part (rain, cloud, wind).
  MapItemView {
   parent: view.map
   z: 0.1
   model: root.weatherPoints
   delegate: MapQuickItem {
    required property var modelData
    objectName: "flightMapWeatherPoint"
    coordinate: QtPositioning.coordinate(modelData.lat, modelData.lon)
    anchorPoint.x: 40; anchorPoint.y: 40
    sourceItem: Item {
     width: 80; height: 80
     Rectangle {  // cloud cover: a soft grey disc, denser the more cloud
      objectName: "weatherCloud"
      visible: root.overlays.showCloud
      anchors.centerIn: parent; width: 80; height: 80; radius: 40
      color: "#c9d3de"; opacity: Math.min(0.6, modelData.cloud / 100 * 0.6)
     }
     Rectangle {  // rain now (mm): blue, from a trace to a downpour
      objectName: "weatherRain"
      visible: root.overlays.showRain && modelData.rain >= 0.05
      anchors.centerIn: parent
      width: 40 + Math.min(40, modelData.rain * 20); height: width; radius: width / 2
      color: "#2f8cff"; opacity: Math.min(0.75, 0.3 + modelData.rain / 4)
     }
     Column {
      objectName: "weatherWind"
      visible: root.overlays.showWind
      anchors.centerIn: parent
      PlainText {
       anchors.horizontalCenter: parent.horizontalCenter
       text: "↑"; color: "white"; font.pixelSize: 26; font.bold: true; style: Text.Outline; styleColor: "#102030"
       rotation: modelData.dir + 180  // the wind comes FROM dir: the arrow shows where it blows to
      }
      PlainText {
       anchors.horizontalCenter: parent.horizontalCenter
       text: Math.round(modelData.wind) + " м/с"; color: "white"; font.pixelSize: 11; font.bold: true; style: Text.Outline; styleColor: "#102030"
      }
     }
    }
   }
  }
  // Power lines and obstacles (OpenStreetMap), only while «Лінії електропередач і перешкоди» is on.
  MapItemView {
   parent: view.map
   z: 0.4
   model: root.obstacleLines
   delegate: MapPolyline {
    required property var modelData
    objectName: "flightMapObstacleLine"
    line.width: 2
    line.color: "#e6ff5a4d"
    path: modelData.path.map(function(p) { return QtPositioning.coordinate(p.lat, p.lon) })
   }
  }
  MapItemView {
   parent: view.map
   z: 0.45
   model: root.obstaclePoints
   delegate: MapQuickItem {
    required property var modelData
    objectName: "flightMapObstaclePoint"
    coordinate: QtPositioning.coordinate(modelData.lat, modelData.lon)
    anchorPoint.x: 5; anchorPoint.y: 5
    sourceItem: Rectangle { width: 10; height: 10; rotation: 45; color: "#e6ff5a4d"; border.color: "white"; border.width: 1 }
   }
  }
  MapItemView {
   parent: view.map
   z: 0.5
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
      readonly property bool lit: modelData.index === root.hoveredMark
      color: lit ? "#ffd93a4e" : "#e6ff6678"; border.color: lit ? "#ffd84d" : "white"; border.width: lit ? 2.5 : 1.5
      PlainText { id: label; anchors.centerIn: parent; text: parent.lit ? modelData.name + " ✕" : modelData.name; color: "white"; font.bold: true; font.pixelSize: 12 }
     }
     Rectangle { anchors.horizontalCenter: parent.horizontalCenter; y: 22; width: 2; height: 12; color: "white" }
    }
   }
  }
  MapQuickItem {
   objectName: "flightMapHome"
   parent: view.map
   z: 0.6
   visible: root.hasHome && saved.showHome
   coordinate: root.home
   anchorPoint.x: homeMark.width / 2
   anchorPoint.y: homeMark.height / 2
   sourceItem: Rectangle {
    id: homeMark
    width: 22; height: 22; radius: 11
    color: "#e627d59a"; border.color: "white"; border.width: 2
    PlainText { anchors.centerIn: parent; text: "H"; color: "#06130d"; font.bold: true; font.pixelSize: 12 }
   }
  }
  MapQuickItem {
   objectName: "flightMapDrone"
   parent: view.map
   z: 0.7
   visible: root.hasDrone
   coordinate: root.drone
   // The drone's point is the notch between the arrow's tail wings (owner, 2.0.45: the trail comes out from
   // between the tail), so the trail never runs under the arrow; the ring has it in its centre.
   anchorPoint.x: arrow.width / 2
   anchorPoint.y: arrow.pivotY
   sourceItem: Canvas {
    id: arrow
    property bool round: !root.hasHeading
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
     // No real heading: a ring instead of an arrow.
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
   z: 0.8
   visible: root.lastKnown
   coordinate: root.drone
   anchorPoint.x: -18
   anchorPoint.y: lostText.implicitHeight / 2 + 2
   sourceItem: Rectangle {
    width: lostText.implicitWidth + 8; height: lostText.implicitHeight + 4; radius: 4
    color: "#cc0b1420"
    PlainText { id: lostText; anchors.centerIn: parent; text: root.lostSeconds + " с"; color: "#d5dde5"; font.pixelSize: 11; font.bold: true }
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
   // A right click on a flag removes that point (owner: «правою при наведенні прибираєш»; «Скасувати»
   // for 5 s); elsewhere it marks the place: the station names it and shows its MGRS.
   // The flag is checked first, so it always wins over adding.
   objectName: "flightMapRightClick"
   // It keeps the click to itself (owner, 2.1.0: the same click also opened «Зона» on the main video below).
   gesturePolicy: TapHandler.ReleaseWithinBounds
   acceptedButtons: Qt.RightButton
   enabled: root.marksAvailable
   onTapped: function(eventPoint) {
    var i = root.markAt(eventPoint.position)
    if (i >= 0) { mapMarks.remove(i); root.hoveredMark = -1; return }
    var c = view.map.toCoordinate(eventPoint.position, false)
    if (c.isValid && mapMarks.addAt(c.latitude, c.longitude)) root.logLastMark()
   }
  }
  HoverHandler {
   // The flag under the pointer is lit: a right click now removes it.
   enabled: root.marksAvailable
   onPointChanged: root.hoveredMark = hovered ? root.markAt(point.position) : -1
   onHoveredChanged: if (!hovered) root.hoveredMark = -1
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
 property int hoveredMark: -1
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
 // closeUp: the drone's first appearance and «Стежити за дроном» only. Following itself never changes the scale
 // (it did below level 13: scrolling out jumped back to 16 again and again).
 function centreOnDrone(closeUp) {
  centring = true
  // From a country-wide view straight to where the drone is: streets and fields.
  if (closeUp && view.map.zoomLevel < 13) view.map.zoomLevel = 16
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

 // The buttons, the points panel and the notices: the station's own, so the window puts them outside of what the
 // recording and the broadcast copy (ExtraVideoWindow.mapChrome).
 property Item chromeParent: root
 Item { id: chrome; objectName: "flightMapChrome"; parent: root.chromeParent; anchors.fill: parent; z: 2 }

 Column {
  parent: chrome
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
   contentItem: PlainText { text: parent.text; font: parent.font; color: "#f4f7fb"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
  }
  MapButton {
   objectName: "flightMapFollow"
   text: "⌖"
   on: root.follow
   enabled: root.hasDrone
   opacity: enabled ? 1 : 0.5
   onClicked: { root.follow = !root.follow; if (root.follow) root.centreOnDrone(true) }
   HoverHint { text: root.follow ? "Мапа стежить за дроном. Перетягніть мапу, щоб роздивитися інше місце." : "Стежити за дроном"; delay: 500 }
  }
  MapButton {
   objectName: "flightMapCourseUp"
   text: saved.courseUp ? "↑" : "N"
   on: saved.courseUp
   onClicked: saved.courseUp = !saved.courseUp
   HoverHint { text: saved.courseUp ? "Мапа повертається за курсом дрона. Натисніть — північ угорі." : "Північ угорі. Натисніть — мапа за курсом дрона."; delay: 500 }
  }
  MapButton {
   objectName: "flightMapShowHome"
   text: "H"
   on: saved.showHome
   onClicked: saved.showHome = !saved.showHome
   HoverHint { text: saved.showHome ? "Точку дому показано. Натисніть — сховати." : "Точку дому сховано. Натисніть — показати."; delay: 500 }
  }
  // No «+»/«−» (owner 2026-12-10): the mouse wheel over the map zooms.
  MapButton {
   objectName: "flightMapMarks"
   visible: root.marksAvailable
   text: "⚑"
   on: root.marksOpen
   onClicked: root.marksOpen = !root.marksOpen
   HoverHint { text: "Точки на мапі. Правий клік по мапі — додати точку, правий клік по точці — прибрати. Також: MGRS у полі, ✕ у списку, «Прибрати всі»."; delay: 500 }
  }
 }

 Rectangle {
  objectName: "flightMapMarksPanel"
  parent: chrome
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
   PlainText { id: marksMessage; visible: root.marksAvailable && mapMarks.message !== ""; text: root.marksAvailable ? mapMarks.message : ""; color: "#b7c8da"; font.pixelSize: 11; wrapMode: Text.Wrap; width: marksColumn.width }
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
      contentItem: PlainText { text: modelData.name + "   " + modelData.mgrs; color: "#f4f7fb"; font.pixelSize: 12; elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter }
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
     PlainText { text: "Прибрати всі " + clearArea.count + " точок з мапи?"; color: "#f4f7fb"; font.pixelSize: 12; font.bold: true; wrapMode: Text.Wrap; width: parent.width }
     Row {
      spacing: 6
      Button { objectName: "flightMapMarksClearYes"; text: "Так"; width: 70; height: 28; onClicked: { root.clearAsked = false; mapMarks.clear() } }
      Button { objectName: "flightMapMarksClearNo"; text: "Ні"; width: 70; height: 28; onClicked: root.clearAsked = false }
     }
    }
   }
  }
 }

 // «Точку 3 видалено · Скасувати» for 5 s after a removal.
 property bool clearAsked: false
 onMarksOpenChanged: { clearAsked = false; saved.marksOpen = marksOpen }
 Timer { id: undoTimer; interval: 5000; onTriggered: if (root.marksAvailable) mapMarks.dropUndo() }
 Connections { target: root.marksAvailable ? mapMarks : null; function onChanged() { if (mapMarks.undoText !== "") undoTimer.restart() } }
 // The wind at the drone's height: an arrow to where it blows, speed and gusts (no warnings).
 Rectangle {
  objectName: "flightMapWind"
  readonly property bool windAvailable: typeof windRuntime !== "undefined" && windRuntime !== null && windRuntime.available
  // The marks panel opens over this corner of a small map.
  visible: windAvailable && !(root.marksOpen && root.marksAvailable && root.width < 300 + 56 + width)
  z: 2
  anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 6
  anchors.topMargin: 28
  width: Math.min(windArrow.width + windText.implicitWidth + 18, root.width - 52); height: 30; radius: 6
  color: "#cc0b1420"; border.color: "#5f7f9e"
  clip: true
  Row {
   id: windRow
   anchors.centerIn: parent
   spacing: 6
   PlainText {
    id: windArrow
    text: "➜"
    color: "#7fd3ff"; font.pixelSize: 16; font.bold: true
    // Where the wind blows to, turned with the map.
    rotation: parent.parent.windAvailable ? windRuntime.wind.fromDeg + 180 - 90 - view.map.bearing : 0
   }
   PlainText {
    id: windText
    width: Math.min(implicitWidth, root.width - 70 - windArrow.width)
    elide: Text.ElideRight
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
  width: Math.min(droneMgrs.implicitWidth + 10, root.width - 26); height: droneMgrs.implicitHeight + 4
  color: "#99000000"
  readonly property string mgrs: root.marksAvailable && root.hasDrone ? mapMarks.mgrsOf(root.drone.latitude, root.drone.longitude) : ""
  PlainText { id: droneMgrs; anchors.centerIn: parent; width: Math.min(implicitWidth, parent.width - 10); elide: Text.ElideRight; text: parent.mgrs !== "" ? "Дрон: " + parent.mgrs + (root.fromStarlink ? " · джерело: Starlink" : "") : ""; color: "#f4f7fb"; font.pixelSize: 11; font.bold: true }
  // A click copies the coordinates as written (MGRS); the right button copies latitude, longitude.
  MouseArea {
   anchors.fill: parent
   acceptedButtons: Qt.LeftButton | Qt.RightButton
   cursorShape: Qt.PointingHandCursor
   onClicked: function(mouse) { root.copy(mouse.button === Qt.RightButton ? mapMarks.decimalOf(root.drone.latitude, root.drone.longitude) : parent.mgrs) }
  }
  HoverHint { text: (root.fromStarlink ? "Позиція дрона від антени Starlink (GPS-фіксу польотника немає). " : "") + "Клік — скопіювати координати MGRS. Правий клік — широту й довготу."; delay: 500 }
 }
 Rectangle { // the imagery's credit; in a narrow window it sits above the drone's coordinates
  id: mapCredit
  objectName: "flightMapCredit"
  readonly property bool crowded: droneMgrsBox.visible && droneMgrsBox.x + droneMgrsBox.width + width + 6 > root.width
  anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.bottomMargin: crowded ? droneMgrsBox.height + 2 : 0
  width: Math.min(credit.implicitWidth + 8, root.width - 4); height: credit.implicitHeight + 2
  color: "#99000000"
  PlainText { id: credit; anchors.centerIn: parent; width: Math.min(implicitWidth, parent.width - 8); elide: Text.ElideRight; text: (root.lookKnown ? mapTiles.credit : "© Esri, Maxar, Earthstar Geographics") + (root.overlays && root.overlays.showObstacles ? ", перешкоди © OpenStreetMap contributors" : "") + (root.overlays && root.overlays.anyWeather ? ", погода Open-Meteo.com" : ""); color: "#dddddd"; font.pixelSize: 9 }
 }

 // One line of the map's messages: as wide as its words, wrapped when the map is narrow.
 component Note: Rectangle {
  property alias text: noteText.text
  property alias color_: noteText.color
  anchors.horizontalCenter: parent.horizontalCenter
  width: Math.min(noteText.implicitWidth + 16, root.width - 12); height: noteText.height + 8; radius: 6
  color: "#cc0b1420"
  PlainText { id: noteText; anchors.centerIn: parent; width: parent.width - 16; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter; color: "#dddddd"; font.pixelSize: 11 }
 }
 // The passing messages, stacked above the bottom line (credit and coordinates): they never cover one another.
 Column {
  id: notes
  objectName: "flightMapNotes"
  parent: chrome
  z: 4
  width: root.width
  spacing: 3
  anchors.bottom: parent.bottom
  anchors.bottomMargin: 4 + Math.max(mapCredit.height + mapCredit.anchors.bottomMargin, droneMgrsBox.visible ? droneMgrsBox.height : 0)
  Rectangle {
   objectName: "flightMapUndo"
   visible: root.marksAvailable && mapMarks.undoText !== ""
   anchors.horizontalCenter: parent.horizontalCenter
   width: Math.min(undoRow.implicitWidth + 16, root.width - 12); height: undoRow.implicitHeight + 10; radius: 6
   color: "#ee0b1420"; border.color: "#5f7f9e"
   Row {
    id: undoRow
    anchors.centerIn: parent
    spacing: 10
    PlainText { anchors.verticalCenter: parent.verticalCenter; width: Math.min(implicitWidth, root.width - 130); elide: Text.ElideRight; text: root.marksAvailable ? mapMarks.undoText : ""; color: "#f4f7fb"; font.pixelSize: 12 }
    Button { objectName: "flightMapUndoButton"; text: "Скасувати"; height: 26; font.pixelSize: 12; onClicked: { undoTimer.stop(); mapMarks.undoRemove() } }
   }
  }
  Note { // «Скопійовано ✓» for a moment after a copy
   objectName: "flightMapCopied"
   visible: root.copiedText !== ""
   color: "#e01d3a2f"; border.color: "#27d59a"
   text: "Скопійовано ✓  " + root.copiedText
  }
  Note {
   objectName: "flightMapNoDrone"
   // Why the drone is not where it should be: nothing to say while Starlink already shows it.
   readonly property bool loading: typeof mapTiles !== "undefined" && mapTiles && mapTiles.downloading
   visible: !root.fromStarlink && (root.noFix || (!root.hasDrone && !loading))
   text: root.noCoordsText() !== "" ? "Немає GPS на дроні" : (root.noFix ? "GPS: чекаю фікс" : "Чекаю координати від польотника")
   HoverHint { text: root.noCoordsText() !== "" ? root.noCoordsText() : "Дрон з’явиться на мапі, щойно будуть координати."; delay: 500 }
  }
  Note { // why the map is dark: only the pictures kept on this PC are shown
   objectName: "flightMapOffline"
   visible: root.lookKnown && mapTiles.offline === true
   text: "Немає інтернету: видно лише збережені знімки мапи"
  }
  Note {
   objectName: "flightMapOverlayNote"
   visible: text !== ""
   text: root.overlays ? (root.overlays.obstacleText !== "" ? root.overlays.obstacleText : root.overlays.weatherText) : ""
  }
  Note {
   objectName: "flightMapAhead"
   visible: typeof mapTiles !== "undefined" && mapTiles && mapTiles.downloading
   text: visible ? mapTiles.text : ""
  }
 }
}
