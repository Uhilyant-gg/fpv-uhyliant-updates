import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Static strip above the flight video (owner's approved design 2026-12-23): every element has a fixed place and a
// fixed width, left to right: the stream's preset · «Керування» / «Відео» · ONE message · Starlink · Обладнання ·
// REC · LIVE · help · «Вийти»; a thin line under it, the worst of the two channels. Red only for «no fresh
// picture» and «commands do not reach the drone» (link_panel.py): what follows from it is grey.
Rectangle {
 Theme { id: theme }
 id: root
 // stream: 1 = the main camera's presets window, 2 = «Камера 2 · USB» in «Налаштування станції» → «Відеопотоки».
 signal openPresets(int stream, string name)
 signal openHardware()
 signal openConnection()
 signal openCharts()
 signal openStarlink()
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
 // A narrow window (1366 at 150 %: 84 px for the message) gives the message a thin line of its own under the bar (owner
 // 2026-12-24). Decided by the bar's own width alone, never by what the row holds at the moment (its items come, go and
 // change their words in flight): the bar's height, and the video under it, stay put until the window itself changes.
 // 1366: below it the row cuts the long alarms («ФЕЙЛСЕЙВ: …, повертається додому»; small screens, audit 2026-12-31).
 readonly property bool narrowMessage: width > 0 && width < 1366
 readonly property int messageRowHeight: narrowMessage ? 26 : 0
 implicitHeight: Math.max(46, streamRows.length * (rowFont + 6) + 8) + messageRowHeight + signalLine.height
 // The station's one judgement of the link (link_panel_runtime.py); {} = none yet.
 property var panel: typeof linkPanel !== "undefined" && linkPanel !== null ? linkPanel.state : ({})
 readonly property bool judged: panel.line !== undefined
 readonly property bool videoRed: panel.videoRed === true
 readonly property bool linkRed: videoRed || panel.controlsRed === true || panel.cameraRed === true
 // Another station flies the camera and gets its video: no picture here is no fault (link_monitor.videoElsewhere).
 readonly property bool videoElsewhere: typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.videoElsewhere === true
 // The cause decides the place (owner 2026-12-23, bench 2.1.50: his radio off was red on «Зв’язок»): the PC's radio, the
 // flight controller and the camera itself are «Обладнання», the path between the PC and the camera is «Зв’язок».
 readonly property var places: panel.places || ({link: panel.line, hardware: "off"})
 readonly property bool hardwareRed: judged && places.hardware === "bad"
 color: theme.surface
 border.color: theme.line

 function fresh(field) {
  return telemetry.connected === true && (telemetry.freshness || {})[field] !== false &&
    telemetry[field] !== undefined && telemetry[field] !== null && telemetry[field] !== ""
 }
// What the «Зв’язок» window draws, for the block's hint and the message slot.
 ConnectionCheck { id: connectionCheck; video: root.video; transport: root.mainTransport; lost: root.linkLost; lostSeconds: root.linkLostSeconds }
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
 // The station may not know the ARM switch (arm_block.hold_note): said then instead of «станція тримає».
 readonly property string armHoldNote: typeof armBlock !== "undefined" && armBlock !== null ? (armBlock.holdNote || "") : ""
 readonly property bool armHeldByStation: typeof cameraAgent !== "undefined" && cameraAgent !== null && cameraAgent.enabled === true
 // The dish's own tile: an update / a reboot is a process, not a fault («в процесі», blue), a dish asking for a restart
 // is yellow, a failed update is red.
 function dishBanLevel(reason) { return reason === "faulted" ? "problem" : (reason === "reboot-required" ? "attention" : "busy") }
 function armText() { return "ARM заборонено: " + armBlocked }
 // On the tile only what blocks it, in one word («Відео втрачено», «Батарея»; the ban itself is a message in the slot); the whole reason is the first line of
 // «Обладнання» and the hint (owner 2026-12-09: «не видно тексту попередження»).
 function armShort() { var head = armBlocked.split(":")[0].trim(); return head.charAt(0).toUpperCase() + head.slice(1) }
 // Only the dish's update ban blocks (arm_block.zone «starlink»): «Обладнання» and «Зв’язок» stay as they are, the ban
 // is told once in the message line and in the «Starlink» window (audit 2026-12-19: one event, one place).
 readonly property bool armByDishOnly: typeof armBlock !== "undefined" && armBlock !== null && armBlock.zone === "starlink"
 // The camera the station itself restarts (zone «restart»), or a new pilot's first picture («arriving»): ARM is held,
 // but it is a process, not a fault (blue).
 readonly property bool armByRestart: typeof armBlock !== "undefined" && armBlock !== null && (armBlock.zone === "restart" || armBlock.zone === "arriving")
 readonly property bool armShownOnHardware: armBlocked !== "" && !armByDishOnly
 // The ban's cause is the very event the red message tells (no picture, a dead link): nothing more is said and
 // nothing else turns red for it.
 readonly property bool armSameCause: linkRed && (armBlocked === "відео втрачено" || armBlocked.indexOf("Зв’язок") === 0)
 function hardwareLevel() { return hardwareRed ? "problem" : armByRestart ? worse("busy", problemsLevel(preflightHardware)) : armShownOnHardware && !armSameCause ? "problem" : worse(hardwareCheck.level, problemsLevel(preflightHardware)) }
 // The block's word: the check's own reason, or what the preflight found when that is worse.
 function hardwareValue() {
  if (hardwareRed && panel.message && panel.message.text) return panel.message.text
  if (armShownOnHardware && !armSameCause) return armShort()
  if (preflightHardware.length && rank(problemsLevel(preflightHardware)) >= rank(hardwareCheck.level)) return problemShort(worstProblem(preflightHardware))
  return hardwareCheck.reason
 }
 // A drone without a flight-controller link is not a fault until its data has been seen in this flight.
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 // Setting up the flight screen without a drone: nothing of a drone on the bar (owner 2026-12-23), only the settings
 // and «Вийти».
 readonly property bool sim: typeof setupScreen !== "undefined" && setupScreen !== null && setupScreen.active
 // The flight controller's data arrive now; only the old ones kept (marked stale) are not data.
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale"
 // What is missing, said in words (nothing when everything works).
 // The flight screen's messages from Main.qml (FlightMessages.qml): shown in the message line, never over the video.
 property var messages: []
 // A red message of any kind is told now: «Чистий екран» shows the bar for it.
 readonly property bool hasBad: messageLine.first !== null && messageLine.first.level === "bad"
 // The bar's own windows, for the flight screen's one «click outside / Esc closes» (FlightCatcher.qml).
 readonly property var menus: [messageLine.listPopup, viewers.listPopup]
 readonly property bool menuOpen: menus.some(function (p) { return p.opened })
 function sentence() {
  // Setting up the flight screen there is no drone on purpose: nothing to reconnect (the corner note says so).
  if (root.sim) return ""
  // The station's own camera reboot: «Камера перезавантажується · ~N с» says it (FlightMessages), not a lost link.
  // The video comes back first, the controller's data (the camera's agent) a little later: still that restart, not a
  // new trouble (bench 2.1.45, bug 1: yellow «Немає ні відео, ні даних» after the picture was back).
  if (root.restarting) return ""
  var videoOk = !linkLost && video.state === "playing"
  var fcOk = root.fcLive
  if (root.videoElsewhere) return !fcOk && fcSeen ? "Даних польотника немає" : ""
  if (!videoOk && fcOk) return "Відео немає, дані польотника є · чекаю відео"
  if (!videoOk && !fcOk) return fcSeen ? "Немає ні відео, ні даних польотника · відновлюю зв’язок" : "Відео немає · відновлюю зв’язок"
  if (videoOk && !fcOk && fcSeen) return "Відео є, даних польотника немає"
  return ""
 }
 // The station itself restarts the flown camera (from the command until it is back, camera_journal): a process, not a
 // fault; one that does not come back in time is told in red as any other loss.
 readonly property bool restarting: typeof linkMonitor !== "undefined" && linkMonitor !== null && (linkMonitor.rebooting === true || linkMonitor.cameraRestarting === true)
 // The one message slot (owner 2026-12-23): the model's message first (link_panel.py), then what the station had
 // to say that is not the same cause. Without the model (a part of the screen shown alone) as before.
 function lineItems() {
  var told = root.messages || []
  var missing = root.sentence()
  var ban = root.armMessage()
  if (!root.judged) return (missing !== "" ? [{key: "sentence", level: root.linkLost ? "bad" : "warn", text: missing, detail: ""}] : []).concat(ban, told)
  var p = root.panel, out = [], colour = p.line
  var trouble = colour === "bad" || colour === "warn" || colour === "busy"
  var mine = [p.message].concat(p.other || []).filter(function (m) { return m && m.text })
  var why = told.filter(function (m) { return m.key === "link" })
  for (var i = 0; i < mine.length; i++)
   out.push({key: "link" + i + mine[i].level, order: i === 0 && p.controlsRed === true ? 0 : 4, level: mine[i].level, detail: i === 0 && why.length ? [why[0].text, why[0].detail].filter(function (t) { return t }).join(". ") : (mine[i].detail || ""), text: mine[i].text})
  out = out.concat(ban)
  // Camera 2: one amber message, never red (the main video flies the drone); gone by itself with its picture. Left out
  // only while the flown video itself is lost: the same cause (bench 2.1.53, F7: a silent radio hid it).
  var second = root.secondLost !== "" ? root.secondLost : (root.secondSilent ? "Камера 2 не шле відео" : "")
  if (second !== "" && !root.videoRed && colour !== "busy")
   out.push({key: "cam2", level: "warn", text: second, detail: ""})
  var telemetryTold = false
  for (var j = 0; j < told.length; j++) {
   var m = told[j]
   if (m.key === "link" || (root.linkRed && (m.key === "held" || m.key === "linkBack")) || (p.controlsRed === true && m.key === "control" && m.level === "bad")) continue
   if (m.key === "linkWarn") { if (!trouble) out.push(Object.assign({}, m, {level: "info"})); continue }
   if (String(m.key).indexOf("flightAlert_telemetry-") === 0) telemetryTold = true
   out.push(m)
  }
  // The data of the flight controller missing over a good link; with no picture it is the same cause, said above.
  if (!trouble && !telemetryTold && missing !== "" && root.fcSeen && !root.linkLost)
   out.push({key: "sentence", level: "warn", text: missing, detail: ""})
  // What the «Зв’язок» window and the check at «▶» know and the two channels do not.
  if (!trouble && connectionCheck.reasons.length && !root.linkLost)
   out.push({key: "chain", level: "info", text: "Зв’язок: " + connectionCheck.reasons[0], detail: ""})
  if (!root.linkRed && root.preflightLink.length)
   out.push({key: "preflight", level: "warn", text: "Перевірка перед польотом: " + root.problemShort(root.worstProblem(root.preflightLink)), detail: root.problemsText(root.preflightLink)})
  if (!root.sim && typeof broadcastRuntime !== "undefined" && broadcastRuntime !== null && broadcastRuntime.status !== "" && !broadcastRuntime.streaming && (broadcastRuntime.statusLevel === "error" || broadcastRuntime.active))
   out.push({key: "broadcast", level: broadcastRuntime.statusLevel === "error" ? "warn" : "info", text: broadcastRuntime.status, detail: ""})
  return out
 }
 // Camera 2 (USB) that sent video and stopped for 3 s: the two channels watch the flown video only, so it is told
 // here (owner 2026-12-23: a USB camera may be there). Yellow, never red: the flown picture is there.
 readonly property var secondRow: streamRows.filter(function (r) { return r.channel === 1 })[0] || null
 readonly property bool secondDry: secondRow !== null && secondRow.fps <= 0
 // A camera 2 this drone had is gone, deaf or not answered about (camera_pip.lostText; bench 2.1.50: «Усе працює» over
 // it), whether its window is open or not.
 readonly property string secondLost: !root.sim && typeof cameraPip !== "undefined" && cameraPip !== null ? (cameraPip.lostText || "") : ""
 property bool secondSeen: false
 property bool secondSilent: false
 onSecondRowChanged: {
  if (secondRow === null) secondSeen = false
  else if (secondRow.fps > 0) secondSeen = true
 }
 // While the video is lost or the camera restarts nothing is counted; after it camera 2 gets longer: it comes a moment
 // after the main video (bench 2.1.51: «не шле відео» for a second after every restart).
 readonly property bool secondHeld: restarting || linkLost || videoElsewhere
 property bool secondAfter: false
 onSecondHeldChanged: if (secondHeld) { secondSilent = false; secondAfter = true }
 onSecondDryChanged: if (!secondDry) { secondSilent = false; secondAfter = false }
 Timer { interval: root.secondAfter ? 8000 : 3000; running: root.secondDry && root.secondSeen && !root.secondHeld; onTriggered: root.secondSilent = true }
 // «Усе працює» is said only while no icon beside it says otherwise (grey Starlink = no dish, nothing wrong).
 readonly property bool iconsCalm: root.hardwareLevel() === "ready" && ["attention", "problem", "busy"].indexOf(root.linkButtonLevel()) < 0
   && ["attention", "problem", "busy"].indexOf(starlinkStatus.level) < 0
 // «ARM заборонено» (arm_block) is a message like any other (owner 2026-12-23: all messages in the one slot). Nothing
 // more while its cause is already told: the red message's, a restart's, or the dish's own («… · арм заборонено»).
 function armMessage() {
  if (root.sim || root.armBlocked === "" || root.armSameCause || root.armByDishOnly || root.armByRestart) return []
  return [{key: "arm", level: root.armHeldByStation ? "bad" : "warn",
    text: root.armText(),
    detail: root.armHeldByStation ? root.armHoldNote !== "" ? root.armHoldNote : "Станція тримає тумблер ARM вимкненим, поки причина не зникне; увімкнені мотори вона не вимикає" : "Керування йде не через станцію: вона не може заборонити ARM",
    action: "Обладнання ›"}]
 }
 // The «Зв’язок» button (owner 2026-12-23): green all well, yellow a trouble that does not stop the flight, red
 // critical; "" while there is nothing to judge yet.
 function linkButtonLevel() {
  var level = root.judged ? ({ok: "ready", warn: "attention", bad: "problem", busy: "busy"})[root.places.link] || "" : ""
  if (level === "") return ""
  // The station's own restart of the camera is the cause of all the rest: blue here too, as the line under the bar.
  if (level === "busy" || (root.restarting && level !== "problem")) return "busy"
  if (connectionCheck.reasons.length) level = worse(level, "attention")
  return root.preflightLink.length ? worse(level, problemsLevel(root.preflightLink)) : level
 }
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

 // No button of the bar takes the keyboard: after a click on REC the space bar pressed it again.
 component BarButton: Button {
  focusPolicy: Qt.NoFocus
  font.pixelSize: 14
  Layout.preferredHeight: 34
  Layout.minimumWidth: 34
  background: Rectangle { radius: 7; color: parent.down ? theme.pressed : (parent.hovered ? theme.hover : theme.surface2); border.color: parent.hovered ? theme.lineStrong : theme.line }
 }
 // REC and LIVE (owner 2026-12-25): white when off, green while running, yellow when there is a problem or nothing is set up;
 // never red, that is a trouble of the flight itself.
 component OnAirButton: BarButton {
  id: onAir
  property string state_: "off"  // "off" | "on" | "warn"
  property bool small: false  // two lines: the word and the time under it
  property string hint: ""
  readonly property color tone: state_ === "on" ? theme.ok : state_ === "warn" ? theme.warn : theme.text
  visible: !root.sim
  Layout.preferredWidth: 64; Layout.minimumWidth: 64; Layout.maximumWidth: 64
  font.bold: true
  font.pixelSize: small ? 11 : 14
  padding: 0; topInset: 0; bottomInset: 0
  contentItem: PlainText { text: onAir.text; font: onAir.font; color: onAir.tone; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
  background: Rectangle { radius: 7; color: onAir.state_ === "on" ? theme.okTint : onAir.hovered ? theme.hover : onAir.state_ === "warn" ? theme.warnTint : theme.surface2; border.color: onAir.state_ === "off" ? theme.line : onAir.tone }
  HoverHint { text: onAir.hint }
 }
 // Fixed widths (owner 2026-12-23): a text never moves anything on the bar.
 // «Авто 1» and «Авто 2» both read «Авт…» at 210; «Як у камері» read «Як у кам…» at 240 (small screens audit F8).
 // Wider only where the message keeps its room.
 readonly property int presetWidth: width < 1440 ? 240 : 292
 readonly property bool tight: width < 1000  // 1366 px at Windows scaling 150 %
 // The state bars are long (owner 2026-12-24, «розширити полоски стану»): 110 px at 1366, longer on a wider window up to
 // 180; by the window's width only, so a message or one more digit moves nothing.
 readonly property int barWidth: tight ? 44 : compact ? 60 : Math.max(64, Math.min(180, Math.round(110 + (width - 1366) / 4)))
 readonly property int linkWidth: barWidth + (compact ? 168 : 190)  // the name, the number, the arrow and the gaps
 readonly property int iconWidth: 32
 // One row of the link block: the name, its bar, the delay or «немає», the trend. Read at a glance from the
 // pilot's seat (owner 2026-12-24).
 component LinkRow: Row {
  id: linkRow
  property string title: ""
  property var channel: ({})
  readonly property string level: channel.level || "off"
  readonly property color tone: level === "ok" ? root.green : level === "warn" ? root.amber : level === "bad" ? root.red : level === "busy" ? theme.busy : root.sub
  spacing: root.compact ? 4 : 5
  height: 23
  PlainText { width: root.compact ? 72 : 86; anchors.verticalCenter: parent.verticalCenter; text: linkRow.title; color: root.fg; font.pixelSize: root.compact ? 13 : 15; font.bold: true; elide: Text.ElideRight }
  Rectangle {
   objectName: "linkTrack"
   width: root.barWidth; height: 11; radius: 4; color: theme.lineStrong; anchors.verticalCenter: parent.verticalCenter
   // Never less than a bar one can see (a 3 ms delay on a narrow window is 5 px of the track).
   Rectangle { objectName: "linkShare"; width: linkRow.channel.share > 0 ? Math.max(9, parent.width * linkRow.channel.share) : 0; height: parent.height; radius: 4; color: linkRow.tone }
  }
  PlainText {
   objectName: "linkValue"
   width: root.compact ? 62 : 66; anchors.verticalCenter: parent.verticalCenter; horizontalAlignment: Text.AlignRight
   text: linkRow.channel.word ? linkRow.channel.word : (linkRow.channel.ms === null || linkRow.channel.ms === undefined ? "—" : linkRow.channel.ms + " мс")
   color: linkRow.level === "ok" ? root.fg : linkRow.tone
   font.pixelSize: root.tight ? 15 : (root.compact ? 16 : 17); font.bold: true; font.features: { "tnum": 1 }
  }
  PlainText {
   objectName: "linkTrend"
   width: 17; anchors.verticalCenter: parent.verticalCenter
   text: linkRow.channel.trend === "up" ? "↑" : linkRow.channel.trend === "down" ? "↓" : linkRow.channel.trend === "flat" ? "→" : ""
   color: linkRow.channel.trend === "up" && linkRow.level !== "ok" ? linkRow.tone : root.fg
   font.pixelSize: 17; font.bold: true
  }
 }
 // «Starlink» and «Обладнання»: an icon in its state's colour with the state's sign; the words in the hint and panel.
 component StateIcon: Button {
  id: stateButton
  property string glyph: ""
  property string drawn: ""  // a SidebarIcon kind instead of a glyph of the icon font
  property string caption: ""
  property string value: ""
  property string level: "unknown"
  // A plain button, no state of its own: the icon in the text's colour and no sign.
  property bool stateless: false
  implicitWidth: root.iconWidth; implicitHeight: theme.target
  Layout.preferredWidth: root.iconWidth; Layout.minimumWidth: root.iconWidth; Layout.maximumWidth: root.iconWidth
  flat: true
  padding: 0
  focusPolicy: Qt.NoFocus
  Accessible.name: caption + ": " + value
  background: Rectangle { radius: 7; color: stateButton.hovered ? theme.surface2 : "transparent"; border.color: stateButton.hovered ? theme.line : "transparent" }
  contentItem: Item {
   SidebarIcon { visible: stateButton.drawn !== ""; anchors.centerIn: parent; width: 22; height: 22; kind: stateButton.drawn; color: theme.text }
   Icon { anchors.centerIn: parent; name: stateButton.glyph; size: 22; color: stateButton.stateless ? theme.text : theme.stateColor(stateButton.level) }
   PlainText { anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.rightMargin: 1; text: stateButton.stateless ? "" : theme.stateIcon(stateButton.level); color: theme.stateColor(stateButton.level); font.pixelSize: 11; font.bold: true }
  }
 }

 // For the line Main.qml draws when the bar itself is hidden («Чистий екран»).
 readonly property alias signalLevel: signalLine.level
 readonly property alias signalColor: signalLine.color

 // The pilot's peripheral signal: the worst of the two channels, over the whole width.
 Rectangle {
  id: signalLine
  objectName: "flightBarLine"
  readonly property string level: root.sim || !root.judged ? "off" : root.panel.line
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  height: 4
  color: level === "ok" ? root.green : level === "warn" ? root.amber : level === "bad" ? root.red : level === "busy" ? theme.busy : theme.line
 }

 RowLayout {
  id: barRow
  anchors.fill: parent
  anchors.bottomMargin: signalLine.height + root.messageRowHeight
  anchors.leftMargin: 8
  anchors.rightMargin: 8
  spacing: 2  // the room is the state bars’ and the message’s (owner 2026-12-24)

  // One row per stream: number · preset · frames · delay to the drone · real bitrate; a click opens
  // that stream's presets, − / + beside a manual preset (owner decision).
  Column {
   objectName: "flightBarStreams"
   visible: !root.sim
   spacing: 1
   Layout.preferredWidth: root.presetWidth; Layout.minimumWidth: root.presetWidth; Layout.maximumWidth: root.presetWidth
   Layout.alignment: Qt.AlignVCenter
   Repeater {
    // By count, not by the list: the rows stay (and a menu stays open) while their numbers change.
    model: root.streamRows.length
    delegate: Button {
     id: row
     required property int index
     readonly property var modelData: root.streamRows[index] || ({number: 0, channel: -1, name: "", fps: 0, kbps: 0, main: false})
     objectName: "flightBarStream" + modelData.number
     focusPolicy: Qt.NoFocus
     flat: true
     padding: 0
     height: root.rowFont + 5
     width: root.presetWidth
     clip: true
     // Camera 2 (the USB camera's own stream, channel 1) has its own presets (owner 2026-12-16): secondPresets.
     readonly property bool second: modelData.channel === 1
     readonly property bool secondKnown: typeof secondPresets !== "undefined" && secondPresets !== null
     readonly property bool camera: modelData.channel === 0 || (row.second && row.secondKnown && secondPresets.available)
     readonly property bool auto: row.second ? (row.secondKnown && secondPresets.auto) : (videoPresets.label, videoPresets.autoFor(modelData.channel))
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
     // An older agent counts both cameras in one number: while camera 2 plays it says nothing of camera 1.
     readonly property bool sentMixed: metricsKnown && root.secondRow !== null && cameraMetrics.sent["1"] === undefined
     readonly property int sentKbps: modelData.channel === 0 && metricsKnown && !sentMixed ? Number(cameraMetrics.sent["0"] || 0) : 0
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
     // No picture: its frames and bitrate are «—» in grey, the red is in «Відео» and the message.
     readonly property bool lostNow: modelData.main && (root.videoRed || (root.linkLost && !root.restarting))
     contentItem: RowLayout {
      spacing: 7
      Rectangle {
       // The camera's number only when there is more than one stream.
       objectName: "flightBarStreamBadge" + modelData.number
       visible: root.streamRows.length > 1
       Layout.preferredWidth: 17; Layout.preferredHeight: 17; radius: 4
       // Camera 1 keeps its green, camera 2 is blue (owner 2026-12-16): the same colour as its chart lines.
       color: row.second ? theme.cam2Tint : (modelData.main ? theme.cam1Tint : theme.hover)
       border.color: row.second ? theme.cam2Line : "transparent"
       PlainText { anchors.centerIn: parent; text: modelData.number; color: row.second ? theme.cam2Text : root.fg; font.pixelSize: 12; font.bold: true }
      }
      PlainText { objectName: "flightBarStreamPreset" + modelData.number; visible: row.presetName !== ""; text: row.presetName + (row.presetOff !== "" ? " ⚠" : ""); color: row.presetOff !== "" ? theme.warn : (row.second ? theme.cam2Text : root.fg); font.pixelSize: root.rowFont; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true; Layout.maximumWidth: Math.ceil(implicitWidth) }
      PlainText { visible: row.presetName !== ""; text: "·"; color: root.sub; font.pixelSize: root.rowFont }
      PlainText { objectName: "flightBarStreamFps" + modelData.number; text: modelData.fps > 0 && !row.lostNow ? modelData.fps + " к/с" : "— к/с"; color: row.lostNow ? root.sub : (row.fpsOff || row.secondLagging ? theme.warn : root.fg); font.pixelSize: root.rowFont; font.bold: true; font.features: { "tnum": 1 } }
      PlainText { text: "·"; color: root.sub; font.pixelSize: root.rowFont }
      PlainText { objectName: "flightBarStreamKbps" + modelData.number; text: modelData.kbps > 0 && !row.lostNow ? root.rate(modelData.kbps) : "— Мбіт/с"; color: row.lostNow ? root.sub : (row.kbpsOff || row.kbpsLost || row.secondLagging ? theme.warn : root.fg); font.pixelSize: root.rowFont; font.bold: true; font.features: { "tnum": 1 }
       HoverHint {
        delay: 400
        visible: !presetMenu.visible
        text: (modelData.kbps > 0 ? "До станції доходить " + root.rate(modelData.kbps) : (root.videoElsewhere ? "Відео йде станції, що керує" : "Відео зараз не доходить"))
            + (row.sentKbps > 0 ? "; камера шле " + root.rate(row.sentKbps) + (row.kbpsLost ? " — втрачається " + Math.round(100 - 100 * modelData.kbps / row.sentKbps) + "%, дивіться «Зв’язок»." : " — втрат немає.")
            : (row.camera && modelData.channel === 0 ? "; скільки шле камера, станція ще не прочитала (стара прошивка або камера не відповідає)." : "."))
       }
      }
      // Video always over UDP; «TCP» only when UDP does not get through and the spare way plays (owner, 2026-12-04).
      PlainText {
       objectName: "flightBarTcp" + modelData.number
       visible: modelData.transport === "tcp"
       text: "TCP"; color: theme.warn; font.pixelSize: root.rowFont; font.bold: true; font.family: theme.mono
       HoverHint { delay: 400; visible: !presetMenu.visible; text: "UDP не проходить, тому відео йде запасним способом, по TCP: затримка більша, при втратах картинка може зависати. Що робити — у «Зв’язок»." }
      }
      Item { Layout.fillWidth: true }  // the row's words stay together at the left of its fixed place
     }
     onClicked: { if (root.readOnlyWhy !== "") return; presetMenu.channel = row.camera ? modelData.channel : -1; presetMenu.streamName = modelData.name; presetMenu.popup(row, 0, row.height) }
     // Under the Mbit/s's own hint (owner, 2.0.45 tests: a hint on top took the mouse from them).
     HoverHint { z: -1; delay: 800; objectName: "flightBarStreamHint" + modelData.number
      visible: !presetMenu.visible  // never over the list it opens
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
  // «Керування» and «Відео» (owner 2026-12-23); a click = «Зв’язок» with the chain and the charts.
  Button {
   id: linkInfo
   objectName: "flightBarLink"
   focusPolicy: Qt.NoFocus
   visible: !root.sim
   flat: true
   padding: 0; leftPadding: 6
   implicitHeight: theme.target
   Layout.preferredWidth: root.linkWidth; Layout.minimumWidth: root.linkWidth; Layout.maximumWidth: root.linkWidth
   Layout.alignment: Qt.AlignVCenter
   background: Rectangle { radius: 7; color: linkInfo.hovered ? theme.surface2 : "transparent"; border.color: linkInfo.hovered ? theme.line : "transparent" }
   contentItem: Column {
    spacing: 0
    anchors.verticalCenter: parent ? parent.verticalCenter : undefined
    LinkRow { objectName: "flightBarLinkControls"; title: "Керування"; channel: root.panel.controls || ({}) }
    LinkRow { objectName: "flightBarLinkVideo"; title: "Відео"; channel: root.panel.video || ({}) }
   }
   onClicked: root.openConnection()
   readonly property string hint: {
    var server = typeof groupServer !== "undefined" && groupServer ? groupServer.serverPingMs : -1
    return "Керування: команда до камери й відповідь (туди й назад). Відео: затримка по мережі в один бік, без камери, ПК й монітора. Стрілка — росте чи падає. Зв’язок"
      + (root.linkKindLabel ? ": " + root.linkKindLabel : "")
      + (root.droneMs >= 0 ? " · пінг до дрона " + root.droneMs + " мс" : "")
      + (server > 0 ? " · сервер " + server + " мс" : (server === -2 ? " · сервер не відповідає" : "")) + ". "
      + (connectionCheck.reasons.length ? "Зараз: " + connectionCheck.reasons.join("; ") + ". " : "")
      + (root.preflightLink.length ? "Перевірка перед польотом: " + root.problemsText(root.preflightLink) + ". " : "")
      + "Натисніть — подробиці зв’язку й графіки."
   }
   HoverHint { text: linkInfo.hint }
  }
  // ONE message (owner 2026-12-23): calm when all works, else what happens and what to do; the other ones on a click.
  // The message's room in the row; the message itself is placed over it (or under the bar when the room is too small).
  Item {
   id: messageSlot; objectName: "messageSlot"
   Layout.fillWidth: true
   Layout.minimumWidth: 0
   Layout.preferredWidth: 0
   Layout.leftMargin: 3
   Layout.rightMargin: 3
   Layout.fillHeight: true
  }
  // Who watches, and whom to hand the drone to; the message beside it gives way, the icons do not move (owner 2026-12-25).
  ViewersButton {
   id: viewers
   visible: shown && !root.sim
   Layout.preferredWidth: implicitWidth; Layout.minimumWidth: implicitWidth; Layout.maximumWidth: implicitWidth
  }
  // «Графіки потоків» (owner 2026-12-23): one click, as from the delay graph the bar had before.
  StateIcon {
   objectName: "flightBarChartsOpen"
   visible: !root.sim
   drawn: "activity"
   caption: "Графіки потоків"
   value: "затримка, втрати, швидкість, кадри"
   level: "ready"
   stateless: true
   onClicked: root.openCharts()
   HoverHint { text: "Графіки потоків: затримка, втрати, швидкість, кадри, Starlink і пінг." }
  }
  // «Зв’язок» (owner 2026-12-23): its window's button, coloured by linkButtonLevel().
  StateIcon {
   objectName: "flightBarLinkOpen"
   visible: !root.sim
   glyph: "antenna-bars-5"
   caption: "Зв’язок"
   value: linkInfo.hint
   level: root.linkButtonLevel() || "unknown"
   stateless: root.linkButtonLevel() === ""
   onClicked: root.openConnection()
   HoverHint { text: linkInfo.hint }
  }
  Item {
   visible: !root.sim
   Layout.preferredWidth: root.iconWidth; Layout.minimumWidth: root.iconWidth; Layout.maximumWidth: root.iconWidth
   Layout.preferredHeight: theme.target
   StateIcon {
    id: starlinkStatus
    objectName: "flightBarStarlinkStatus"
    anchors.fill: parent
    readonly property bool known: typeof starlinkDish !== "undefined" && starlinkDish !== null
    readonly property var safety: known ? (starlinkDish.safety || ({})) : ({})
    // Always in its place (owner 2026-12-23: the icons do not move when the dish comes and goes): grey while no dish is seen.
    glyph: "satellite"
    caption: "Starlink"
    value: safety.blocked === true ? (safety["short"] || safety.text)
      : (known && starlinkDish.available ? (starlinkDish.status.stateShort || starlinkDish.status.stateText || "стан невідомий") : (known && starlinkDish.elsewhere === true ? "дані в того, хто керує" : "антена не відповідає"))
        + (known && starlinkDish.available && safety.blocked !== true && (starlinkDish.quality || {}).pct !== undefined ? " · " + starlinkDish.quality.pct + "%" : "")
    level: safety.blocked === true ? (safety.reason === "faulted" && root.linkRed ? "attention" : root.dishBanLevel(safety.reason))
      : (known && starlinkDish.available ? (starlinkDish.status.stateText === "на зв’язку" ? "ready" : "attention") : "unknown")
    onClicked: root.openStarlink()
    // The hint is a child of the block, not the block itself: its own properties are named through its id
    // (2.1.2: «ReferenceError: safety is not defined»).
    HoverHint { text: (starlinkStatus.safety.blocked === true && starlinkStatus.safety.text ? starlinkStatus.safety.text + ": ARM заборонено. " : "") + "Starlink — " + starlinkStatus.value + ". Стан антени й якість зв’язку за останню хвилину (100% — без втрат). Натисніть, щоб побачити графік і подробиці." }
   }
  }
  StateIcon {
   id: hardwareInfo
   objectName: "flightBarHardware"
   visible: !root.sim
   glyph: "cpu"
   caption: "Обладнання"
   level: root.hardwareLevel()
   value: root.hardwareValue()
   onClicked: root.openHardware()
   HoverHint { text: (hardwareCheck.level === "ready" ? "Обладнання: усе працює." : "Обладнання: " + (hardwareCheck.reasons.length ? hardwareCheck.reasons.join("; ") : hardwareCheck.reason) + ".") + (root.armShownOnHardware ? " " + root.armText() + (root.armHeldByStation ? root.armHoldNote !== "" ? ". " + root.armHoldNote : " — станція тримає тумблер ARM (канал 5) вимкненим, поки проблема не зникне; увімкнені мотори станція не вимикає." : " — керування йде не через станцію, вона не може заборонити ARM.") : "") + (root.preflightHardware.length ? " Перевірка перед польотом: " + root.problemsText(root.preflightHardware) + "." : "") + " Натисніть, щоб побачити подробиці." }
  }
  Rectangle { visible: !root.sim; Layout.preferredWidth: 1; Layout.preferredHeight: 26; color: theme.hover }
  // No free-space display on the bar (owner 2026-12-10): REC shows the recording's time.
  OnAirButton {
   objectName: "dvrToggle"
   readonly property string trouble: dvrRuntime.trouble || ""
   state_: trouble !== "" ? "warn" : dvrRuntime.recording ? "on" : "off"
   // With a trouble it stays a button: its hint and a click say why there is no record.
   enabled: dvrRuntime.recording || dvrRuntime.canStart || trouble !== ""
   text: dvrRuntime.recording ? "● REC\n" + dvrRuntime.elapsedText : "● REC"
   small: dvrRuntime.recording
   onClicked: dvrRuntime.toggle()
   hint: (dvrRuntime.recording ? "Іде запис відео: " + dvrRuntime.elapsedText + ". Клік — зупинити; R або F9 теж (у польоті тримайте 1 с)." : enabled ? "Почати запис відео (R або F9)." : "") + (trouble !== "" ? " " + trouble : "")
  }
  OnAirButton {
   objectName: "broadcastToggle"
   // Always beside REC (owner, 2026-12-02). LIVE is on air, "◉ …" means started and connecting, waiting
   // or retrying; without an address it is yellow and opens the broadcast settings.
   readonly property bool ready: broadcastRuntime.destinationSet || broadcastRuntime.active
   state_: !ready || broadcastRuntime.statusLevel === "error" ? "warn" : broadcastRuntime.streaming ? "on" : "off"
   enabled: !ready || broadcastRuntime.active || broadcastRuntime.canStart
   text: broadcastRuntime.streaming ? "◉ LIVE\n" + broadcastRuntime.elapsedText : (broadcastRuntime.active ? "◉ …" : "◉ LIVE")
   small: broadcastRuntime.streaming
   onClicked: !ready ? root.openBroadcastSettings() : broadcastRuntime.toggle()
   hint: !ready ? "Трансляцію ще не налаштовано. Натисніть — відкриються «Налаштування станції» → «Трансляція»: вставте адресу сервера (наприклад, rtmp://… з YouTube або Facebook). Решту станція підбере сама." : (broadcastRuntime.status !== "" ? broadcastRuntime.status + " " : "") + (broadcastRuntime.active ? "Бітрейт " + broadcastRuntime.bitrateText + ". Натисніть, щоб зупинити трансляцію." : "Почати трансляцію (" + broadcastRuntime.contentLabel + ") на " + broadcastRuntime.destinationMasked + ". Налаштування — «Налаштування станції» → «Трансляція».")
  }
  // Setting up the flight screen (owner, 2026-12-05, option «А»): no panel over the video, the OSD settings sit
  // beside «⏏ Вийти».
  BarButton {
   objectName: "setupOsd"
   visible: root.sim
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
   // A house (owner 2026-12-23): to the home screen. Drawn, so no new glyph in the icon font.
   Layout.preferredWidth: 34
   Accessible.name: "Вийти на головний"
   onClicked: root.leaveFlight()
   contentItem: Item { SidebarIcon { objectName: "flightBarLeaveIcon"; anchors.centerIn: parent; width: 20; height: 20; kind: "home"; color: theme.text } }
   HoverHint { text: root.sim ? "Вийти з налаштувань екрана на головний екран." : "Відключити дрон і повернутися на головний екран. Якщо мотори увімкнено або станція не знає, чи увімкнені мотори, — спершу перепитає." }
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

 MessageLine {
  id: messageLine
  x: root.narrowMessage ? 8 : barRow.x + messageSlot.x
  width: root.narrowMessage ? root.width - 16 : messageSlot.width
  height: root.narrowMessage ? root.messageRowHeight - 2 : implicitHeight
  y: root.narrowMessage ? root.height - signalLine.height - root.messageRowHeight : (barRow.height - height) / 2
  calmText: root.judged && !root.sim && root.iconsCalm ? "Усе працює" : ""
  onActionRequested: function (key) { key === "arm" ? root.openHardware() : root.messageAction(key) }
  items: root.lineItems()
 }
}
