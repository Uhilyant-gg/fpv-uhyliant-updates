import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Static strip above the flight video. Only what matters in the air lives here:
// the vehicle, one link block, one flight-controller block, recording, menu, hide, exit.
// Everything set once (preflight, OSD, presets, streams) is in the menu.
Rectangle {
 Theme { id: theme }
 id: root
 signal openPresets(int channel, string name)
 signal openHardware()
 signal openConnection()
 signal openStarlink()
 signal openBroadcastSettings()
 signal leaveFlight()
 signal lostRequested()  // «Втрачено» (owner, 2026-12-05): Main asks first
 signal hideRequested()
 signal openOsdSettings()  // setting up the flight screen: the station's OSD settings, over this screen
 property var telemetry: ({})
 property var video: ({})
 property string cameraName: ""
 property string presetName: ""
 // The selected connection of the camera in flight: "local", "static", "cloud" or "starlink".
 property string linkKind: ""
 property string linkKindLabel: ""
 property var linkStatus: ({})
 property var linkHistory: []
 // Which stream the keys 1…0 act on (the one on the big screen): its row is marked.
 property int keysChannel: 0
 property bool linkLost: false
 property int linkLostSeconds: 0
 property int linkFps: 0
 property bool linkWarning: false
 // How the main video comes (LowLatencyPlayer.transport): "udp", "tcp" = the spare way (owner, 2026-12-04), "".
 property string mainTransport: ""
 property string starlinkText: ""
 // Narrow screens keep the dots and values, without captions.
 readonly property bool compact: width < 1100
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 implicitHeight: Math.max(44, streamRows.length * 17 + 8)
 color: theme.surface
 border.color: theme.line

 function fresh(field) {
  return telemetry.connected === true && (telemetry.freshness || {})[field] !== false &&
    telemetry[field] !== undefined && telemetry[field] !== null && telemetry[field] !== ""
 }
 function linkColor() {
  if (linkLost) return red
  if (linkWarning || video.state !== "playing") return amber
  return green
 }
 function linkValue() {
  if (linkLost) return "немає відео " + linkLostSeconds + " с"
  var parts = []
  parts.push("дрон " + (root.droneMs >= 0 ? root.droneMs + " мс" : "—"))
  if (root.compact) return parts[0]  // narrow: the drone only, the server in «Зв’язок»
  var server = typeof groupServer !== "undefined" && groupServer ? groupServer.serverPingMs : -1
  if (server === 0) parts.push("сервер тут")
  else if (server > 0) parts.push("сервер " + server + " мс")
  else if (server === -2) parts.push("сервер не відповідає")
  return parts.join(" · ")
 }
 function linkLevel() {
  if (linkLost) return "problem"
  if (linkWarning || video.state !== "playing") return "attention"
  return "ready"
 }
 // A drone without a flight-controller link is not a fault until its data has been seen in this flight.
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 // The flight controller's data arrive now; only the old ones kept (marked stale) are not data.
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale"
 function fcLevel() {
  return fcLive ? "ready" : (fcSeen ? "problem" : "unknown")
 }
 // What is missing, said in words (nothing when everything works).
 function sentence() {
  var videoOk = !linkLost && video.state === "playing"
  var fcOk = root.fcLive
  if (!videoOk && fcOk) return "Відео немає, дані польотника є · чекаю відео"
  if (!videoOk && !fcOk) return fcSeen ? "Немає ні відео, ні даних польотника · відновлюю зв’язок" : "Відео немає · відновлюю зв’язок"
  if (videoOk && !fcOk && fcSeen) return "Відео є, даних польотника немає"
  return ""
 }
 // The delay to the drone over the chosen link (ms), -1 unknown.
 readonly property int droneMs: linkStatus.state === "available" && linkStatus.latencyMs !== null && linkStatus.latencyMs !== undefined ? Number(linkStatus.latencyMs)
   : (linkStatus.label && /^(\d+) мс/.test(linkStatus.label) ? Number(/^(\d+)/.exec(linkStatus.label)[1]) : -1)
 // The main stream and every stream open in a window: one row each.
 readonly property var streamRows: {
  var rows = [{number: 1, channel: 0, name: "Кам 1", fps: linkFps, kbps: bitrateKbps, main: true, transport: mainTransport}]
  var known = typeof extraWindows !== "undefined" && extraWindows
  var wins = known ? extraWindows.windows : []
  var sources = known ? extraWindows.sources : []
  // In the simulation each window's frames and bitrate follow its preset and the scenarios (not the teaching file).
  var sim = typeof setupSim !== "undefined" && setupSim !== null && setupSim.active ? setupSim.streams : null
  for (var i = 0; i < wins.length; i++) {
   var win = wins[i]
   if (!win.open || win.kind !== "video") continue
   var channel = win.channel === undefined ? -1 : win.channel
   var s = sim ? sim[String(channel)] : null
   rows.push({number: win.number || (i + 2), channel: channel, name: win.name || "", fps: s ? s.fps : (win.fps || 0), kbps: s ? s.kbps : (win.kbps || 0), main: false, transport: win.transport || ""})
  }
  return rows
 }
 // The last minute of the link, once a second: the bar's ping graph and the «Зв’язок» charts.
 property var history: ({})
 property int outages: 0
 onLinkLostChanged: if (linkLost) outages++
 function push(list, value) { var out = (list || []).slice(Math.max(0, (list || []).length - 59)); out.push(value); return out }
 Timer {
  interval: 1000; repeat: true; running: true
  onTriggered: {
   var h = root.history, d = typeof linkDoctor !== "undefined" && linkDoctor && linkDoctor.details ? linkDoctor.details : {}
   var server = typeof groupServer !== "undefined" && groupServer ? groupServer.serverPingMs : -1
   var dish = typeof starlinkDish !== "undefined" && starlinkDish && starlinkDish.available ? (starlinkDish.status || {}) : null
   var set = typeof videoPresets !== "undefined" && videoPresets ? Number(videoPresets.bitrateKbps || 0) : 0
   var rows = root.streamRows
   root.history = {
    drone: root.push(h.drone, root.linkLost ? -1 : (root.droneMs >= 0 ? root.droneMs : null)),
    server: root.push(h.server, server > 0 ? server : (server === -2 ? -1 : null)),
    fps: root.push(h.fps, root.linkFps),
    fps2: root.push(h.fps2, rows.length > 1 ? rows[1].fps : null),
    fps3: root.push(h.fps3, rows.length > 2 ? rows[2].fps : null),
    loss: root.push(h.loss, d.hasStream ? Number(d.lossPct || 0) : null),
    jitter: root.push(h.jitter, d.hasStream ? Number(d.jitterMs || 0) : null),
    kbps: root.push(h.kbps, d.hasStream ? Number(d.kbps || 0) : null),
    setKbps: root.push(h.setKbps, set > 0 ? set : null),
    screen: root.push(h.screen, root.droneMs >= 0 ? Math.round(root.droneMs / 2 + 60 + Number(d.smoothingMs || 0)) : null),
    dishMs: root.push(h.dishMs, dish ? Number(dish.latencyMs || 0) : null),
    dishDrop: root.push(h.dishDrop, dish ? Number(dish.dropPct || 0) : null)
   }
  }
 }
 // The 🔧 dot: the worst of what the «Обладнання» panel checks.
 function hardwareLevel() {
  var bad = false, warn = false
  if (linkLost || video.state === "error") bad = true
  if (!fcLive && fcSeen) bad = true
  if (typeof controllerRuntime !== "undefined" && controllerRuntime && controllerRuntime.health === "problem") bad = true
  var health = typeof cameraFeatures !== "undefined" && cameraFeatures ? ((cameraFeatures.features || {}).health || {}) : {}
  if (health.videoService === false) bad = true
  // The hardware only: the network and the dish are in «Зв’язок» and Starlink beside it.
  if ((health.tempC || 0) >= 90) bad = true
  else if ((health.tempC || 0) >= 75) warn = true
  if (typeof dvrRuntime !== "undefined" && dvrRuntime && dvrRuntime.lowSpace) warn = true
  if (linkWarning) warn = true
  return bad ? "problem" : (warn ? "attention" : "ready")
 }
 // The station reads each stream's settings from the camera by itself when it does not know them yet.
 Timer {
  interval: 5000; repeat: true; triggeredOnStart: true
  running: root.visible && typeof videoPresets !== "undefined" && videoPresets !== null
  onTriggered: { var rows = root.streamRows; for (var i = 0; i < rows.length; i++) if (rows[i].channel >= 0) videoPresets.readFor(rows[i].channel) }
 }
 // The group server's delay: looked at every 5 s while the bar is shown.
 Timer { interval: 5000; repeat: true; triggeredOnStart: true; running: root.visible && typeof groupServer !== "undefined" && groupServer !== null; onTriggered: groupServer.measurePing() }
 readonly property real bitrateKbps: typeof linkDoctor !== "undefined" && linkDoctor && linkDoctor.details ? Number(linkDoctor.details.kbps || 0) : 0
 readonly property bool dishShown: linkKind === "starlink" && typeof starlinkDish !== "undefined" && starlinkDish !== null
 function fcColor() {
  return fcLive ? green : (fcSeen ? red : theme.unknown)
 }
 function fcValue() {
  if (telemetry.connected === true && !fcLive) return "дані не оновлюються"
  if (telemetry.connected !== true) return root.fcSeen ? "немає даних" : "не підключено"
  if (fresh("batteryVoltage")) return "АКБ " + Number(telemetry.batteryVoltage).toFixed(1).replace(".", ",") + " В"
  return "дані є"
 }

 component BarButton: Button {
  font.pixelSize: 14
  Layout.preferredHeight: 34
  Layout.minimumWidth: 34
  background: Rectangle { radius: 7; color: parent.down ? theme.pressed : (parent.hovered ? theme.hover : theme.surface2); border.color: parent.hovered ? theme.lineStrong : theme.line }
 }
 component Info: Button {
  id: info
  property string caption: ""
  property string value: ""
  property color dot: "transparent"
  property string level: ""
  // Narrow screens: the word of what it is beside its coloured state, the value in the hint and the panel.
  property bool compactCaption: true
  default property alias extra: extraSlot.data
  Layout.preferredHeight: theme.target
  flat: true
  background: Rectangle { radius: 7; color: info.hovered ? theme.surface2 : "transparent"; border.color: info.hovered ? theme.line : "transparent" }
  contentItem: RowLayout {
   spacing: 7
   Text { visible: info.level !== ""; text: theme.stateIcon(info.level); color: theme.stateColor(info.level); font.pixelSize: 15; font.bold: true }
   ColumnLayout {
    spacing: 0
    Text { visible: !root.compact; text: info.caption; color: root.sub; font.pixelSize: 11 }
    Text { text: root.compact && info.compactCaption ? info.caption : info.value; color: root.fg; font.pixelSize: 13; font.bold: true; font.features: { "tnum": 1 }; elide: Text.ElideRight; Layout.maximumWidth: root.compact ? 104 : 200 }
   }
   Item { id: extraSlot; implicitWidth: children.length > 0 ? children[0].width : 0; implicitHeight: children.length > 0 ? children[0].height : 0; visible: children.length > 0 }
  }
 }

 RowLayout {
  anchors.fill: parent
  anchors.leftMargin: 8
  anchors.rightMargin: 8
  spacing: 6

  // One row per stream: number · preset · frames · delay to the drone · real bitrate; a click opens
  // that stream's presets, − / + beside a manual preset (owner decision).
  Column {
   objectName: "flightBarStreams"
   spacing: 1
   Layout.alignment: Qt.AlignVCenter
   Repeater {
    // By count, not by the list: the rows stay (and a menu stays open) while their numbers change.
    model: root.streamRows.length
    delegate: Button {
     id: row
     required property int index
     readonly property var modelData: root.streamRows[index] || ({number: 0, channel: -1, name: "", fps: 0, kbps: 0, main: false})
     objectName: "flightBarStream" + modelData.number
     flat: true
     padding: 0
     height: 16
     readonly property bool camera: modelData.channel >= 0
     readonly property bool auto: (videoPresets.label, videoPresets.autoFor(modelData.channel))
     readonly property bool keys: row.camera && modelData.channel === root.keysChannel
     // What the camera really holds for this stream (read back by the station) and the preset it should
     // hold: what the camera did not take is yellow.
     readonly property var now: row.camera ? (videoPresets.label, videoPresets.busy, videoPresets.nowFor(modelData.channel)) : ({})
     readonly property var want: row.camera ? (videoPresets.label, videoPresets.busy, videoPresets.wantFor(modelData.channel)) : ({})
     readonly property bool sizeOff: !!row.now.size && !!row.want.size && row.now.size !== row.want.size
     readonly property bool fpsOff: !!row.now.fps && !!row.want.fps && Number(row.now.fps) !== Number(row.want.fps)
     // Owner, 2.0.45: what the camera really sends (majestic /metrics); amber when much less reaches the station.
     // Кам 1 only until the /metrics names are checked on the camera (venc1 may be the sub-stream, not .usbcam).
     readonly property bool metricsKnown: typeof cameraMetrics !== "undefined" && cameraMetrics !== null
     readonly property int sentKbps: modelData.channel === 0 && metricsKnown ? Number(cameraMetrics.sent["0"] || 0) : 0
     readonly property bool kbpsShort: sentKbps > 0 && modelData.kbps > 0 && modelData.kbps < sentKbps * 0.9
     // Amber only when it is short in 3 readings of the camera in a row (≈6 s): one keyframe is not a loss.
     property int shortReadings: 0
     readonly property bool kbpsLost: kbpsShort && shortReadings >= 3
     Connections { target: row.metricsKnown ? cameraMetrics : null; function onChanged() { row.shortReadings = row.kbpsShort ? row.shortReadings + 1 : 0 } }
     readonly property bool kbpsOff: !!row.now.bitrateKbps && !!row.want.bitrateKbps && Number(row.now.bitrateKbps) !== Number(row.want.bitrateKbps)
     background: Rectangle { radius: 4; color: row.hovered ? theme.surface2 : (row.keys ? theme.okTint : "transparent"); border.color: row.keys ? theme.ok : "transparent" }
     contentItem: RowLayout {
      spacing: 6
      Rectangle {
       Layout.preferredWidth: 15; Layout.preferredHeight: 14; radius: 4
       color: modelData.main ? theme.okTint : theme.hover
       Text { anchors.centerIn: parent; text: modelData.number; color: root.fg; font.pixelSize: 10; font.bold: true }
      }
      Text {
       Layout.preferredWidth: 92
       text: row.camera ? ((videoPresets.label, videoPresets.shortLabelFor(modelData.channel)) || "Як у камері") : "—"
       color: root.fg; font.pixelSize: 11; font.bold: true; elide: Text.ElideRight
      }
      Text { objectName: "flightBarStreamSize" + modelData.number; visible: !root.compact; Layout.preferredWidth: 58; text: row.now.size ? row.now.size.replace("x", "×") : "—"; color: row.sizeOff ? theme.warn : (row.now.size ? root.fg : root.sub); font.pixelSize: 11; font.family: theme.mono }
      Text { objectName: "flightBarStreamCodec" + modelData.number; visible: !root.compact; Layout.preferredWidth: 40; text: row.now.codec ? (row.now.codec === "h265" ? "H.265" : "H.264") : "—"; color: row.now.codec ? root.fg : root.sub; font.pixelSize: 11; font.family: theme.mono }
      Text { Layout.preferredWidth: 44; text: modelData.fps > 0 ? modelData.fps + " к/с" : "— к/с"; color: row.fpsOff ? theme.warn : (modelData.fps > 0 ? root.fg : root.sub); font.pixelSize: 11; font.family: theme.mono }
      Text { Layout.preferredWidth: 72; objectName: "flightBarStreamKbps" + modelData.number; text: modelData.kbps > 0 ? (modelData.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" : "— Мбіт/с"; color: row.kbpsOff || row.kbpsLost ? theme.warn : (modelData.kbps > 0 ? root.fg : root.sub); font.pixelSize: 11; font.family: theme.mono
       HoverHint {
        delay: 400
        text: (modelData.kbps > 0 ? "До станції доходить " + (modelData.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" : "Відео зараз не доходить")
            + (row.sentKbps > 0 ? "; камера шле " + (row.sentKbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" + (row.kbpsLost ? " — втрачається " + Math.round(100 - 100 * modelData.kbps / row.sentKbps) + "%, дивіться «Зв’язок»." : " — втрат немає.")
            : (row.camera && modelData.channel === 0 ? "; скільки шле камера, станція ще не прочитала (стара прошивка або камера не відповідає)." : "."))
       }
      }
      Text { Layout.preferredWidth: 46; text: root.droneMs >= 0 ? root.droneMs + " мс" : "— мс"; color: root.sub; font.pixelSize: 11; font.family: theme.mono }
      // R2 idea 7 (owner, 2026-12-04): a green lock when the channel is encrypted (ZeroTier), else a dim open one.
      SidebarIcon {
       objectName: "flightBarLock" + modelData.number
       visible: row.camera && root.linkKind !== ""
       readonly property bool encrypted: root.linkKind === "cloud"
       // Owner, 2.0.44 tests: the faint 12 px lock was not seen at all → 16 px, open = amber, closed = green.
       Layout.preferredWidth: 16; Layout.preferredHeight: 16
       kind: encrypted ? "lock" : "lock-open"
       color: encrypted ? theme.ok : theme.warn
       // Its own short-delay hint (owner, 2.0.43 tests: the row's 5 s hint was not seen).
       HoverHint { delay: 400; text: parent.encrypted ? "Канал зашифровано: зв’язок іде «Через ZeroTier»." : "Канал не зашифровано. Зашифрований зв’язок — «Через ZeroTier»." }
      }
      // Video always over UDP; «TCP» only when UDP does not get through and the spare way plays (owner, 2026-12-04).
      Text {
       objectName: "flightBarTcp" + modelData.number
       visible: modelData.transport === "tcp"
       text: "TCP"; color: theme.warn; font.pixelSize: 11; font.bold: true; font.family: theme.mono
       HoverHint { delay: 400; text: "UDP не проходить, тому відео йде запасним способом, по TCP: затримка більша, при втратах картинка може зависати. Що робити — у «Зв’язок»." }
      }
      Button {
       objectName: "flightBarBitrateDown" + modelData.number
       visible: row.camera && !row.auto && !setupSim.active  // in the simulation the presets only
       enabled: !videoPresets.busy
       Layout.preferredWidth: 18; Layout.preferredHeight: 14; padding: 0
       text: "−"; font.pixelSize: 11
       onClicked: videoPresets.stepBitrateFor(modelData.channel, -1)
       HoverHint { text: "Зменшити бітрейт цього потоку на крок" + (modelData.main ? " (клавіша −)." : ".") }
      }
      Button {
       objectName: "flightBarBitrateUp" + modelData.number
       visible: row.camera && !row.auto && !setupSim.active  // in the simulation the presets only
       enabled: !videoPresets.busy
       Layout.preferredWidth: 18; Layout.preferredHeight: 14; padding: 0
       text: "+"; font.pixelSize: 11
       onClicked: videoPresets.stepBitrateFor(modelData.channel, 1)
       HoverHint { text: "Збільшити бітрейт цього потоку на крок" + (modelData.main ? " (клавіша +)." : ".") }
      }
     }
     onClicked: { presetMenu.channel = row.camera ? modelData.channel : -1; presetMenu.streamName = modelData.name; presetMenu.popup(row, 0, row.height) }
     // Under the lock's and the Mbit/s's own hints (owner, 2.0.45 tests: a hint on top took the mouse from them).
     HoverHint { z: -1; delay: 800; text: "Кам " + modelData.number + (row.camera && root.linkKind !== "" ? (root.linkKind === "cloud" ? " · канал зашифровано (ZeroTier)" : " · канал не зашифровано (зашифрований — «Через ZeroTier»)") : "") + (row.camera ? ": розмір і кодек — як прочитано з камери, кадри й бітрейт — як приходять зараз"
        + (row.sizeOff || row.fpsOff || row.kbpsOff ? "; жовте камера тримає інакше, ніж у пресеті («" + (row.want.name || "") + "»: " + (row.want.size || "").replace("x", "×") + " · " + (row.want.fps || "") + " к/с · " + ((row.want.bitrateKbps || 0) / 1024).toFixed(1).replace(".", ",") + " Мбіт/с)" : "")
        + (row.sentKbps > 0 ? "; камера шле " + (row.sentKbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с, доходить " + (modelData.kbps / 1000).toFixed(1).replace(".", ",") + (row.kbpsLost ? " (втрачається " + Math.round(100 - 100 * modelData.kbps / row.sentKbps) + "% — дивіться «Зв’язок»)" : "") : "")
        + ". Натисніть, щоб вибрати пресет." + (row.keys ? " Клавіші 1…0 діють на цей потік (він на весь екран)." : "") : ": якість цього потоку станція змінювати не може (прошивка камери не дає).") }
    }
   }
  }
  Menu {
   id: presetMenu
   objectName: "flightBarPresetMenu"
   background: Rectangle { implicitWidth: 470; color: theme.glass; border.color: theme.lineStrong; radius: 8 }
   property int channel: 0
   property string streamName: ""
   property var items: []
   property bool auto: false
   property string limitsText: ""
   function mbps(kbps) { return (Math.round(kbps / 102.4) / 10).toString().replace(".", ",") }
   function brief(p) { return (p.size || "").replace("x", "×") + " · " + p.fps + " к/с · " + mbps(p.bitrateKbps) + " Мбіт/с" }
   // Only the preset in use is marked (one ✓): the marks come from the station, not from clicks.
   function refresh() {
    if (channel < 0) { items = []; auto = false; return }
    items = videoPresets.presetsFor(channel)
    auto = videoPresets.autoFor(channel)
    var l = videoPresets.autoLimitsFor(channel)
    limitsText = mbps(l.minKbps) + "…" + mbps(l.maxKbps) + " Мбіт/с · " + l.minFps + "…" + l.maxFps + " к/с · пінг до " + l.maxDelayMs + " мс"
   }
   onAboutToShow: refresh()
   Connections { target: videoPresets; function onChanged() { if (presetMenu.visible) presetMenu.refresh() } }
   MenuItem {
    objectName: "flightBarPresetAuto"
    text: presetMenu.channel >= 0 ? (presetMenu.auto ? "✓  1 · Авто" : "     1 · Авто") + "  —  " + presetMenu.limitsText : "Прошивка камери не дає змінювати якість"
    enabled: presetMenu.channel >= 0
    onTriggered: videoPresets.chooseFor(presetMenu.channel, "1")
   }
   Instantiator {
    model: presetMenu.items
    delegate: MenuItem {
     id: presetItem
     required property var modelData
     // A preset this camera cannot take (the thermal camera: over 3 Mbit/s) is grey with ⚠ and says why.
     readonly property bool off: !!modelData.unavailable
     objectName: "flightBarPreset" + modelData.key
     text: (modelData.active ? "✓  " : "     ") + modelData.key + " · " + modelData.name + "  —  " + presetMenu.brief(modelData) + (modelData.heavy && !off ? "  ⚠" : "")
     contentItem: Text {
      text: presetItem.text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/ /g, "&nbsp;") + (presetItem.off ? "  <font color=\"" + theme.caution + "\">⚠</font>" : "")
      textFormat: Text.StyledText
      font: presetItem.font; color: presetItem.off ? theme.textFaint : presetItem.palette.windowText
      verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
     }
     HoverHint { delay: 300; visible: presetItem.off || !!modelData.heavy; text: presetItem.off ? "Недоступний для цієї камери. " + modelData.unavailable + "." : "Інший розмір картинки: камера перебудує відео, коротка пауза. «Авто» такий пресет не вибирає." }
     onTriggered: if (!off) videoPresets.chooseFor(presetMenu.channel, modelData.key)
    }
    onObjectAdded: function(index, object) { presetMenu.insertItem(index + 1, object) }
    onObjectRemoved: function(index, object) { presetMenu.removeItem(object) }
   }
   MenuSeparator { visible: presetMenu.channel >= 0 }
   // At the bottom, after «0», also in the simulation (owner, 2026-12-02): the presets and the «Авто» limits.
   MenuItem { objectName: "flightBarPresetSettings"; visible: presetMenu.channel >= 0; height: visible ? implicitHeight : 0; text: "⚙  Налаштування"; onTriggered: root.openPresets(presetMenu.channel, presetMenu.streamName) }
  }
  Rectangle { Layout.preferredWidth: 1; Layout.preferredHeight: 26; color: theme.hover }
  Info {
   objectName: "flightBarLink"
   compactCaption: false
   caption: "Зв’язок" + (root.linkKindLabel ? " · " + root.linkKindLabel : "")
   value: root.linkValue()
   level: root.linkLevel()
   onClicked: root.openConnection()
   PingGraph { objectName: "flightBarPingGraph"; visible: !root.compact; width: 96; height: 18; values: root.history.drone || [] }
   HoverHint { text: "Тип зв’язку, пінг до дрона і до сервера групи. Графік — пінг за останню хвилину: зелений до 100 мс, жовтий до 200 мс, червоний — більше або немає відповіді. Натисніть — графіки зв’язку." }
  }
  // «Обладнання» between «Зв’язок» and Starlink, in their style (owner, 2026-12-02): the hardware's state in a word.
  Info {
   objectName: "flightBarHardware"
   caption: "Обладнання"
   level: root.hardwareLevel()
   value: level === "problem" ? "не працює" : (level === "attention" ? "потребує уваги" : "усе працює")
   onClicked: root.openHardware()
   HoverHint { text: parent.level === "problem" ? "Обладнання: щось не працює. Натисніть, щоб побачити що." : (parent.level === "attention" ? "Обладнання: щось потребує уваги." : "Обладнання: усе працює. Натисніть, щоб побачити подробиці.") }
  }
  // «Пульт» is a line in «Обладнання» (owner, 2026-12-05 «менше кнопок»), no block of its own here.
  Info {
   objectName: "flightBarStarlinkStatus"
   readonly property bool known: typeof starlinkDish !== "undefined" && starlinkDish !== null
   readonly property var safety: known ? (starlinkDish.safety || ({})) : ({})
   visible: known && (root.dishShown || starlinkDish.available || safety.blocked === true)
   caption: "Starlink"
   value: safety.blocked === true ? safety.text
     : (root.starlinkText !== "" ? root.starlinkText : (known && starlinkDish.available ? (starlinkDish.status.stateText || "стан невідомий") : "антена не відповідає"))
       + (known && starlinkDish.available && safety.blocked !== true && (starlinkDish.quality || {}).pct !== undefined ? " · " + starlinkDish.quality.pct + "%" : "")
   level: safety.blocked === true ? "problem"
     : (root.starlinkText !== "" ? (root.starlinkText === "на зв’язку" ? "ready" : "attention") : (known && starlinkDish.available ? (starlinkDish.status.stateText === "на зв’язку" ? "ready" : "attention") : "unknown"))
   onClicked: root.openStarlink()
   HoverHint { text: "Стан антени Starlink і якість зв’язку за останню хвилину (100% — без втрат). Натисніть, щоб побачити графік і подробиці." }
  }

  Text {
   objectName: "flightBarSentence"
   visible: text !== ""
   text: root.sentence()
   color: root.linkLost ? theme.bad : theme.warn
   font.pixelSize: 14
   font.bold: true
   elide: Text.ElideRight
   horizontalAlignment: Text.AlignHCenter
   Layout.fillWidth: true
   Layout.leftMargin: 10
  }
  Item { visible: root.sentence() === ""; Layout.fillWidth: true }

  Text {
   objectName: "flightBarLowSpace"
   visible: dvrRuntime.lowSpace && !root.compact  // narrow: in the REC hint
   text: dvrRuntime.freeSpaceText
   color: root.amber
   font.pixelSize: 12
   font.bold: true
  }
  BarButton {
   objectName: "dvrToggle"
   enabled: dvrRuntime.recording || dvrRuntime.canStart
   text: dvrRuntime.recording ? "■ " + dvrRuntime.elapsedText : "● REC"
   font.bold: true
   // In the simulation REC is shown only: nothing is written.
   onClicked: setupSim.active ? setupSim.toggleRecording() : dvrRuntime.toggle()
   contentItem: Text { text: parent.text; font: parent.font; color: dvrRuntime.recording ? "white" : (parent.enabled ? root.red : root.sub); horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: dvrRuntime.recording ? theme.bad : (parent.hovered ? theme.hover : theme.surface2); border.color: dvrRuntime.recording ? root.red : theme.line }
   HoverHint { text: "Почати або зупинити запис відео (F9). " + dvrRuntime.freeSpaceText }
  }
  BarButton {
   objectName: "broadcastToggle"
   // Always beside REC (owner, 2026-12-02). LIVE is on air, "◉ …" means started and connecting, waiting
   // or retrying; without an address it is grey and opens the broadcast settings.
   readonly property bool ready: broadcastRuntime.destinationSet || broadcastRuntime.active
   enabled: !ready || broadcastRuntime.active || broadcastRuntime.canStart
   text: broadcastRuntime.streaming ? "◉ LIVE " + broadcastRuntime.elapsedText : (broadcastRuntime.active ? "◉ …" : "◉ LIVE")
   font.bold: true
   onClicked: !ready ? root.openBroadcastSettings() : (setupSim.active ? setupSim.toggleBroadcast() : broadcastRuntime.toggle())
   contentItem: Text { text: parent.text; font: parent.font; color: broadcastRuntime.streaming ? "white" : (broadcastRuntime.active ? root.amber : (parent.enabled && parent.ready ? root.green : root.sub)); horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: broadcastRuntime.streaming ? theme.ok : (parent.hovered ? theme.hover : theme.surface2); border.color: broadcastRuntime.streaming ? root.green : (broadcastRuntime.active ? root.amber : theme.line) }
   HoverHint { text: !parent.ready ? "Трансляцію ще не налаштовано. Натисніть — відкриються «Налаштування станції» → «Трансляція»: вставте адресу сервера (наприклад, rtmp://… з YouTube або Facebook). Решту станція підбере сама." : (broadcastRuntime.status !== "" ? broadcastRuntime.status + " " : "") + (broadcastRuntime.active ? "Бітрейт " + broadcastRuntime.bitrateText + ". Натисніть, щоб зупинити трансляцію." : "Почати трансляцію (" + broadcastRuntime.contentLabel + ") на " + broadcastRuntime.destinationMasked + ". Налаштування — «Налаштування станції» → «Трансляція».") }
  }
  Text {
   objectName: "broadcastNotice"
   visible: !root.compact && broadcastRuntime.status !== "" && !broadcastRuntime.streaming && (broadcastRuntime.statusLevel === "error" || broadcastRuntime.active)
   text: broadcastRuntime.status
   color: broadcastRuntime.statusLevel === "error" ? root.red : root.sub
   font.pixelSize: 12
   elide: Text.ElideRight
   Layout.maximumWidth: 240
  }
  // Setting up the flight screen (owner, 2026-12-05, option «А»): no panel over the video, the OSD settings sit
  // where «⚠ Втрачено» is in a flight (there is no drone to lose).
  BarButton {
   objectName: "setupOsd"
   visible: typeof setupSim !== "undefined" && setupSim !== null && setupSim.active
   text: root.compact ? "OSD" : "OSD, пресети, пороги"
   onClicked: root.openOsdSettings()
   HoverHint { text: "Розставити OSD, вибрати пресет, задати пороги попереджень." }
  }
  // «⚠ Втрачено» beside «⏏ Вийти» (owner, «Тести 2.0.49» test 16, option А): out of the preset menu, red,
  // the same confirmation. Not while setting up the flight screen: there is no drone (owner, 2026-12-05).
  BarButton {
   objectName: "flightBarLost"
   visible: !(typeof setupSim !== "undefined" && setupSim !== null && setupSim.active)
   text: root.compact ? "⚠" : "⚠ Втрачено"
   font.bold: true
   onClicked: root.lostRequested()
   contentItem: Text { text: parent.text; font: parent.font; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: parent.hovered ? Qt.darker(theme.bad, 1.2) : theme.bad; border.color: root.red }
   HoverHint { text: "Дрон втрачено: станція спершу перепитає, потім зупинить керування через станцію, запише останню точку, відправить камеру в архів і закриє їй доступ." }
  }
  // No flight-screen menu (owner, 2026-12-02): everything it held is on the screen; leaving is one button.
  BarButton {
   objectName: "flightBarLeave"
   readonly property bool sim: typeof setupSim !== "undefined" && setupSim !== null && setupSim.active
   text: root.compact ? "⏏" : "⏏ Вийти"
   onClicked: root.leaveFlight()
   contentItem: Text { text: parent.text; font: parent.font; color: theme.bad; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   HoverHint { text: parent.sim ? "Вийти з налаштувань екрана на головний екран." : "Відключити дрон і повернутися на головний екран. Якщо дрон заармлено — станція перепитає." }
  }
  BarButton {
   objectName: "flightBarHide"
   text: "▴"
   onClicked: root.hideRequested()
   HoverHint { text: "Сховати панель (F10). Відео займе весь екран." }
  }

 }
}
