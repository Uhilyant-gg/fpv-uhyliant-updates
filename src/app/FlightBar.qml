import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Static strip above the flight video. Only what matters in the air lives here:
// the vehicle, one link block, one flight-controller block, recording, menu, hide, exit.
// Everything set once (OSD, presets, streams) is in the menu; the silent preflight check's problems are on
// «Зв’язок» / «Обладнання».
Rectangle {
 Theme { id: theme }
 id: root
 // stream: 1 = the main camera's presets window, 2 = «Камера 2 · USB» in «Налаштування станції» → «Відеопотоки».
 signal openPresets(int stream, string name)
 signal openHardware()
 signal openConnection()
 signal openStarlink()
 // A click on the delay graph (owner 2026-12-16): «Графіки потоків», more charts of the streams.
 signal openCharts()
 // A message's own button in the message line's list (MessageLine.qml): its key.
 signal messageAction(string key)
 signal openBroadcastSettings()
 signal leaveFlight()
 signal hideRequested()
 // «Чистий екран» (H): the bar is shown only while the mouse is at the screen's edge; its ▾ brings the panels back.
 property bool cleanScreen: false
 // «⏏ Вийти»: Main.qml's flightCatcher lets its click through after closing the open windows (one click leaves).
 readonly property Item leaveButton: leaveButton
 signal moveToScreenRequested()  // the window to the next display (owner, 2026-12-06), as on the home screen
 property int screenCount: 1
 signal openHotkeys()  // «Гарячі клавіші» (owner 2026-12-11), also F1 / «?»
 signal openOsdSettings()  // setting up the flight screen: the station's OSD settings, over this screen
 property var telemetry: ({})
 property var video: ({})
 property string cameraName: ""
 property string presetName: ""
 // Another station of the group flies the camera (owner 2026-12-11): the presets are that station's; the reason why.
 property string readOnlyWhy: ""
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
 // Narrow screens keep the dots and values, without captions.
 readonly property bool compact: width < 1100
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 // One stream: one line in a readable size (owner 2026-12-10); several: one smaller line each.
 readonly property int rowFont: streamRows.length > 1 ? 13 : 15
 implicitHeight: Math.max(46, streamRows.length * (rowFont + 6) + 8)
 color: theme.surface
 border.color: theme.line

 function fresh(field) {
  return telemetry.connected === true && (telemetry.freshness || {})[field] !== false &&
    telemetry[field] !== undefined && telemetry[field] !== null && telemetry[field] !== ""
 }
 // «Зв’язок»: the worst of the link's lines in its panel (owner, 2026-12-05); the delays when all is well.
 ConnectionCheck { id: connectionCheck; video: root.video; transport: root.mainTransport; lost: root.linkLost; lostSeconds: root.linkLostSeconds }
 function linkValue() {
  if (preflightLink.length && rank(problemsLevel(preflightLink)) >= rank(connectionCheck.level)) return problemShort(worstProblem(preflightLink))
  if (connectionCheck.level !== "ready") return connectionCheck.reason
  var parts = []
  parts.push("дрон " + (root.droneMs >= 0 ? root.droneMs + " мс" : "—"))
  if (root.compact) return parts[0]  // narrow: the drone only, the server in «Зв’язок»
  var server = typeof groupServer !== "undefined" && groupServer ? groupServer.serverPingMs : -1
  if (server === 0) parts.push("сервер тут")
  else if (server > 0) parts.push("сервер " + server + " мс")
  else if (server === -2) parts.push("сервер не відповідає")
  return parts.join(" · ")
 }
 function linkLevel() { return root.worse(connectionCheck.level, root.problemsLevel(root.preflightLink)) }
 // The silent check at «Почати політ» (preflight_check.py): no window (owner, 2026-12-08), each problem it found is
 // on «Зв’язок» (link, Starlink) or «Обладнання» (battery, GPS) with its reason until the flight ends or it clears.
 readonly property bool preflightKnown: typeof preflightCheck !== "undefined" && preflightCheck !== null
 readonly property var preflightLink: preflightKnown ? (preflightCheck.problems, preflightCheck.problemsFor("link")) : []
 readonly property var preflightHardware: preflightKnown ? (preflightCheck.problems, preflightCheck.problemsFor("hardware")) : []
 // The one scale of severity lives in Theme (ready < busy < unknown < attention < problem).
 function rank(level) { return theme.rank(level) }
 function worse(a, b) { return theme.worse(a, b) }
 function problemsLevel(list) { var out = "ready"; for (var i = 0; i < list.length; i++) out = worse(out, list[i].level || "attention"); return out }
 function problemText(p) { return p.label + ": " + p.text }
 // The bar's one line: only the facts («GPS: немає фіксу»); the whole cause stays in the hover hint and the panels.
 function problemShort(p) { return p["short"] || problemText(p) }
 function worstProblem(list) { var out = list[0]; for (var i = 1; i < list.length; i++) if (rank(list[i].level) > rank(out.level)) out = list[i]; return out }
 function problemsText(list) { var out = []; for (var i = 0; i < list.length; i++) out.push(problemText(list[i])); return out.join("; ") }
 // «Заборона арму» (arm_block.py, owner 2026-12-08): a critical problem = red «Обладнання» with «ARM заборонено: …».
 readonly property string armBlocked: typeof armBlock !== "undefined" && armBlock !== null ? armBlock.reason : ""
 readonly property bool armHeldByStation: typeof cameraAgent !== "undefined" && cameraAgent !== null && cameraAgent.enabled === true
 // The dish's own tile: an update / a reboot is a process, not a fault («в процесі», blue), a dish asking for a restart
 // is yellow, a failed update is red.
 function dishBanLevel(reason) { return reason === "faulted" ? "problem" : (reason === "reboot-required" ? "attention" : "busy") }
 function armText() { return "ARM заборонено: " + armBlocked }
 // On the tile only what blocks it, in one word («Відео втрачено», «Батарея»; «ARM заборонено» is the chip beside); the whole reason is the first line of
 // «Обладнання» and the hint (owner 2026-12-09: «не видно тексту попередження»).
 function armShort() { var head = armBlocked.split(":")[0].trim(); return head.charAt(0).toUpperCase() + head.slice(1) }
 // Only the dish's update ban blocks (arm_block.zone «starlink»): «Обладнання» and «Зв’язок» stay as they are, the ban
 // is told once in the message line and in the «Starlink» window (audit 2026-12-19: one event, one place).
 readonly property bool armByDishOnly: typeof armBlock !== "undefined" && armBlock !== null && armBlock.zone === "starlink"
 // The camera the station itself restarts (zone «restart»): ARM is held, but it is a process, not a fault (blue).
 readonly property bool armByRestart: typeof armBlock !== "undefined" && armBlock !== null && armBlock.zone === "restart"
 readonly property bool armShownOnHardware: armBlocked !== "" && !armByDishOnly
 function hardwareLevel() { return armByRestart ? worse("busy", problemsLevel(preflightHardware)) : armShownOnHardware ? "problem" : worse(hardwareCheck.level, problemsLevel(preflightHardware)) }
 // The block's word: the check's own reason, or what the preflight found when that is worse.
 function hardwareValue() {
  if (armShownOnHardware) return armShort()
  if (preflightHardware.length && rank(problemsLevel(preflightHardware)) >= rank(hardwareCheck.level)) return problemShort(worstProblem(preflightHardware))
  return hardwareCheck.reason
 }
 // A drone without a flight-controller link is not a fault until its data has been seen in this flight.
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 // The flight controller's data arrive now; only the old ones kept (marked stale) are not data.
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale"
 // What is missing, said in words (nothing when everything works).
 // The flight screen's messages from Main.qml (FlightMessages.qml): shown in the message line, never over the video.
 property var messages: []
 // The bar's own windows, for the flight screen's one «click outside / Esc closes» (FlightCatcher.qml).
 readonly property var menus: [messageLine.listPopup]
 function sentence() {
  // Setting up the flight screen there is no drone on purpose: nothing to reconnect (the corner note says so).
  if (typeof setupScreen !== "undefined" && setupScreen !== null && setupScreen.active) return ""
  // The station's own camera reboot: «Камера перезавантажується · ~N с» says it (FlightMessages), not a lost link.
  // The video comes back first, the controller's data (the camera's agent) a little later: still that restart, not a
  // new trouble (bench 2.1.45, bug 1: yellow «Немає ні відео, ні даних» after the picture was back).
  if (root.restarting) return ""
  var videoOk = !linkLost && video.state === "playing"
  var fcOk = root.fcLive
  if (!videoOk && fcOk) return "Відео немає, дані польотника є · чекаю відео"
  if (!videoOk && !fcOk) return fcSeen ? "Немає ні відео, ні даних польотника · відновлюю зв’язок" : "Відео немає · відновлюю зв’язок"
  if (videoOk && !fcOk && fcSeen) return "Відео є, даних польотника немає"
  return ""
 }
 // The station itself restarts the flown camera (from the command until it is back, camera_journal): a process, not a
 // fault; one that does not come back in time is told in red as any other loss.
 readonly property bool restarting: typeof linkMonitor !== "undefined" && linkMonitor !== null && (linkMonitor.rebooting === true || linkMonitor.cameraRestarting === true)
 // The delay to the drone over the chosen link (ms), -1 unknown.
 readonly property int droneMs: linkStatus.state === "available" && linkStatus.latencyMs !== null && linkStatus.latencyMs !== undefined ? Number(linkStatus.latencyMs)
   : (linkStatus.label && /^(\d+) мс/.test(linkStatus.label) ? Number(/^(\d+)/.exec(linkStatus.label)[1]) : -1)
 // The main stream and every stream open in a window: one row each.
 function codecName(c) {
  var t = String(c || "").toLowerCase().replace(/[^a-z0-9]/g, "")
  return t === "h265" || t === "hevc" ? "H.265" : t === "h264" || t === "avc" ? "H.264" : ""
 }
 readonly property var streamRows: {
  var rows = [{number: 1, channel: 0, name: "Кам 1", fps: linkFps, kbps: bitrateKbps, main: true, transport: mainTransport}]
  var known = typeof extraWindows !== "undefined" && extraWindows
  var wins = known ? extraWindows.windows : []
  var sources = known ? extraWindows.sources : []
  for (var i = 0; i < wins.length; i++) {
   var win = wins[i]
   if (!win.open || win.kind !== "video") continue
   var channel = win.channel === undefined ? -1 : win.channel
   rows.push({number: win.number || (i + 2), channel: channel, name: win.name || "", fps: win.fps || 0, kbps: win.kbps || 0, main: false, transport: win.transport || ""})
  }
  return rows
 }
 // The last minute of the link, once a second: the bar's ping graph and the «Зв’язок» charts.
 property var history: ({})
 property int outages: 0
 onLinkLostChanged: if (linkLost) outages++
 function push(list, value) { var out = (list || []).slice(Math.max(0, (list || []).length - 59)); out.push(value); return out }
 Timer {
  interval: 1000; repeat: true; running: root.visible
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
 // «Обладнання»: the worst of the very lines the panel shows (owner, 2026-12-05: «усе працює» over a red line).
 HardwareCheck { id: hardwareCheck; video: root.video; telemetry: root.telemetry }
 // The group server's delay: looked at every 5 s while the bar is shown.
 Timer { interval: 5000; repeat: true; triggeredOnStart: true; running: root.visible && typeof groupServer !== "undefined" && groupServer !== null; onTriggered: groupServer.measurePing() }
 // A bitrate as it reads (E3822A 2026-12-16: «0,0 Мбіт/с» while 30 kbit/s came in looked like «nothing»): from 1 Mbit/s in Mbit/s, under it in kbit/s.
 // A row's value by its level (link_watch's verdicts): as all is well, amber, red.
 function levelColor(level) { return level === "bad" ? root.red : (level === "warn" ? theme.warn : root.fg) }
 function rate(kbps) { var k = Math.round(Number(kbps) || 0); return k >= 1000 ? (k / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" : k + " кбіт/с" }
 readonly property real bitrateKbps: typeof linkDoctor !== "undefined" && linkDoctor && linkDoctor.details ? Number(linkDoctor.details.kbps || 0) : 0
 // The last minute of the link (link_watch.py), the same the «Зв’язок» window draws.
 readonly property var watchGraph: typeof linkWatch !== "undefined" && linkWatch !== null ? (linkWatch.graph || ({})) : ({})
 readonly property bool dishShown: linkKind === "starlink" && typeof starlinkDish !== "undefined" && starlinkDish !== null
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
 // The three state tiles (Зв’язок, Starlink, Обладнання) are one size whatever they say (owner 2026-12-16: «зменш
 // розміри плиток, зроби їх однаковими по розміру»): the caption above, the value under it cut with «…» inside the
 // tile — the whole text in the tile's hint — and a «(+N)» of more problems always seen.
 readonly property int tileWidth: compact ? 128 : 184
 readonly property int tileHeight: theme.target
 component Info: Button {
  id: info
  property string caption: ""
  property string value: ""
  property color dot: "transparent"
  property string level: ""
  // Narrow screens: the word of what it is beside its coloured state, the value in the hint and the panel.
  property bool compactCaption: true
  default property alias extra: extraSlot.data
  // «(+N)» / « · N с» at the end of the value: never cut away.
  readonly property var parts: {
   var m = /^(.*?)((?: \(\+\d+\))|(?: · \d+ с))$/.exec(info.value)
   return m ? [m[1], m[2]] : [info.value, ""]
  }
  readonly property string shown: root.compact && info.compactCaption ? info.caption : info.parts[0]
  // What did not fit, said whole at the end of the tile's hint (the hints below end with it).
  readonly property string cutText: captionText.truncated || valueText.truncated ? " Повністю: " + info.caption + " — " + info.value + "." : ""
  implicitWidth: root.tileWidth
  implicitHeight: root.tileHeight
  Layout.preferredWidth: root.tileWidth
  Layout.preferredHeight: root.tileHeight
  Layout.maximumWidth: root.tileWidth
  Layout.minimumWidth: root.tileWidth
  leftPadding: 6; rightPadding: 6; topPadding: 2; bottomPadding: 2
  flat: true
  background: Rectangle { radius: 7; color: info.hovered ? theme.surface2 : "transparent"; border.color: info.hovered ? theme.line : "transparent" }
  contentItem: RowLayout {
   spacing: 5
   PlainText { visible: info.level !== ""; text: theme.stateIcon(info.level); color: theme.stateColor(info.level); font.pixelSize: 14; font.bold: true }
   ColumnLayout {
    spacing: 0
    Layout.fillWidth: true
    PlainText { id: captionText; visible: !root.compact; text: info.caption; color: root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
    RowLayout {
     spacing: 0
     Layout.fillWidth: true
     PlainText { id: valueText; objectName: "infoValue"; text: info.shown; color: root.fg; font.pixelSize: 13; font.bold: true; font.features: { "tnum": 1 }; elide: Text.ElideRight; Layout.fillWidth: true; Layout.maximumWidth: Math.ceil(valueFull.advanceWidth) + 1 }
     // The value's whole width (a Text's own implicit width follows its elided width): «(+N)» right after it.
     TextMetrics { id: valueFull; font: valueText.font; text: valueText.text }
     PlainText { objectName: "infoTail"; visible: text !== "" && info.shown === info.parts[0]; text: info.parts[1]; color: root.fg; font.pixelSize: 13; font.bold: true; font.features: { "tnum": 1 } }
     Item { Layout.fillWidth: true }
    }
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
     height: root.rowFont + 5
     // Camera 2 (the USB camera's own stream, channel 1) has its own presets (owner 2026-12-16): secondPresets.
     readonly property bool second: modelData.channel === 1
     readonly property bool secondKnown: typeof secondPresets !== "undefined" && secondPresets !== null
     readonly property bool camera: modelData.channel === 0 || (row.second && row.secondKnown && secondPresets.available)
     readonly property bool auto: row.second ? (row.secondKnown && secondPresets.auto) : (videoPresets.label, videoPresets.autoFor(modelData.channel))
     // Its own delay now and its losses (link_watch: «ping» camera 1, «ping2» camera 2), by the chain's thresholds.
     readonly property var delay: root.watchGraph[row.second ? "ping2" : "ping"] || ({})
     readonly property var lossNow: root.watchGraph[row.second ? "loss2" : "loss"] || ({})
     readonly property var delayMs: row.delay.now === null || row.delay.now === undefined ? null : Number(row.delay.now)
     readonly property string delayLevel: row.lostNow ? "bad" : (row.delayMs === null ? "" : (row.delay.level || ""))
     readonly property string lossLevel: row.lossNow.now === null || row.lossNow.now === undefined ? "" : (row.lossNow.level || "")
     // Camera 2's stream asked for and not coming, or paused for the main video (decision A): its numbers amber.
     readonly property bool secondLagging: row.second && typeof cameraPip !== "undefined" && cameraPip !== null && cameraPip.lagging === true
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
     background: Rectangle { radius: 4; color: row.hovered ? theme.surface2 : (row.keys && root.streamRows.length > 1 ? theme.okTint : "transparent"); border.color: row.keys && root.streamRows.length > 1 ? theme.ok : "transparent" }
     // The codec, the size, the tunnel and the delay live in the hint (owner 2026-12-10: the row is preset · frames · Mbit/s).
     readonly property string presetName: !row.camera ? "" : (row.second ? (secondPresets.shortLabel || "") : ((videoPresets.label, videoPresets.shortLabelFor(modelData.channel)) || ""))
     // The camera does not hold that preset (its agent is silent, owner 2026-12-11): amber, the reason in the hint.
     readonly property string presetOff: row.camera && typeof videoPresets.notAppliedFor === "function" ? ((videoPresets.label, videoPresets.notAppliedFor(modelData.channel)) || "") : ""
     readonly property string codec: root.codecName(row.now.codec) || (modelData.main ? (root.codecName(((typeof linkDoctor !== "undefined" && linkDoctor ? linkDoctor.details : null) || {}).codec) || root.codecName((root.video || {}).codec)) : "")
     readonly property string tunnel: root.linkKind === "cloud" ? (root.linkKindLabel.replace(/^Через\s+/, "") || "тунель") : ""
     // Owner (2026-12-10): only what matters — preset · frames · Mbit/s, readable; colour only when something is wrong.
     // The codec, the size, the delay and the tunnel are in the hint.
     readonly property bool lostNow: modelData.main && root.linkLost && !root.restarting
     contentItem: RowLayout {
      spacing: 7
      Rectangle {
       // The camera's number only when there is more than one stream.
       objectName: "flightBarStreamBadge" + modelData.number
       visible: root.streamRows.length > 1
       Layout.preferredWidth: 16; Layout.preferredHeight: 15; radius: 4
       // Camera 1 keeps its green, camera 2 is blue (owner 2026-12-16): the same colour as its chart lines.
       color: row.second ? theme.cam2Tint : (modelData.main ? theme.cam1Tint : theme.hover)
       border.color: row.second ? theme.cam2Line : "transparent"
       PlainText { anchors.centerIn: parent; text: modelData.number; color: row.second ? theme.cam2Text : root.fg; font.pixelSize: 10; font.bold: true }
      }
      PlainText { objectName: "flightBarStreamPreset" + modelData.number; visible: row.presetName !== ""; text: row.presetName + (row.presetOff !== "" ? " ⚠" : ""); color: row.presetOff !== "" ? theme.warn : (row.second ? theme.cam2Text : root.fg); font.pixelSize: root.rowFont; font.bold: true; elide: Text.ElideRight; Layout.maximumWidth: 150 }
      PlainText { visible: row.presetName !== ""; text: "·"; color: root.sub; font.pixelSize: root.rowFont }
      PlainText { objectName: "flightBarStreamFps" + modelData.number; text: modelData.fps > 0 ? modelData.fps + " к/с" : "— к/с"; color: row.lostNow ? root.red : (row.fpsOff || row.secondLagging ? theme.warn : root.fg); font.pixelSize: root.rowFont; font.bold: true; font.features: { "tnum": 1 } }
      PlainText { text: "·"; color: root.sub; font.pixelSize: root.rowFont }
      PlainText { objectName: "flightBarStreamKbps" + modelData.number; text: modelData.kbps > 0 ? root.rate(modelData.kbps) : "— Мбіт/с"; color: row.lostNow ? root.red : (row.kbpsOff || row.kbpsLost || row.secondLagging ? theme.warn : root.fg); font.pixelSize: root.rowFont; font.bold: true; font.features: { "tnum": 1 }
       HoverHint {
        delay: 400
        text: (modelData.kbps > 0 ? "До станції доходить " + root.rate(modelData.kbps) : "Відео зараз не доходить")
            + (row.sentKbps > 0 ? "; камера шле " + root.rate(row.sentKbps) + (row.kbpsLost ? " — втрачається " + Math.round(100 - 100 * modelData.kbps / row.sentKbps) + "%, дивіться «Зв’язок»." : " — втрат немає.")
            : (row.camera && modelData.channel === 0 ? "; скільки шле камера, станція ще не прочитала (стара прошивка або камера не відповідає)." : "."))
       }
      }
      // Its own delay now (owner 2026-12-16): «30 к/с · 4,3 Мбіт/с · 45 мс», amber / red by the chain's thresholds.
      PlainText { text: "·"; color: root.sub; font.pixelSize: root.rowFont }
      PlainText {
       objectName: "flightBarStreamDelay" + modelData.number
       readonly property string level: row.delayLevel
       text: row.lostNow ? "обрив" : (row.delayMs === null ? "— мс" : Math.round(row.delayMs) + " мс")
       color: root.levelColor(level)
       font.pixelSize: root.rowFont; font.bold: true; font.features: { "tnum": 1 }
       HoverHint { delay: 400; text: "Пінг до дрона для цього потоку" + (row.second ? " (той самий шлях + його власна нерівність)" : "") + ": ≤100 мс зелений · ≤200 жовтий · вище червоний." }
      }
      // Its losses only when they are a problem (≥3 % amber, ≥10 % red).
      PlainText {
       objectName: "flightBarStreamLoss" + modelData.number
       readonly property string level: row.lossLevel
       visible: level === "warn" || level === "bad"
       text: "втрати " + String(Math.round(Number(row.lossNow.now || 0) * 10) / 10).replace(".", ",") + " %"
       color: root.levelColor(level)
       font.pixelSize: root.rowFont; font.bold: true; font.features: { "tnum": 1 }
      }
      // Video always over UDP; «TCP» only when UDP does not get through and the spare way plays (owner, 2026-12-04).
      PlainText {
       objectName: "flightBarTcp" + modelData.number
       visible: modelData.transport === "tcp"
       text: "TCP"; color: theme.warn; font.pixelSize: root.rowFont; font.bold: true; font.family: theme.mono
       HoverHint { delay: 400; text: "UDP не проходить, тому відео йде запасним способом, по TCP: затримка більша, при втратах картинка може зависати. Що робити — у «Зв’язок»." }
      }
     }
     onClicked: { if (root.readOnlyWhy !== "") return; presetMenu.channel = row.camera ? modelData.channel : -1; presetMenu.streamName = modelData.name; presetMenu.popup(row, 0, row.height) }
     // Under the Mbit/s's own hint (owner, 2.0.45 tests: a hint on top took the mouse from them).
     HoverHint { z: -1; delay: 800; objectName: "flightBarStreamHint" + modelData.number
      text: "Кам " + modelData.number + (row.camera ? ": пресет «" + (row.presetName || "Як у камері") + "»" + (row.presetOff !== "" ? " — " + row.presetOff : "")
        + (row.now.size ? " · розмір " + row.now.size.replace("x", "×") : "")
        + (row.codec ? " · кодек " + row.codec : "")
        + (root.droneMs >= 0 ? " · пінг до дрона " + root.droneMs + " мс" : "")
        + (root.linkKind !== "" ? (row.tunnel !== "" ? " · канал зашифровано (" + row.tunnel + ")" : " · канал не зашифровано (зашифрований — через WireGuard)") : "")
        + "; кадри й бітрейт — як приходять зараз"
        + (row.sizeOff || row.fpsOff || row.kbpsOff ? "; жовте камера тримає інакше, ніж у пресеті («" + (row.want.name || "") + "»: " + (row.want.size || "").replace("x", "×") + " · " + (row.want.fps || "") + " к/с · " + ((row.want.bitrateKbps || 0) / 1024).toFixed(1).replace(".", ",") + " Мбіт/с)" + (row.want.heldWhy ? " — " + row.want.heldWhy : "") : "")
        + (row.sentKbps > 0 ? "; камера шле " + root.rate(row.sentKbps) + ", доходить " + root.rate(modelData.kbps) + (row.kbpsLost ? " (втрачається " + Math.round(100 - 100 * modelData.kbps / row.sentKbps) + "% — дивіться «Зв’язок»)" : "") : "")
        + (root.readOnlyWhy !== "" ? ". Пресет змінити звідси не можна. " + root.readOnlyWhy : ". Натисніть, щоб вибрати пресет." + (row.keys ? " Клавіші 1…0 — пресети" + (row.auto ? "" : ", − / + — бітрейт на крок") + " (цей потік на весь екран)." : "")) : ": якість цього потоку станція змінювати не може (прошивка камери не дає).") }
    }
   }
  }
  // One preset line of the menu (owner 2026-12-17: «модернізуй під наш стиль»): [key] name …… size · fps · Mbit/s ✓,
  // the preset in use on its camera's tint with its colour's line, in the approved windows' look (Theme win*).
  component PresetRow: MenuItem {
   id: prow
   property string key: ""
   property string title: ""
   property string details: ""
   property bool chosen: false
   property bool off: false
   property bool heavy: false
   readonly property color camLine: theme.camLine(presetMenu.second ? 2 : 1)
   readonly property color camTint: presetMenu.second ? theme.cam2Tint : theme.cam1Tint
   text: title + (details !== "" ? ": " + details : "")
   leftPadding: 10; rightPadding: 10; topPadding: 7; bottomPadding: 7
   font.family: theme.font; font.pixelSize: 14
   background: Rectangle {
    implicitHeight: 38
    radius: 8
    color: prow.chosen ? prow.camTint : (prow.highlighted && !prow.off ? theme.winTile : "transparent")
    border.width: prow.chosen ? 1 : 0
    border.color: prow.camLine
   }
   contentItem: RowLayout {
    spacing: 10
    Rectangle {
     visible: prow.key !== ""
     implicitWidth: 24; implicitHeight: 24; radius: 6
     color: prow.chosen ? prow.camLine : theme.winTile
     border.width: 1; border.color: prow.chosen ? prow.camLine : theme.winBorderStrong
     PlainText { anchors.centerIn: parent; text: prow.key; color: prow.chosen ? "#ffffff" : theme.winText2; font.family: theme.mono; font.pixelSize: 13; font.bold: true }
    }
    PlainText {
     text: prow.title
     Layout.preferredWidth: 112
     color: prow.off ? theme.winMuted : theme.winText
     font.family: theme.font; font.pixelSize: 14; font.weight: prow.chosen ? Font.DemiBold : Font.Normal
    }
    PlainText {
     objectName: "flightBarPresetDetails" + prow.key
     text: prow.details
     Layout.fillWidth: true
     horizontalAlignment: Text.AlignRight
     wrapMode: Text.WordWrap
     color: prow.off ? theme.winMuted : theme.winText2
     font.family: theme.font; font.pixelSize: 13; font.features: { "tnum": 1 }
    }
    PlainText {
     visible: prow.off || prow.heavy
     text: "⚠"; color: prow.off ? theme.caution : theme.winWarnText; font.pixelSize: 13
    }
    PlainText {
     Layout.preferredWidth: 14
     text: prow.chosen ? "✓" : ""; color: prow.camLine; font.pixelSize: 15; font.bold: true
     horizontalAlignment: Text.AlignHCenter
    }
   }
  }
  Menu {
   id: presetMenu
   objectName: "flightBarPresetMenu"
   // A click outside closes the list and does nothing else (owner 2.1.14).
   modal: true; dim: false
   padding: 6
   background: Rectangle { implicitWidth: 540; color: theme.winBg; border.color: theme.winBorderStrong; radius: 12 }
   property int channel: 0
   property string streamName: ""
   // Camera 2's own menu (owner 2026-12-16): the same ladder, its own frames and picture, its «Авто» sharing the link.
   readonly property bool second: channel === 1 && typeof secondPresets !== "undefined" && secondPresets !== null
   // Both cameras' menus end with their own «Налаштування пресетів» (a stream without presets has none).
   readonly property bool hasSettings: channel === 0 || second
   property var items: []
   property bool auto: false
   // «Авто 1» and «Авто 2» (owner 2026-12-17): {key, title, details, chosen}, each with its own bitrate limits.
   property var autoRows: []
   function mbps(kbps) { return (Math.round(kbps / 102.4) / 10).toString().replace(".", ",") }
   // The preset in use says the frames the camera really gives when they differ («60 к/с (камера дає 30)»).
   function brief(p) { return (p.size || "").replace("x", "×") + " · " + p.fps + " к/с" + (p.givenFps > 0 ? " (камера дає " + p.givenFps + ")" : "") + " · " + mbps(p.bitrateKbps) + " Мбіт/с" }
   // Only the preset in use is marked (one ✓): the marks come from the station, not from clicks.
   function refresh() {
    if (channel < 0) { items = []; auto = false; autoRows = []; return }
    if (second) {
     items = secondPresets.presets
     auto = secondPresets.auto
     autoRows = secondPresets.autoRows
     return
    }
    items = videoPresets.presetsFor(channel)
    auto = videoPresets.autoFor(channel)
    autoRows = videoPresets.autoRowsFor(channel)
   }
   function pick(key) { if (second) secondPresets.choose(key); else videoPresets.chooseFor(channel, key) }
   onAboutToShow: refresh()
   Connections { target: videoPresets; function onChanged() { if (presetMenu.visible) presetMenu.refresh() } }
   Connections { target: typeof secondPresets !== "undefined" ? secondPresets : null; function onChanged() { if (presetMenu.visible) presetMenu.refresh() } }
   // Whose presets these are: the stream's badge in its camera's colour (1 green, 2 blue) and its name.
   MenuItem {
    objectName: "flightBarPresetHeader"
    enabled: false
    leftPadding: 10; rightPadding: 10; topPadding: 6; bottomPadding: 8
    background: Item { implicitHeight: 34 }
    contentItem: RowLayout {
     spacing: 8
     Rectangle {
      implicitWidth: 22; implicitHeight: 22; radius: 6
      color: presetMenu.second ? theme.cam2Tint : theme.cam1Tint
      border.color: theme.camLine(presetMenu.second ? 2 : 1)
      PlainText { anchors.centerIn: parent; text: presetMenu.second ? "2" : "1"; color: presetMenu.second ? theme.cam2Text : theme.winText; font.pixelSize: 12; font.bold: true }
     }
     PlainText {
      objectName: "flightBarPresetTitle"
      text: presetMenu.channel < 0 ? "Якість потоку" : (presetMenu.second ? "Камера 2 · USB" : "Камера 1")
      color: presetMenu.second ? theme.cam2Text : theme.winText
      font.family: theme.font; font.pixelSize: 15; font.weight: Font.DemiBold
     }
     PlainText { text: presetMenu.channel >= 0 ? "пресет відео" : ""; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; Layout.fillWidth: true }
    }
   }
   PresetRow {
    readonly property var row: presetMenu.autoRows[0] || ({})
    objectName: "flightBarPresetAuto"
    key: presetMenu.channel >= 0 ? "1" : ""
    title: presetMenu.channel >= 0 ? (row.title || "Авто 1") : "Прошивка камери не дає змінювати якість"
    details: presetMenu.channel >= 0 ? (row.details || "") : ""
    chosen: presetMenu.channel >= 0 && !!row.chosen
    enabled: presetMenu.channel >= 0
    onTriggered: presetMenu.pick("1")
   }
   PresetRow {
    readonly property var row: presetMenu.autoRows[1] || ({})
    objectName: "flightBarPresetAuto2"
    visible: presetMenu.channel >= 0
    height: visible ? implicitHeight : 0
    key: "2"
    title: row.title || "Авто 2"
    details: row.details || ""
    chosen: !!row.chosen
    onTriggered: presetMenu.pick("2")
   }
   Instantiator {
    model: presetMenu.items
    delegate: PresetRow {
     id: presetItem
     required property var modelData
     // A preset this camera cannot take (the thermal camera: over 3 Mbit/s) is grey with ⚠ and says why.
     objectName: "flightBarPreset" + modelData.key
     key: modelData.key
     title: modelData.name
     details: presetMenu.brief(modelData)
     chosen: !!modelData.active
     off: !!modelData.unavailable
     heavy: !!modelData.heavy
     HoverHint { delay: 300; visible: presetItem.off || !!modelData.heavy || !!modelData.nearest; text: presetItem.off ? "Недоступний для цієї камери. " + modelData.unavailable + "." : (modelData.nearest ? "Старіша прошивка камери: " + modelData.nearest + "." : "Інший розмір картинки: камера перебудує відео, коротка пауза. «Авто» такий пресет не вибирає.") }
     onTriggered: if (!off) presetMenu.pick(modelData.key)
    }
    // After the header, «Авто 1» and «Авто 2».
    onObjectAdded: function(index, object) { presetMenu.insertItem(index + 3, object) }
    onObjectRemoved: function(index, object) { presetMenu.removeItem(object) }
   }
   MenuSeparator {
    visible: presetMenu.channel >= 0
    contentItem: Rectangle { implicitHeight: 1; color: theme.winBorder }
   }
   // At the bottom, after the presets (owner, 2026-12-02): «Налаштування станції» → «Відеопотоки», the station's one
   // set of presets for every camera (owner 2026-12-17).
   MenuItem {
    id: presetSettings
    objectName: "flightBarPresetSettings"
    visible: presetMenu.hasSettings
    height: visible ? implicitHeight : 0
    text: "Налаштування пресетів"
    leftPadding: 10; rightPadding: 10; topPadding: 7; bottomPadding: 7
    background: Rectangle { implicitHeight: 36; radius: 8; color: presetSettings.highlighted ? theme.winTile : "transparent" }
    contentItem: RowLayout {
     spacing: 10
     PlainText { Layout.preferredWidth: 24; horizontalAlignment: Text.AlignHCenter; text: "⚙"; color: theme.winText2; font.pixelSize: 15 }
     PlainText { text: presetSettings.text; color: theme.winText; font.family: theme.font; font.pixelSize: 14; Layout.fillWidth: true }
     PlainText { text: "›"; color: theme.winMuted; font.pixelSize: 16 }
    }
    onTriggered: root.openPresets(presetMenu.second ? 2 : 1, presetMenu.streamName)
   }
  }
  // Right of the preset (owner 2026-12-10, in place of the two strips under «Зв’язок»): the delay's last minute as a
  // line and the delay right now, lit at once when it jumps above its normal (LatencyPulse.qml); a click = «Зв’язок».
  LatencyPulse {
   objectName: "flightBarLatency"
   Layout.alignment: Qt.AlignVCenter
   // The bar's full height (owner 2026-12-11 «збільш його розмір»); narrow bar: the number only, a little smaller.
   Layout.preferredWidth: implicitWidth; Layout.minimumWidth: 90; Layout.fillHeight: true; Layout.topMargin: 4; Layout.bottomMargin: 4
   graph: root.watchGraph
   series: "ping"
   // Only the graph (owner 2026-12-16): each row says its own delay now; a narrow bar gets a shorter line.
   lineWidth: root.compact ? 100 : 180
   TapHandler { onTapped: root.openCharts() }
  }
  // The message line (owner 2026-12-16): what the banners over the video said, plus what is missing (sentence()),
  // the most serious first. It takes the room left and gives it up first on a narrow bar.
  MessageLine {
   id: messageLine
   Layout.fillWidth: true
   Layout.minimumWidth: 0
   Layout.leftMargin: 6
   Layout.rightMargin: 6
   Layout.alignment: Qt.AlignVCenter
   onActionRequested: function (key) { root.messageAction(key) }
   items: (root.sentence() !== "" ? [{key: "sentence", level: root.linkLost ? "bad" : "warn", text: root.sentence(), detail: ""}] : []).concat(root.messages || [])
  }

  // The states on the right, just left of REC (owner 2026-12-10/11: «обладнання, зв’язок і старлінк перемісти в
  // правий край панелі», «лівіше від кнопки запису»): Зв’язок, Starlink, Обладнання. «Пульт» is a line in «Обладнання».
  Info {
   id: linkInfo
   objectName: "flightBarLink"
   compactCaption: false
   caption: "Зв’язок" + (root.linkKindLabel ? " · " + root.linkKindLabel : "")
   value: root.linkValue()
   level: root.linkLevel()
   onClicked: root.openConnection()
   HoverHint { text: (connectionCheck.reasons.length ? "Зараз: " + connectionCheck.reasons.join("; ") + ". " : "") + (root.preflightLink.length ? "Перевірка перед польотом: " + root.problemsText(root.preflightLink) + ". " : "") + "Тип зв’язку, пінг до дрона і до сервера групи. Затримка за останню хвилину — графік біля пресета. Натисніть — графіки зв’язку." + linkInfo.cutText }
  }
  Info {
   id: starlinkStatus
   objectName: "flightBarStarlinkStatus"
   readonly property bool known: typeof starlinkDish !== "undefined" && starlinkDish !== null
   readonly property var safety: known ? (starlinkDish.safety || ({})) : ({})
   visible: known && (root.dishShown || starlinkDish.available || safety.blocked === true)
   caption: "Starlink"
   value: safety.blocked === true ? (safety["short"] || safety.text)
     : (known && starlinkDish.available ? (starlinkDish.status.stateShort || starlinkDish.status.stateText || "стан невідомий") : "антена не відповідає")
       + (known && starlinkDish.available && safety.blocked !== true && (starlinkDish.quality || {}).pct !== undefined ? " · " + starlinkDish.quality.pct + "%" : "")
   level: safety.blocked === true ? root.dishBanLevel(safety.reason)
     : (known && starlinkDish.available ? (starlinkDish.status.stateText === "на зв’язку" ? "ready" : "attention") : "unknown")
   onClicked: root.openStarlink()
   // The hint is a child of the block, not the block itself: its own properties are named through its id
   // (2.1.2: «ReferenceError: safety is not defined»).
   HoverHint { text: (starlinkStatus.safety.blocked === true && starlinkStatus.safety.text ? starlinkStatus.safety.text + ": зліт заборонено. " : "") + "Стан антени Starlink і якість зв’язку за останню хвилину (100% — без втрат). Натисніть, щоб побачити графік і подробиці." + starlinkStatus.cutText }
  }
  // «ARM заборонено» (arm_block): ONE chip for every reason, beside the three tiles and never painting them (audit
  // 2026-12-19). Red when the station really holds the switch, amber when it cannot (a radio wired straight to the
  // flight controller), blue while only the dish's update forbids it.
  Item {
   id: armChip
   objectName: "flightBarArmChip"
   visible: root.armBlocked !== ""
   readonly property string level: root.armByDishOnly || root.armByRestart ? (root.armHeldByStation ? "busy" : "attention") : (root.armHeldByStation ? "problem" : "attention")
   Layout.preferredWidth: armChipText.implicitWidth + 28
   Layout.preferredHeight: 26
   Layout.alignment: Qt.AlignVCenter
   Rectangle { anchors.fill: parent; radius: 13; color: theme.stateTint(armChip.level); border.color: theme.stateColor(armChip.level) }
   PlainText { id: armChipText; anchors.centerIn: parent; text: theme.stateIcon(armChip.level) + " ARM заборонено"; color: theme.stateColor(armChip.level); font.pixelSize: 12; font.bold: true }
   MouseArea { anchors.fill: parent; onClicked: root.armByDishOnly ? root.openStarlink() : root.openHardware() }
   HoverHint { text: root.armText() + (root.armHeldByStation ? " — станція тримає тумблер ARM вимкненим, поки причина не зникне; заармлений дрон станція не вимикає." : " — керування йде не через станцію, вона не може заборонити арм: не армте.") }
  }
  // «Обладнання»: the hardware's state in a word (owner, 2026-12-02), last at the right edge.
  Info {
   id: hardwareInfo
   objectName: "flightBarHardware"
   caption: "Обладнання"
   level: root.hardwareLevel()
   value: root.hardwareValue()
   onClicked: root.openHardware()
   HoverHint { text: (hardwareCheck.level === "ready" ? "Обладнання: усе працює." : "Обладнання: " + (hardwareCheck.reasons.length ? hardwareCheck.reasons.join("; ") : hardwareCheck.reason) + ".") + (root.armShownOnHardware ? " " + root.armText() + (root.armHeldByStation ? " — станція тримає тумблер ARM (канал 5) вимкненим, поки проблема не зникне; заармлений дрон станція не вимикає." : " — керування йде не через станцію, вона не може заборонити арм: не армте.") : "") + (root.preflightHardware.length ? " Перевірка перед польотом: " + root.problemsText(root.preflightHardware) + "." : "") + " Натисніть, щоб побачити подробиці." + hardwareInfo.cutText }
  }
  Rectangle { Layout.preferredWidth: 1; Layout.preferredHeight: 26; color: theme.hover }
  // No free-space display on the bar (owner 2026-12-10): REC shows the recording's time.
  BarButton {
   objectName: "dvrToggle"
   enabled: dvrRuntime.recording || dvrRuntime.canStart
   text: dvrRuntime.recording ? "● REC " + dvrRuntime.elapsedText : "● REC"
   font.bold: true
   onClicked: dvrRuntime.toggle()
   contentItem: PlainText { text: parent.text; font: parent.font; color: dvrRuntime.recording ? "white" : (parent.enabled ? root.red : root.sub); horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: dvrRuntime.recording ? theme.bad : (parent.hovered ? theme.hover : theme.surface2); border.color: dvrRuntime.recording ? root.red : theme.line }
   HoverHint { text: dvrRuntime.recording ? "Іде запис відео: " + dvrRuntime.elapsedText + ". Клік, R або F9 — зупинити." : "Почати запис відео (R або F9)." }
  }
  BarButton {
   objectName: "broadcastToggle"
   // Always beside REC (owner, 2026-12-02). LIVE is on air, "◉ …" means started and connecting, waiting
   // or retrying; without an address it is grey and opens the broadcast settings.
   readonly property bool ready: broadcastRuntime.destinationSet || broadcastRuntime.active
   enabled: !ready || broadcastRuntime.active || broadcastRuntime.canStart
   text: broadcastRuntime.streaming ? "◉ LIVE " + broadcastRuntime.elapsedText : (broadcastRuntime.active ? "◉ …" : "◉ LIVE")
   font.bold: true
   onClicked: !ready ? root.openBroadcastSettings() : broadcastRuntime.toggle()
   contentItem: PlainText { text: parent.text; font: parent.font; color: broadcastRuntime.streaming ? "white" : (broadcastRuntime.active ? root.amber : (parent.enabled && parent.ready ? root.green : root.sub)); horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: broadcastRuntime.streaming ? theme.ok : (parent.hovered ? theme.hover : theme.surface2); border.color: broadcastRuntime.streaming ? root.green : (broadcastRuntime.active ? root.amber : theme.line) }
   HoverHint { text: !parent.ready ? "Трансляцію ще не налаштовано. Натисніть — відкриються «Налаштування станції» → «Трансляція»: вставте адресу сервера (наприклад, rtmp://… з YouTube або Facebook). Решту станція підбере сама." : (broadcastRuntime.status !== "" ? broadcastRuntime.status + " " : "") + (broadcastRuntime.active ? "Бітрейт " + broadcastRuntime.bitrateText + ". Натисніть, щоб зупинити трансляцію." : "Почати трансляцію (" + broadcastRuntime.contentLabel + ") на " + broadcastRuntime.destinationMasked + ". Налаштування — «Налаштування станції» → «Трансляція».") }
  }
  PlainText {
   objectName: "broadcastNotice"
   visible: !root.compact && broadcastRuntime.status !== "" && !broadcastRuntime.streaming && (broadcastRuntime.statusLevel === "error" || broadcastRuntime.active)
   text: broadcastRuntime.status
   color: broadcastRuntime.statusLevel === "error" ? root.red : root.sub
   font.pixelSize: 12
   elide: Text.ElideRight
   Layout.maximumWidth: 240
  }
  // Setting up the flight screen (owner, 2026-12-05, option «А»): no panel over the video, the OSD settings sit
  // beside «⏏ Вийти».
  BarButton {
   objectName: "setupOsd"
   visible: typeof setupScreen !== "undefined" && setupScreen !== null && setupScreen.active
   text: root.compact ? "OSD" : "OSD, пресети, пороги"
   onClicked: root.openOsdSettings()
   HoverHint { text: "Розставити OSD, вибрати пресет, задати пороги попереджень." }
  }
  BarButton {
   objectName: "flightBarHotkeys"
   Layout.preferredWidth: 34
   onClicked: root.openHotkeys()
   Accessible.name: "Гарячі клавіші"
   contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: "keys"; color: theme.text } }
   HoverHint { text: "Гарячі клавіші (F1)" }
  }
  // «⚠ Втрачено» left the bar for «Підсумок польоту» (owner, 2026-12-08): Main.qml flightSummaryLost.
  // No flight-screen menu (owner, 2026-12-02): everything it held is on the screen; leaving is one button.
  BarButton {
   id: leaveButton
   objectName: "flightBarLeave"
   readonly property bool sim: typeof setupScreen !== "undefined" && setupScreen !== null && setupScreen.active
   text: root.compact ? "⏏" : "⏏ Вийти"
   onClicked: root.leaveFlight()
   contentItem: PlainText { text: parent.text; font: parent.font; color: theme.bad; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   HoverHint { text: parent.sim ? "Вийти з налаштувань екрана на головний екран." : "Відключити дрон і повернутися на головний екран. Якщо дрон заармлено або станція не знає, чи він заармлений, — спершу перепитає." }
  }
  BarButton {
   objectName: "flightBarScreen"
   visible: root.screenCount > 1
   Layout.preferredWidth: 34
   onClicked: root.moveToScreenRequested()
   Accessible.name: "Перемістити на інший дисплей"
   contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: "display"; color: theme.text } }
   HoverHint { text: "Перемістити вікно на інший дисплей. Політ і відео не перериваються." }
  }
  BarButton {
   objectName: "flightBarHide"
   text: root.cleanScreen ? "▾" : "▴"
   onClicked: root.hideRequested()
   HoverHint { visible: root.cleanScreen; text: "Повернути панелі (H). Зараз «Чистий екран»: панелі видно, лише поки миша біля краю екрана." }
   HoverHint {
    visible: !root.cleanScreen; text: "Чистий екран (H або F10): сховати верхню й бічну панелі — лишаються відео й OSD. Мишу до краю екрана — панелі з’являться." }
  }
 }
}
