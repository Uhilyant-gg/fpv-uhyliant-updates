import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The hardware only (owner, 2026-12-02; the network and the link are in «Зв’язок»): the camera, the
// drone, the station, one line each, what does not work first in its group, in plain words.
// Values come from live data only; what is not known is said so, never guessed.
// Rebuilt 2026-12-15 on the pattern of «Зв’язок»/«Starlink»: verdict → four big numbers → three groups of four tiles → «Що зробити
// перед зльотом» → folded «Для діагностики». The older notes below still hold for the rows themselves.
// Redesign (owner 2026-12-10, «так» to all 7 points): the main thing in one line on top; three groups (Камера /
// Дрон / ПК), problems first in each; NOTHING folds (owner 2026-12-12: every line shown, no ▾, no «Подробиці»); the station's
// own fixes («✓ виправлено: …», hardware_autofix); «Готовність до зльоту» from arm_block (one truth); sparklines with an
// early warning by trend (hardware_trends); a plain-words hint on every line.
// State only, no action buttons (owner, 2026-12-05 «менше кнопок»): checking, preparing, restarting the camera
// and the flight controller's port are in the camera's ⚙ on the home screen («Обслуговування»).
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openController()  // «Пульт» is a line here; its «Налаштувати» opens the sticks and switches
 property var video: ({})
 property string decoder: ""  // who decodes the main video: "gpu" / "cpu" (LowLatencyPlayer.decoder)
 property var telemetry: ({})
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 property color grey: theme.textDim
 // The same verdicts as the flight bar's «Обладнання» (owner, 2026-12-05: the bar said «усе працює» over a red line).
 HardwareCheck { id: check; video: root.video; telemetry: root.telemetry }
 function dotOf(l) { return check.color(l.level, theme) }

 readonly property string deviceId: devicesModel.activeId
 readonly property string kind: connectionsRuntime.selected[deviceId] || ""
 readonly property var link: (connectionsRuntime.statuses[deviceId] || {})[kind] || ({})
 readonly property var facts: connectionsRuntime.cameraFacts[deviceId] || ({})

 // «Пульт»'s channels and switches: read only while this window is shown (as in the «Пульт» window).
 readonly property bool hasActions: typeof controllerActions !== "undefined" && controllerActions !== null
 property bool controllerWatched: false
 function watchController(on) {
  if (!hasActions || on === controllerWatched) return
  controllerWatched = on
  controllerActions.setWatching(on)
 }
 onVisibleChanged: watchController(visible)
 Component.onCompleted: watchController(visible)
 Component.onDestruction: watchController(false)
 function controllerInfo() {
  if (!hasActions) return ["немає даних"]
  var via = controllerActions.via || ""
  var count = (controllerActions.channels || []).length
  var lines = [via === "script" ? "Підключення: наш скрипт uhpult (USB Serial), станція бачить усі канали"
                : via === "joystick" ? "Підключення: як джойстик (видно лише частину каналів)"
                : "Підключення: пульт не видно"]
  lines.push("Каналів: " + (via === "" ? "—" : count))
  var acts = controllerActions.actions || []
  var set = []
  for (var i = 0; i < acts.length; i++)
   if (acts[i].assigned) set.push(acts[i].name + " — канал " + (acts[i].channel + 1))
  lines.push(set.length ? "Перемикачі: " + set.join("; ") : "Перемикачі: жоден не призначено")
  return lines
 }
 function kindLabel(key) {
  var types = connectionsRuntime.types
  for (var i = 0; i < types.length; i++) if (types[i].key === key) return types[i].label
  return "не вибрано"
 }
 function stateColor(state) { return state === "available" ? green : (state === "unavailable" ? red : amber) }
 // The flight controller's data arrive now (not only the old ones kept).
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale"
 // Seen in this flight and then lost = a fault (red); never seen = a warning only (owner, 2026-12-05: a camera
 // without a flight controller flies, «якщо польотника не бачить то попередження»).
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 function fcValue() {
  if (telemetry.connected === true && telemetry.health === "stale") return "дані не оновлюються"
  // The camera's agent runs with no key the station knows (2.1.15: left from before a restart): it says why, not «не видно».
  var stuck = typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.stuckText : ""
  if (telemetry.connected !== true && stuck) return "немає даних: " + stuck
  if (telemetry.connected !== true) return root.fcSeen ? "немає даних від польотника" : "польотник не видно · політ без телеметрії"
  return "дані надходять" + (telemetry.provider && telemetry.provider !== "setup" ? " · " + telemetry.provider : "")
 }
 function videoValue2() {
  var d = linkDoctor.details
  var parts = []
  var codec = d.codec || ({h265: "H.265", h264: "H.264"})[(root.facts.video || {}).codec] || ""
  if (codec) parts.push(codec)
  if (video.width && video.height) parts.push(video.width + "×" + video.height)
  else if (linkMonitor.frameSize) parts.push(linkMonitor.frameSize)
  if (linkMonitor.fps) parts.push(linkMonitor.fps + " к/с")
  if (d.hasStream) parts.push((d.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с")
  var how = root.decodeText()
  if (how && parts.length) parts.push(how)
  return parts.length ? parts.join(" · ") : "немає даних"
 }
 // Who decodes the video and whether «Чіткість відео» enlarges/sharpens it (owner, 2026-12-06).
 function decodeText() {
  if (!root.decoder) return ""
  var sharp = typeof station !== "undefined" && station && station.videoSharpen === true
  return (root.decoder === "gpu" ? "відеокарта" : "процесор") + (sharp ? " · чіткість ↑" : "")
 }
 function videoDetail() {
  var d = linkDoctor.details
  var parts = []
  if (d.keyframeS) parts.push("повний кадр кожні " + String(d.keyframeS).replace(".", ",") + " с")
  var v = root.facts.video || {}
  var set = []
  if (v.size) set.push(v.size.replace("x", "×"))
  if (v.fps) set.push(v.fps + " к/с")
  if (v.bitrateKbps) set.push((v.bitrateKbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с")
  if (v.gopS) set.push("повний кадр кожні " + String(v.gopS).replace(".", ",") + " с")
  if (set.length) parts.push("у камері задано: " + set.join(", "))
  return parts.join(" · ")
 }
 function known(v) { return v !== undefined && v !== null && v !== "" && isFinite(Number(v)) && Number(v) >= 0 }
 function powerValue() {
  var t = telemetry, parts = []
  if (known(t.batteryVoltage) && Number(t.batteryVoltage) > 0) parts.push(Number(t.batteryVoltage).toFixed(1).replace(".", ",") + " В")
  if (known(t.cellVoltage) && Number(t.cellVoltage) > 0) parts.push(Number(t.cellVoltage).toFixed(2).replace(".", ",") + " В/банку" + (known(t.cellCount) && t.cellCount > 0 ? " (" + t.cellCount + "S)" : ""))
  if (known(t.current)) parts.push(Number(t.current).toFixed(1).replace(".", ",") + " А")
  if (known(t.consumedMah)) parts.push("спожито " + Math.round(t.consumedMah) + " мА·год")
  if (known(t.batteryRemaining)) parts.push("залишок " + Math.round(t.batteryRemaining) + "%")
  return parts.length ? parts.join(" · ") : "польотник не надсилає дані батареї"
 }
 readonly property bool gpsKnown: typeof gpsSource !== "undefined" && gpsSource !== null
 function gpsValue() {
  var t = telemetry
  if (t.gpsFix === undefined || t.gpsFix === null) return "польотник не надсилає дані GPS"
  var fix = Number(t.gpsFix), parts = [fix <= 1 ? "немає фіксу" : (fix === 2 ? "2D" : "3D-фікс")]
  if (known(t.satellites)) parts.push("супутників " + t.satellites)
  if (known(t.hdop)) parts.push("точність HDOP " + Number(t.hdop).toFixed(1).replace(".", ","))
  return parts.join(" · ")
 }
 // The camera's other streams (not the main one, not the map), with their window's frames per second.
 function otherStreams() {
  if (typeof extraWindows === "undefined" || !extraWindows) return []
  var wins = extraWindows.windows || [], out = []
  var list = extraWindows.sources || []
  for (var i = 0; i < list.length; i++) {
   var s = list[i]
   if (s.kind === "map") continue
   var w = s.slot >= 0 ? (wins[s.slot] || {}) : {}
   out.push({name: s.name, kind: s.kind, number: s.number, slot: s.slot, fps: w.fps || 0})
  }
  return out
 }
 // The capture card in a few words: its name and largest mode.
 function usbShort() {
  var usb = cameraFeatures.features.usb || {}
  if (!usb.device) return ""
  var modes = usb.modes || [], best = null
  for (var i = 0; i < modes.length; i++) {
   var m = modes[i], px = String(m.size).split("x").reduce(function(a, b) { return a * Number(b) }, 1)
   if (!best || px > best.px) best = {px: px, text: String(m.size).replace("x", "×") + " " + m.fps + " к/с"}
  }
  return usb.device + (best ? " · до " + best.text : "")
 }
 // A dot is a problem when it is red or amber; green and grey are fine or simply not used.
 function bad(c) { return Qt.colorEqual(c, root.red) || Qt.colorEqual(c, root.amber) }
 readonly property var health: cameraFeatures.features.health || ({})
 readonly property var trends: typeof hardwareTrends !== "undefined" ? hardwareTrends : null
 readonly property var autoFix: typeof hardwareAutoFix !== "undefined" ? hardwareAutoFix : null
 readonly property string armReason: typeof armBlock !== "undefined" && armBlock !== null && !check.setup ? (armBlock.reason || "") : ""
 readonly property var readiness: typeof armBlock !== "undefined" && armBlock !== null && !check.setup ? (armBlock.checklist || []) : []
 readonly property string trendWarning: trends !== null ? (trends.warning || "") : ""
 readonly property var topLine: check.top(root.armReason, root.trendWarning)
 function levelColor(lv) { return lv === "problem" || lv === "bad" ? red : (lv === "attention" || lv === "warn" ? amber : (lv === "ready" || lv === "ok" ? green : grey)) }
 function tintOf(lv) { return lv === "problem" ? theme.badTint : (lv === "attention" ? theme.warnTint : (lv === "ready" ? theme.okTint : theme.unknownTint)) }
 // An early warning by trend makes a fine group amber: «батарея сідає», «камера гріється».
 function withTrend(sum, warning) {
  if (sum.problem || !warning || check.setup) return sum
  return {level: "warn", brief: warning.split(":")[0], problem: true}
 }
 function tick(lv) { return lv === "ok" ? "✓" : (lv === "bad" ? "✗" : (lv === "warn" ? "!" : "—")) }

 // ---- The same pattern as «Зв’язок» and «Starlink» (owner 2026-12-15): the verdict → four big numbers → tiles → what to do
 // → folded diagnostics. A tile is one word or number; a click opens its line (the old row, with its buttons) under its group.
 signal openStarlink()
 signal openConnection()
 signal openRecording()  // «Запис» opens the recording settings
 signal openPresets()  // «Відео» opens the video presets
 property string sel: ""
 property string selGroup: ""
 property bool diagOpen: false
 // A tile with a window of its own opens it; the others show their line under the group (owner 2026-12-15: «Пульт» did nothing).
 // Returns true when a window was opened.
 function openOwnWindow(key) {
  if (key === "radio" || key === "ipc") openController()
  else if (key === "starlink") openStarlink()
  else if (key === "rec") openRecording()
  else if (key === "video") openPresets()
  else return false
  return true
 }
 function pick(group, key) {
  if (openOwnWindow(key)) return
  if (sel === key) { sel = ""; selGroup = "" } else { sel = key; selGroup = group }
 }
 function cap(s) { s = String(s || ""); return s.charAt(0).toUpperCase() + s.slice(1) }
 function warnBrief() {
  var f = check.first("warn"), n = check.count("warn")
  return f ? (f.verdict || f.brief) + (n > 1 ? " (+" + (n - 1) + ")" : "") : ""
 }
 // What to do about the first amber line; never a bare «це лише попередження» (owner 2026-12-15).
 function warnTodo() {
  var f = check.first("warn")
  return f && f.todo ? f.todo : "Нічого робити не треба: політ не заборонено."
 }
 readonly property bool armHeld: typeof cameraAgent !== "undefined" && cameraAgent !== null && cameraAgent.enabled === true
 // ONE plain sentence and one short line under it. Red = ARM is blocked (arm_block), yellow = a warning only.
 readonly property var verdict: {
  if (check.setup) return {level: "unknown", text: "Налаштування екрана · дрона немає", hint: "Камера й польотник не перевіряються."}
  if (root.armReason !== "") {
   var act = check.armAction(root.armReason)
   return {level: "problem", text: "Летіти не можна · " + root.armReason,
           hint: (act ? cap(act) + ". " : "") + (root.armHeld ? "Станція тримає тумблер ARM вимкненим, поки проблема не зникне."
                 : "Пульт підключено до польотника напряму: станція не може заборонити — не армте.")}
  }
  if (check.level === "problem") return {level: "problem", text: "Є несправність · " + check.first("bad").brief, hint: "Станція вже пробує виправити сама. Що зробити — нижче."}
  if (check.level === "attention") return {level: "attention", text: "Летіти можна · " + warnBrief(), hint: warnTodo()}
  if (root.trendWarning) return {level: "attention", text: "Летіти можна · " + root.trendWarning.split(":")[0], hint: root.trendWarning}
  if (check.level === "unknown") return {level: "unknown", text: "Перевіряю обладнання…", hint: "Ще не все перевірено."}
  return {level: "ready", text: "Летіти можна · усе працює", hint: "Станція перевіряє обладнання сама, постійно."}
 }
 function tintOf2(lv) { return lv === "bad" || lv === "problem" ? theme.badTint : (lv === "warn" || lv === "attention" ? theme.warnTint : (lv === "ok" || lv === "ready" ? theme.okTint : theme.unknownTint)) }

 // Four big numbers.
 function batteryBig() {
  var t = telemetry
  if (!fcLive || !known(t.batteryVoltage) || Number(t.batteryVoltage) <= 0) return "—"
  return Number(t.batteryVoltage).toFixed(1).replace(".", ",") + " В" + (known(t.batteryRemaining) ? " · " + Math.round(t.batteryRemaining) + "%" : "")
 }
 function gpsBig() {
  if (!fcLive) return "—"
  if (gpsKnown && gpsSource.noGps === true) return "немає модуля"
  return known(telemetry.satellites) ? String(telemetry.satellites) + " сат." : "—"
 }
 function tempBig() { return health.tempC !== undefined && health.tempC !== null && known(health.tempC) ? Math.round(health.tempC) + " °C" : "—" }
 function spaceBig() { return String(dvrRuntime.freeSpaceText || "").replace(/^вільно\s*/, "") || "—" }
 readonly property var numbers: [
  {key: "battery", name: "Батарея", value: batteryBig(), level: check.power.level},
  {key: "gps", name: "GPS", value: gpsBig(), level: check.gps.level},
  {key: "camera", name: "Камера", value: tempBig(), level: check.cameraHealth.level},
  {key: "record", name: "Запис на ПК", value: spaceBig(), level: check.recording.level}]

 // Tiles: one word or number each; «—» when the thing is not there or not known.
 function lv(l) { return l && l.level ? l.level : "off" }
 readonly property var dishD: typeof starlinkDish !== "undefined" && starlinkDish !== null ? (starlinkDish.details || ({})) : ({})
 readonly property string agentState: typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.agentText : ""
 readonly property var ipState: typeof cameraAgent !== "undefined" && cameraAgent !== null ? (cameraAgent.state || ({})) : ({})
 readonly property bool audioShown: typeof cameraAudio !== "undefined" && cameraAudio !== null && cameraAudio.state !== "off"
 readonly property bool pcKnown: typeof pcPower !== "undefined" && pcPower !== null
 function fcWord() { return check.setup ? "—" : (fcLive ? "є" : (fcSeen ? "немає" : "не видно")) }
 function fpsWord() {
  if (check.setup) return "—"
  if (typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.lost) return "немає"
  return linkMonitor.fps ? linkMonitor.fps + " к/с" : "—"
 }
 function agentWord() { return agentState === "" ? "—" : (agentState.indexOf("працює") === 0 ? "працює" : (agentState === "не відповідає" ? "мовчить" : "—")) }
 function radioWord() { return check.setup ? "—" : (check.radioMissing ? "немає" : (check.controller.level === "ok" ? "є" : (check.controller.level === "off" ? "—" : "увага"))) }
 function ipWord() {
  var l = ipState.level || ""
  return check.setup ? "—" : (l === "ready" || l === "ok" ? "є" : (l === "attention" ? "увага" : (l === "problem" ? "✗" : "—")))
 }
 function pcWord() { return !pcKnown ? "—" : (pcPower.level === "ok" ? "не засне" : (pcPower.level === "warn" ? "увага" : "—")) }
 readonly property var droneTiles: [
  {key: "fc", name: "Польотник", value: fcWord(), level: lv(check.fc), has: true},
  {key: "power", name: "Живлення", value: fcLive && known(telemetry.batteryVoltage) && Number(telemetry.batteryVoltage) > 0 ? Number(telemetry.batteryVoltage).toFixed(1).replace(".", ",") + " В" : "—", level: lv(check.power), has: fcLive},
  {key: "gps", name: "GPS", value: gpsBig() === "немає модуля" ? "немає" : (known(telemetry.satellites) && fcLive ? telemetry.satellites + " сат." : "—"), level: lv(check.gps), has: fcLive},
  {key: "starlink", name: "Starlink", value: dishD.side === undefined ? "—" : (lv(check.starlink) === "ok" ? "ок" : "увага"), level: lv(check.starlink), has: dishD.side !== undefined}]
 readonly property var cameraTiles: [
  {key: "video", name: "Відео", value: fpsWord(), level: lv(check.camera), has: true},
  {key: "audio", name: "Звук", value: audioShown && cameraAudio.state === "playing" ? "грає" : "—", level: lv(check.audio), has: audioShown},
  {key: "firmware", name: "Прошивка", value: facts.version || "—", level: lv(check.software), has: true},
  {key: "agent", name: "Агент", value: agentWord(), level: lv(check.agent), has: agentState !== ""}]
 readonly property var pcTiles: [
  {key: "radio", name: "Пульт", value: radioWord(), level: lv(check.radio), has: true},
  {key: "ipc", name: "Керування", value: ipWord(), level: ipState.level === "problem" ? "bad" : (ipState.level === "attention" ? "warn" : (ipState.level === "ready" || ipState.level === "ok" ? "ok" : "off")), has: typeof cameraAgent !== "undefined" && cameraAgent !== null && !check.setup},
  {key: "rec", name: "Запис", value: dvrRuntime.recording ? "іде" : (dvrRuntime.lowSpace ? "мало місця" : "вимк."), level: lv(check.recording), has: true},
  {key: "pc", name: "ПК", value: pcWord(), level: lv(check.pc), has: pcKnown}]
 readonly property var streamTiles: {
  var list = otherStreams(), out = []
  for (var i = 0; i < list.length; i++) {
   var s = list[i]
   out.push({key: "stream" + s.number, name: s.name, value: s.slot < 0 ? "пауза" : (s.fps > 0 ? s.fps + " к/с" : "…"), level: lv(check.streams[i]), has: true})
  }
  return out
 }

 // «Що зробити перед зльотом»: the problems of «Готовність до зльоту» (arm_block) + the missing radio, each with its action.
 readonly property var todo: {
  var out = []
  for (var i = 0; i < root.readiness.length; i++) {
   var r = root.readiness[i]
   if (r.level !== "ok") out.push({key: r.key, label: r.label, level: r.level, text: r.text})
  }
  if (check.radioMissing) out.push({key: "radio", label: "Пульт", level: "warn", text: "не підключено: станція не керує дроном, лише дивиться"})
  return out
 }
 function howTo(key) {
  return ({battery: "Замініть акумулятор на заряджений.",
           video: "Станція відновлює відео сама: зачекайте кілька секунд.",
           control: "Подробиці — у вікні «Зв’язок» (або Starlink, якщо причина в антені).",
           fc: "Перезапустіть камеру: під час увімкнення вона сама шукає польотник.",
           gps: "Дочекайтеся 3D-фіксу під відкритим небом.",
           temp: "Дайте камері охолонути: не тримайте дрон на сонці.",
           armguard: "Призначте ARM на тумблер (AUX) у польотнику: станція прочитає це сама й зможе його втримати.",
           radio: "Підключіть пульт кабелем USB і натисніть «Налаштувати»."})[key] || ""
 }
 // The action of a row, or null: {text, run}.
 function actionOf(item) {
  if (item.key === "control") return String(item.text).indexOf("Starlink") >= 0 ? {text: "Відкрити Starlink", id: "starlink"} : {text: "Відкрити «Зв’язок»", id: "link"}
  if (item.key === "gps" && gpsKnown && !gpsSource.quiet) return {text: "Не вважати за проблему", id: "gps"}
  if (item.key === "radio") return {text: "Налаштувати", id: "radio"}
  return null
 }
 function runAction(id) {
  if (id === "starlink") openStarlink()
  else if (id === "link") openConnection()
  else if (id === "gps") gpsSource.setIgnored(true)
  else if (id === "radio") openController()
 }

 // The sheet is as tall as its content (the sheet adds its own margins).
 readonly property real fitHeight: hwHeader.height + 8 + hwColumn.implicitHeight

 // A tile: its name and one word; a click opens its line under the group.
 component Tile: Rectangle {
  id: tile
  property var rec: ({})
  property string groupName: ""  // not «group»: the card's id has that name and a property shadowed it
  readonly property bool chosen: root.sel === rec.key
  readonly property string valueText: rec.value
  objectName: "hardwareTile_" + rec.key
  Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.preferredHeight: 50
  radius: 8
  color: root.tintOf2(rec.level)
  border.width: chosen ? 3 : 1
  border.color: chosen ? root.fg : root.levelColor(rec.level)
  Column {
   anchors.centerIn: parent
   width: parent.width - 12
   spacing: 1
   Text { width: parent.width; text: rec.name; color: root.sub; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight }
   Text {
    width: parent.width; text: rec.value; font.pixelSize: 16; font.bold: true; horizontalAlignment: Text.AlignHCenter
    elide: Text.ElideRight
    color: rec.level === "bad" || rec.level === "warn" ? root.levelColor(rec.level) : root.fg
   }
  }
  TapHandler { onTapped: root.pick(tile.groupName, tile.rec.key) }
 }
 // A group card: its name and state, four tiles, and under them the line of the chosen tile.
 component Group: Rectangle {
  id: group
  property string name: ""
  property var summary: ({level: "ok", brief: "", problem: false})
  property var tiles: []
  property string hint: ""
  default property alias lines: det.data
  readonly property var chosenTile: {
   for (var i = 0; i < tiles.length; i++) if (tiles[i].key === root.sel) return tiles[i]
   return null
  }
  objectName: "hardwareGroup_" + name
  Layout.fillWidth: true
  implicitHeight: body.implicitHeight + 20
  radius: 10
  color: theme.surface2
  ColumnLayout {
   id: body
   anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 10
   spacing: 8
   RowLayout {
    objectName: "hardwareGroupHead_" + group.name
    Layout.fillWidth: true
    spacing: 8
    Rectangle { width: 12; height: 12; radius: 6; color: root.levelColor(group.summary.level) }
    Text { text: group.name; color: root.fg; font.pixelSize: 16; font.bold: true }
    Text { objectName: "hardwareGroupBrief_" + group.name; text: group.summary.brief || ""; color: group.summary.problem ? root.levelColor(group.summary.level) : root.sub; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
    HoverHandler { id: headHover }
    ToolTip { visible: headHover.hovered && group.hint !== ""; text: group.hint; delay: 700; timeout: 10000 }
   }
   GridLayout {
    objectName: "hardwareTiles_" + group.name
    Layout.fillWidth: true
    columns: 4; columnSpacing: 8; rowSpacing: 8
    uniformCellWidths: true
    Repeater { model: group.tiles; Tile { required property var modelData; rec: modelData; groupName: group.name } }
   }
   Rectangle {
    objectName: "hardwareDetail_" + group.name
    visible: root.selGroup === group.name && root.sel !== "" && group.chosenTile !== null
    Layout.fillWidth: true
    implicitHeight: det.implicitHeight + 16
    radius: 8
    color: theme.surface
    ColumnLayout {
     id: det
     anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
     spacing: 6
     Text {
      objectName: "hardwareNoData"
      visible: group.chosenTile !== null && group.chosenTile.has === false
      text: "Цього тут немає або воно ще не видно."
      color: root.sub; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
    }
   }
  }
 }
 // A line in a detail card: shown while its tile is chosen (or, for the diagnostics, while they are open).
 component Line_: CompactLine {
  property bool show: true
  property string tile: ""
  property bool diag: false
  visible: show && (diag ? root.diagOpen : root.sel === tile)
  folds: false
  detailShown: true
  titleWidth: 120
  titlePx: 14
  detailPx: 13
 }

 // The title and «Закрити» stand still; only the cards under them scroll (owner 2.1.14: scrolled down, the window
 // could not be closed).
 RowLayout {
  id: hwHeader
  objectName: "hardwareHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  Text {
   objectName: "hardwareTitle"
   text: "Обладнання" + (devicesModel.activeName ? " · " + devicesModel.activeName : "")
   color: root.fg; font.pixelSize: 20; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true
  }
  Button { objectName: "closeHardware"; text: "Закрити"; font.pixelSize: 15; implicitHeight: theme.target - 6; onClicked: root.closeRequested() }
 }
 Flickable {
  id: hwScroll
  objectName: "hardwareScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: hwHeader.bottom; anchors.topMargin: 8
  contentHeight: hwColumn.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: hwScroll.contentHeight > hwScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
 ColumnLayout {
  id: hwColumn
  width: hwScroll.width - theme.scrollGutter
  spacing: 10

  // 2. The verdict: one sentence, coloured by level, and one short line.
  Rectangle {
   id: topBox
   objectName: "hardwareTop"
   Layout.fillWidth: true
   implicitHeight: topCol.implicitHeight + 24
   radius: 10
   color: root.tintOf(root.verdict.level)
   border.color: root.levelColor(root.verdict.level)
   border.width: 2
   ColumnLayout {
    id: topCol
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12
    spacing: 4
    Text { objectName: "hardwareTopText"; text: root.verdict.text; color: root.levelColor(root.verdict.level); font.pixelSize: 20; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
    Text { objectName: "hardwareSummary"; text: root.verdict.hint; color: root.sub; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
   }
   HoverHandler { id: topHover }
   ToolTip { visible: topHover.hovered; text: "Головне про обладнання: чи можна летіти, а якщо ні — чому і що зробити."; delay: 700; timeout: 10000 }
  }

  // 3. The numbers in ONE low row.
  StatRow {
   objectName: "hardwareNumbers"
   Layout.fillWidth: true
   items: root.numbers.map(function (n) { return {obj: "hardwareBig_" + n.key, label: n.name, value: n.value, level: n.level} })
  }

  // 4. Three groups of four tiles (+ the camera's other streams, a small group of their own).
  Group {
   name: "Дрон"
   summary: root.withTrend(check.group(check.droneLines), root.trends !== null ? root.trends.cellWarning : "")
   hint: "Польотник дрона: його дані, батарея, GPS і антена Starlink."
   tiles: root.droneTiles
   Line_ {
    id: fcLine
    tile: "fc"
    objectName: "hardwareFlightController"
    title: "Польотник"
    hint: "Чи приходять дані від польотника (батарея, GPS, висота). Без них камера летить, але без телеметрії."
    value: check.setup ? "дрона немає · налаштування екрана" : root.fcValue()
    detail: root.fcLive || root.fcSeen ? "" : "Камера летить і без польотника, але без телеметрії: немає батареї, GPS, висоти й «додому». Якщо польотник підключений — перезапустіть камеру: під час увімкнення вона сама шукає його на своїх портах."
    dot: root.dotOf(check.fc)
   }
   Line_ {
    id: powerLine
    tile: "power"
    objectName: "hardwarePower"
    show: root.fcLive
    title: "Живлення"
    hint: "Батарея дрона: напруга, напруга на банку, струм, залишок. Лінія праворуч — як змінювалась напруга банки за 2 хвилини."
    value: root.powerValue()
    detail: "Банка: до 3,5 В — добре, 3,3–3,5 В — жовтий, нижче 3,3 В — червоний. Що польотник не надсилає, не показується."
    dot: root.dotOf(check.power)
    beforeArrow: Sparkline {
     objectName: "hardwareCellSpark"
     visible: root.trends !== null && (root.trends.cellPoints || []).length > 1
     points: root.trends !== null ? root.trends.cellPoints : []
     minSpan: 0.1
     color: root.trends !== null && root.trends.cellWarning ? root.amber : powerLine.dot
    }
    below: Text {
     objectName: "hardwareCellTrend"
     visible: text !== ""
     text: root.trends !== null ? (root.trends.cellWarning || "") : ""
     color: root.amber; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
   Line_ {
    id: gpsLine
    tile: "gps"
    objectName: "hardwareGps"
    show: root.fcLive
    title: "GPS дрона"
    hint: "Чи знає дрон, де він: без 3D-фіксу «додому» не повернеться. Дрон без GPS станція бачить сама — тоді це не проблема; координати тоді можуть бути від антени Starlink на дроні."
    value: root.gpsKnown ? gpsSource.value : root.gpsValue()
    dot: root.dotOf(check.gps)
    // Б (owner 2026-12-10): for this drone only and for good; given back in the camera's ⚙.
    below: Button {
     objectName: "hardwareGpsIgnore"
     visible: root.gpsKnown && !gpsSource.quiet && root.bad(gpsLine.dot)
     height: 36; font.pixelSize: 14; text: "Не вважати за проблему"
     onClicked: gpsSource.setIgnored(true)
     HoverHint { text: "Для цього дрона попередження про GPS більше не показується (назавжди). Повернути — у ⚙ камери на головному екрані."; delay: 600 }
    }
   }
   // The dish's health and power (owner 2026-12-11, proposal 10): its self-test, watts, heat, a speed limit.
   Line_ {
    tile: "starlink"
    objectName: "hardwareStarlinkHealth"
    readonly property var dish: root.dishD
    readonly property var st: dish.side === "ground" ? ((starlinkDish.ground || {}).status || ({})) : (dish.side === "drone" ? (starlinkDish.status || ({})) : ({}))
    readonly property var problems: (st.alerts || []).concat(dish.selfTest === "failed" ? ["самоперевірка: " + dish.selfTestText] : []).concat(dish.speedLimited ? ["швидкість: " + dish.speedLimited] : [])
    show: dish.side !== undefined
    title: "Starlink"
    hint: "Здоров’я антени Starlink: її самоперевірка, скільки ватів вона бере, перегрів і обмеження швидкості. Подробиці — у вікні Starlink."
    value: show ? [dish.sideText === "Starlink" ? "" : (dish.side === "drone" ? "на дроні" : "біля ПК"),
                   dish.selfTest === "passed" ? "самоперевірка ✓" : (dish.selfTest === "failed" ? "самоперевірка ✗" : ""),
                   (dish.power || {}).nowW !== undefined ? dish.power.nowW + " Вт (до " + dish.power.maxW + ")" : "",
                   (st.alertsShort || []).join(", "),
                   dish.speedLimited ? "швидкість обмежена" : ""].filter(function (x) { return x !== "" }).join(" · ") : ""
    detail: problems.length ? "Антена каже: " + problems.join("; ") + "." : ""
    dot: root.dotOf(check.starlink)
    below: Button { text: "Відкрити Starlink"; height: 36; font.pixelSize: 14; onClicked: root.openStarlink() }
   }
  }

  Group {
   name: "Камера"
   summary: root.withTrend(check.group(check.cameraLines), root.trends !== null ? root.trends.tempWarning : "")
   hint: "Камера на дроні: відео, звук, прошивка й наші програми на ній."
   tiles: root.cameraTiles
   Line_ {
    id: camLine
    tile: "video"
    objectName: "hardwareCamera"
    title: "Кам 1"
    hint: "Головне відео з камери: розмір, кадри за секунду, бітрейт і хто його розкодовує на ПК."
    // Fewer frames than set (real SSC30KQ 2026-12-10: 5 instead of 30): the reason in place of the figures, which unfold.
    readonly property string fpsNote: typeof videoPresets !== "undefined" && videoPresets !== null && videoPresets.fpsNote ? videoPresets.fpsNote : ""
    value: check.setup ? "дрона немає · налаштування екрана" : (linkMonitor.lost ? "немає кадрів " + linkMonitor.lostSeconds + " с · відновлюю" : (fpsNote || root.videoValue2()))
    detail: [fpsNote ? root.videoValue2() : "", root.facts.summary || devicesModel.activeName || "", root.videoDetail()].filter(function(p) { return p }).join(" · ")
    dot: root.dotOf(check.camera)
   }
   // Sound from the camera's microphone (owner, 2026-12-09): what the station hears; nothing to set up.
   Line_ {
    id: audioLine
    tile: "audio"
    objectName: "hardwareAudio"
    show: root.audioShown
    title: "Звук"
    hint: "Звук з мікрофона камери, який чути на цьому ПК."
    value: cameraAudio.text
    detail: "Звук з мікрофона камери: станція приймає його разом з відео й грає на цьому ПК. Вимкнути/увімкнути — клавіша M або значок звуку зліва; гучність — ⚙ біля значка. У запис і трансляцію звук іде завжди."
    dot: root.dotOf(check.audio)
   }
   // R2 idea 6 (owner, 2026-12-04): the camera's software follows the station.
   Line_ {
    id: softwareLine
    tile: "firmware"
    objectName: "hardwareCameraSoftware"
    readonly property string firmware: [root.facts.firmware, root.facts.variant === "uhyliant" ? "" : root.facts.variant, root.facts.version].filter(function(p) { return p }).join(" ")
    title: "ПЗ камери"
    hint: "Яка прошивка стоїть на камері і чи є новіша."
    // Our firmware: its own version from /etc/os-release (camera_features), «Uhiles 0.2.1 · перевірена».
    readonly property string ours: typeof cameraFeatures !== "undefined" && cameraFeatures !== null ? cameraFeatures.softwareText : ""
    value: ours || firmware || "версію ще не прочитано"
    detail: "Наші доповнення на камері (сторож, агент) станція оновлює сама до своєї версії — лише на землі. Застарілу прошивку OpenIPC станція не пускає в політ; новішу ставить кнопка «Оновити» на картці камери на головному екрані."
    dot: root.dotOf(check.software)
   }
   // Our agent on the camera (P0.12 step 1): it sends the camera's status 2×/s; the station starts it by itself.
   Line_ {
    id: agentLine
    tile: "agent"
    objectName: "hardwareCameraAgent"
    readonly property string state: root.agentState
    show: state !== ""
    title: "Агент камери"
    hint: "Наша маленька програма на камері, яка двічі на секунду розповідає станції, як справи в камери. Перестала відповідати — станція сама запускає її знову."
    value: state
    detail: "Наша маленька програма на камері: двічі на секунду шле станції температуру, завантаження процесора й бітрейт. Станція ставить і запускає її сама. Дроном вона керує, коли пульт підключено через наш скрипт: це вмикається само, лише коли дрон на землі."
    dot: root.dotOf(check.agent)
   }
  }

  Group {
   name: "ПК"
   summary: check.group(check.pcLines)
   hint: "Цей комп’ютер: пульт і керування дроном через станцію, запис польоту і чи не засне Windows."
   tiles: root.pcTiles
   Line_ {
    id: controllerLine
    tile: "radio"
    objectName: "hardwareController"
    title: "Пульт"
    hint: "Пульт, підключений до цього ПК: як станція його бачить і які перемикачі призначено."
    // No radio = amber: the station only watches (check.radio).
    value: check.radioMissing ? "⚠ Пульт не підключено: станція не керує дроном, лише дивиться" : (controllerRuntime.summary || "немає даних")
    detail: check.radioMissing ? controllerRuntime.summary : ""
    dot: root.dotOf(check.radio)
    below: [
     Button {
      objectName: "hardwareControllerSetup"
      height: 36; font.pixelSize: 14; text: "Налаштувати"
      onClicked: root.openController()
      HoverHint { text: "Стіки, перемикачі й керування дроном через станцію."; delay: 600 }
     },
     Text {
      objectName: "hardwareControllerInfo"
      visible: !check.radioMissing
      text: root.controllerInfo().join("\n")
      color: root.sub; font.pixelSize: 13; lineHeight: 1.2; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
    ]
   }
   // The controls over IP (owner 2026-12-10): no switch, they come on by themselves — here their state or why not.
   Line_ {
    tile: "ipc"
    objectName: "hardwareIpControl"
    readonly property var st: root.ipState
    show: typeof cameraAgent !== "undefined" && cameraAgent !== null && !check.setup
    title: "Керування пультом"
    hint: "Канали пульта через станцію й камеру в польотник. Вмикається само, коли пульт (наш скрипт), камера й польотник на місці, а дрон точно на землі."
    value: st.text || "—"
    dot: root.levelColor(st.level === "unknown" ? "" : (st.level || ""))
   }
   Line_ {
    id: recLine
    tile: "rec"
    objectName: "hardwareRecording"
    title: "Запис на ПК"
    hint: "Чи пишеться відео польоту на цей ПК і скільки місця лишилось."
    value: (dvrRuntime.recording ? "йде запис " + dvrRuntime.elapsedText : "запис вимкнено") + (dvrRuntime.freeSpaceText ? " · " + dvrRuntime.freeSpaceText : "")
    dot: root.dotOf(check.recording)
   }
   Line_ {
    tile: "pc"
    objectName: "hardwarePc"
    show: root.pcKnown
    title: "ПК"
    hint: "Чи не засне й не перезавантажиться Windows посеред польоту."
    value: show ? pcPower.text : ""
    detail: "Поки йде політ, Windows не засинає, не вимикає й не пригашує екран і не перезавантажується на оновлення. Примусове перезавантаження (адміністратора) жодна програма не зупинить — тому перезавантажуйте ПК до польоту, коли Windows цього чекає."
    dot: root.dotOf(check.pc)
   }
  }

  // The camera's other streams (Кам 2: the thermal camera on its USB capture card...): a small group of their own.
  Group {
   name: "Інші камери"
   visible: root.streamTiles.length > 0
   summary: check.group(check.streams)
   hint: "Інші потоки камери (наприклад, тепловізор) і скільки кадрів за секунду доходить у їхні вікна."
   tiles: root.streamTiles
   Repeater {
    id: streamRepeater
    model: root.otherStreams()
    Line_ {
     required property var modelData
     required property int index
     tile: "stream" + modelData.number
     objectName: "hardwareStream" + modelData.number
     readonly property string usb: modelData.kind === "thermal" ? root.usbShort() : ""
     title: modelData.name + (modelData.kind === "thermal" ? " · тепловізор" : "")
     hint: "Ще один потік камери (наприклад, тепловізор) і скільки кадрів за секунду доходить у його вікно."
     value: (modelData.slot < 0 ? "на паузі" : (modelData.fps > 0 ? modelData.fps + " к/с" : "підключення…")) + (usb ? " · " + usb : "")
     detail: modelData.kind === "thermal" ? cameraFeatures.usbText : ""
     dot: root.dotOf(check.streams[index] || {level: "off"})
    }
   }
  }

  // 5. «Що зробити перед зльотом»: hidden when there is nothing to do.
  Rectangle {
   id: todoBox
   objectName: "hardwareTodo"
   visible: root.todo.length > 0
   Layout.fillWidth: true
   implicitHeight: todoCol.implicitHeight + 24
   radius: 10
   color: theme.surface2
   ColumnLayout {
    id: todoCol
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12
    spacing: 10
    Text { text: "Що зробити перед зльотом"; color: root.fg; font.pixelSize: 16; font.bold: true }
    Repeater {
     objectName: "hardwareTodoList"
     model: root.todo
     ColumnLayout {
      id: item
      required property var modelData
      property bool howOpen: false
      readonly property var act: root.actionOf(modelData)
      objectName: "hardwareTodoItem_" + modelData.key
      Layout.fillWidth: true
      spacing: 6
      RowLayout {
       Layout.fillWidth: true
       spacing: 8
       Text { text: root.tick(item.modelData.level); color: root.levelColor(item.modelData.level); font.pixelSize: 15; font.bold: true; Layout.preferredWidth: 16; Layout.alignment: Qt.AlignTop }
       Text { text: item.modelData.label; color: root.fg; font.pixelSize: 14; font.bold: true; Layout.preferredWidth: 90; Layout.alignment: Qt.AlignTop }
       Text { text: item.modelData.text; color: root.fg; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
      }
      RowLayout {
       Layout.fillWidth: true; Layout.leftMargin: 24
       spacing: 8
       Button { objectName: "hardwareTodoHow_" + item.modelData.key; text: "Як?"; font.pixelSize: 14; implicitHeight: 36; onClicked: item.howOpen = !item.howOpen }
       Button {
        objectName: "hardwareTodoAction_" + item.modelData.key
        visible: item.act !== null
        text: item.act ? item.act.text : ""
        font.pixelSize: 14; implicitHeight: 36
        onClicked: root.runAction(item.act.id)
       }
       Item { Layout.fillWidth: true }
      }
      Text {
       objectName: "hardwareTodoHowText_" + item.modelData.key
       visible: item.howOpen
       text: root.howTo(item.modelData.key)
       color: root.sub; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true; Layout.leftMargin: 24
      }
     }
    }
   }
   HoverHandler { id: readyHover }
   ToolTip { visible: readyHover.hovered; text: "Те саме, через що станція забороняє ARM (червоне), і що лише попереджає (жовте)."; delay: 700; timeout: 10000 }
  }

  // 6. «Для діагностики»: what only a technician needs. Folded.
  Rectangle {
   id: diagBox
   objectName: "hardwareDiag"
   Layout.fillWidth: true
   implicitHeight: diagCol.implicitHeight + 24
   radius: 10
   color: theme.surface2
   ColumnLayout {
    id: diagCol
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12
    spacing: 8
    Text {
     objectName: "hardwareDiagToggle"
     text: (root.diagOpen ? "▾" : "▸") + " Для діагностики"
     color: root.fg; font.pixelSize: 16; font.bold: true; Layout.fillWidth: true
     TapHandler { onTapped: root.diagOpen = !root.diagOpen }
    }
    ColumnLayout {
     objectName: "hardwareDiagBody"
     visible: root.diagOpen
     Layout.fillWidth: true
     spacing: 8
     Line_ {
      id: fcLinkLine
      diag: true
      objectName: "hardwareFcLink"
      title: "Порт польотника"
      hint: "Через який порт камери станція чує польотник. Камера шукає його сама під час увімкнення."
      value: fcLink.text
      detail: "Станція сама знаходить порт, протокол і швидкість і шукає знову, поки не знайде (лише коли дрон не заармлено). Після перезапуску камери станція сама перечитує, який польотник знайшла камера. Без польотника камера теж летить."
      dot: root.dotOf(check.fcLinkState)
      below: [
       // The flight controller as a port on this PC (owner, 2026-12-03): configurators connect here.
       Text {
        objectName: "fcPortBridge"
        visible: fcLink.streaming && typeof fcPortBridge !== "undefined" && fcPortBridge !== null
        text: visible ? "На цьому ПК: " + fcPortBridge.text + " (налаштовуйте лише на землі)" : ""
        color: root.sub; font.pixelSize: 13; wrapMode: Text.WordWrap
        Layout.fillWidth: true
       }
      ]
     }
     Line_ {
      id: usbLine
      diag: true
      objectName: "hardwareUsbVideo"
      // Only while the USB video is not working: once it is, it is the stream line.
      show: !(cameraFeatures.features.usb || {}).enabled && !!(cameraFeatures.features.usb || {}).device
      title: "USB-відео"
      hint: "Камера, підключена до основної через USB (тепловізор чи плата захоплення)."
      value: cameraFeatures.usbText
      dot: root.dotOf(check.usb)
     }
     Line_ {
      id: healthLine
      diag: true
      objectName: "hardwareCameraHealth"
      title: "Стан камери"
      hint: "Чи працює відеосервіс камери, температура її чипа й завантаження процесора. Лінія праворуч — як змінювалась температура за 2 хвилини."
      value: cameraFeatures.healthText
      detail: root.health.tempC !== undefined && root.health.tempC !== null ? "Чип до 80 °C — добре, 80–90 °C — гарячий, від 90 °C — перегрів: камера може пригальмовувати або перезапуститися." : ""
      dot: root.dotOf(check.cameraHealth)
      beforeArrow: Sparkline {
       objectName: "hardwareTempSpark"
       visible: root.trends !== null && (root.trends.tempPoints || []).length > 1
       points: root.trends !== null ? root.trends.tempPoints : []
       color: root.trends !== null && root.trends.tempWarning ? root.amber : healthLine.dot
      }
      below: Text {
       objectName: "hardwareTempTrend"
       visible: text !== ""
       text: root.trends !== null ? (root.trends.tempWarning || "") : ""
       color: root.amber; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
      }
     }
     // «Підготовка камери» (camera_prepare): what the station put on this camera after flashing.
     Line_ {
      diag: true
      objectName: "hardwareCameraPrepare"
      readonly property bool known: typeof cameraPrepare !== "undefined" && cameraPrepare !== null && root.deviceId !== ""
      readonly property var p: known ? (cameraPrepare.states, cameraPrepare.preparedFor(root.deviceId)) : ({})
      readonly property string busyText: known ? (cameraPrepare.states, cameraPrepare.stateText(root.deviceId)) : ""
      function mark(ok) { return ok ? "✓" : "✗" }
      show: known
      title: "Підготовка"
      hint: "Що станція сама налаштувала на камері після прошивки. Не вдалося — станція пробує ще раз."
      // Uhiles: SSH by the station's key only (no password) and WireGuard (owner 10Б).
      function parts() {
       var wg = (p.wireguard || {}).state
       return ["вхід ключем ✓", "агент " + mark(p.agent), "сторож " + mark(p.guard), "забування " + mark(p.guard), "WireGuard " + (wg === "ok" ? "✓" : wg === "failed" ? "✗" : "— (лише локальна мережа)"), "відео " + mark(p.video)]
      }
      value: busyText !== "" ? busyText : (p.v ? parts().join(" · ") : "ще не підготовлено")
      detail: "Після прошивки Uhiles станція сама перевіряє вхід ключем станції, агента, сторожа, «забування після вимкнення» і WireGuard, перевіряє відео й додає камеру на головний екран. Якщо щось не вдалося — станція сама пробує ще раз."
      dot: root.dotOf(check.prepare)
     }
     // The station's own fixes (point 4): what it fixed in the last minute, or what it is fixing now.
     Text {
      objectName: "hardwareAutoFix"
      readonly property string done: root.autoFix !== null ? (root.autoFix.note || "") : ""
      readonly property string busy: root.autoFix !== null ? (root.autoFix.working || "") : ""
      visible: !check.setup && (done !== "" || busy !== "")
      text: done !== "" ? done : "Виправляю сама: " + busy
      color: done !== "" ? root.green : root.amber
      font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
      HoverHandler { id: fixHover }
      ToolTip { visible: fixHover.hovered; text: "Станція сама перезапускає агента камери, повторює підготовку й перечитує, який польотник знайшла камера. Ніколи — коли дрон заармлено, і ніколи не перезавантажує камеру."; delay: 700; timeout: 10000 }
     }
     Text {
      objectName: "hardwareSoftwareInfo"
      text: "ПЗ камери: " + softwareLine.value
      color: root.sub; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
    }
   }
  }
 }
 }
}
