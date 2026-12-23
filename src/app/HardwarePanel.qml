import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Обладнання» in the approved design (owner 2026-12-15, docs/design/windows-concept/1-windows-compact.html and
// 2-windows-expanded.html): the header (drone · camera id · ×), the verdict (the most important hardware issue; the same
// verdicts as the flight bar: HardwareCheck), six numbers, the camera's temperature and the cell voltage of the last
// 15 minutes, one row per part (camera · flight controller · Starlink · broadcast · PC; a click unfolds its numbers or
// opens its window) and «Для діагностики» folded. Only the hardware: the link is «Зв’язок»'s.
// Values come from live data only; what is not known is «—», never guessed. Nothing here blocks: no IO, no subprocess.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openController()  // the «Пульт» row: the sticks, the switches, the flight mode
 signal openStarlink()
 signal openConnection()
 signal openRecording()  // «ПК» opens the recording settings
 signal openBroadcast()  // «Трансляція»: its settings window
 signal openPresets()  // «Пресет» opens the video presets
 signal openCameraSettings()  // «⚙ Камера»: the camera's own window on the home screen
 property bool cameraSettingsWired: false  // the sheet says whether it can open the camera's ⚙; the button hides otherwise
 property var video: ({})
 property string decoder: ""  // who decodes the main video: "gpu" / "cpu" (LowLatencyPlayer.decoder)
 property var telemetry: ({})
 // The rows unfolded and «Для діагностики» (the unfolded mockup has the camera and the broadcast open together).
 property bool cameraOpen: false
 property bool fcOpen: false
 property bool broadcastOpen: false
 property alias diagOpen: diag.open
 // The unfolded look (2-windows-expanded.html): the rows show their ⌄/› and the diagnostics a heading.
 readonly property bool expanded: diagOpen || cameraOpen || fcOpen || broadcastOpen
 // The same verdicts as the flight bar's «Обладнання» (owner, 2026-12-05: the bar said «усе працює» over a red line).
 HardwareCheck { id: check; video: root.video; telemetry: root.telemetry }
 function levelOf(l) { return l && l.level ? l.level : "off" }

 readonly property string deviceId: typeof devicesModel !== "undefined" && devicesModel !== null ? devicesModel.activeId : ""
 readonly property var facts: typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null ? (connectionsRuntime.cameraFacts[deviceId] || ({})) : ({})
 readonly property bool featuresKnown: typeof cameraFeatures !== "undefined" && cameraFeatures !== null
 readonly property var health: featuresKnown ? ((cameraFeatures.features || {}).health || ({})) : ({})
 readonly property var trends: typeof hardwareTrends !== "undefined" ? hardwareTrends : null
 readonly property var autoFix: typeof hardwareAutoFix !== "undefined" ? hardwareAutoFix : null
 readonly property bool presetsKnown: typeof videoPresets !== "undefined" && videoPresets !== null
 readonly property bool agentKnown: typeof cameraAgent !== "undefined" && cameraAgent !== null
 readonly property bool bcKnown: typeof broadcastRuntime !== "undefined" && broadcastRuntime !== null
 readonly property bool dvrKnown: typeof dvrRuntime !== "undefined" && dvrRuntime !== null
 readonly property bool pcKnown: typeof pcPower !== "undefined" && pcPower !== null
 readonly property bool gpsKnown: typeof gpsSource !== "undefined" && gpsSource !== null
 readonly property bool audioShown: typeof cameraAudio !== "undefined" && cameraAudio !== null && cameraAudio.state !== "off"
 readonly property var hist: trends !== null && trends.history ? trends.history : ({})
 readonly property var dishD: typeof starlinkDish !== "undefined" && starlinkDish !== null ? (starlinkDish.details || ({})) : ({})
 readonly property string agentState: agentKnown ? (cameraAgent.agentText || "") : ""
 readonly property var ipState: agentKnown ? (cameraAgent.state || ({})) : ({})
 // The flight controller's data arrive now (not only the old ones kept).
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale"
 // Seen in this flight and then lost = a fault (red); never seen = a warning only (owner, 2026-12-05).
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 readonly property string armReason: typeof armBlock !== "undefined" && armBlock !== null && !check.setup ? (armBlock.reason || "") : ""
 // Only the dish's update ban blocks: told in the «Starlink» window and the message line, not here.
 readonly property bool armByDishOnly: typeof armBlock !== "undefined" && armBlock !== null && armBlock.zone === "starlink"
 readonly property bool armByRestart: typeof armBlock !== "undefined" && armBlock !== null && armBlock.zone === "restart"
 readonly property var readiness: typeof armBlock !== "undefined" && armBlock !== null && !check.setup ? (armBlock.checklist || []) : []
 readonly property string trendWarning: trends !== null ? (trends.warning || "") : ""
 readonly property bool armHeld: agentKnown && cameraAgent.enabled === true
 // «Перезавантажити камеру» (owner 2026-12-16: in the air too). In the air = as «Вийти» and Starlink ask it: armed,
 // or the flight controller was seen and its data are gone.
 readonly property bool guardKnown: typeof cameraGuard !== "undefined" && cameraGuard !== null
 readonly property bool cameraRebooting: guardKnown && cameraGuard.rebooting === true
 readonly property bool mayBeInAir: fcLive ? telemetry.armed !== false : fcSeen
 // The station steers the drone through the camera: a reboot takes the control away as well.
 readonly property bool steering: agentKnown && cameraAgent.enabled === true
 // The sheet is as tall as its content (the sheet adds its own margins).
 readonly property real fitHeight: header.height + 8 + content.implicitHeight

 function known(v) { return v !== undefined && v !== null && v !== "" && isFinite(Number(v)) && Number(v) >= 0 }
 function cap(s) { s = String(s || ""); return s.charAt(0).toUpperCase() + s.slice(1) }
 function num(v, digits) { return theme.winNum(v, digits) }
 function warnBrief() {
  var f = check.first("warn"), n = check.count("warn")
  return f ? (f.verdict || f.brief) + (n > 1 ? " (+" + (n - 1) + ")" : "") : ""
 }
 // What to do about the first amber line; never a bare «це лише попередження» (owner 2026-12-15).
 function warnTodo() {
  var f = check.first("warn")
  return f && f.todo ? f.todo : "Нічого робити не треба: політ не заборонено."
 }
 // ONE plain sentence and one short line under it. Red = ARM is blocked (arm_block), yellow = a warning only.
 readonly property var verdict: {
  if (check.setup) return {level: "unknown", text: "Налаштування екрана · дрона немає", hint: "Камера й польотник не перевіряються."}
  // The restart the station itself ordered: said calmly until the camera is back or its time runs out (arm_block).
  if (root.armByRestart || (root.armReason === "" && check.level === "busy"))
   return {level: "busy", text: "Камера перезавантажується",
           hint: "Відео й дані польотника повернуться самі, приблизно за хвилину. " + (root.armHeld ? "Доти станція тримає тумблер ARM вимкненим." : "Доти не армте.")}
  if (root.armReason !== "" && !root.armByDishOnly) {
   var act = check.armAction(root.armReason)
   return {level: "problem", text: "Летіти не можна · " + root.armReason,
           hint: (act ? cap(act) + ". " : "") + (root.armHeld ? "Станція тримає тумблер ARM вимкненим, поки проблема не зникне."
                 : "Керування йде не через станцію: вона не може заборонити арм — не армте.")}
  }
  // The controls are off until the pilot lowers the ARM switch: that is what keeps him on the ground, and what to do.
  if (check.level === "problem" && check.controlOff.level === "bad")
   return {level: "problem", text: "Летіти не можна · " + check.controlOff.brief, hint: check.controlOff.todo || ""}
  if (check.level === "problem") return {level: "problem", text: "Є несправність · " + check.first("bad").brief, hint: "Станція вже пробує виправити сама. Що зробити — нижче."}
  if (check.level === "attention") return {level: "attention", text: "Летіти можна · " + warnBrief(), hint: warnTodo()}
  if (root.trendWarning) return {level: "attention", text: "Летіти можна · " + root.trendWarning.split(":")[0], hint: root.trendWarning}
  if (check.level === "unknown") return {level: "unknown", text: "Перевіряю обладнання…", hint: "Ще не все перевірено."}
  return {level: "ready", text: "Летіти можна · усе працює", hint: "Станція перевіряє обладнання сама, постійно."}
 }

 // --- the six numbers -----------------------------------------------------------------------------------------------
 readonly property real volts: fcLive && known(telemetry.batteryVoltage) && Number(telemetry.batteryVoltage) > 0 ? Number(telemetry.batteryVoltage) : -1
 readonly property real cellV: {
  if (!fcLive) return -1
  if (known(telemetry.cellVoltage) && Number(telemetry.cellVoltage) > 0) return Number(telemetry.cellVoltage)
  if (volts > 0 && known(telemetry.cellCount) && Number(telemetry.cellCount) > 0) return volts / Number(telemetry.cellCount)
  return -1
 }
 readonly property string cellArrow: trends !== null ? (trends.cellArrow || "") : ""
 readonly property string tempArrow: trends !== null ? (trends.tempArrow || "") : ""
 readonly property var leftState: typeof flightTimeLeft !== "undefined" && flightTimeLeft !== null ? (flightTimeLeft.state || ({})) : ({})
 readonly property real tempC: health.tempC !== undefined && health.tempC !== null && isFinite(Number(health.tempC)) ? Number(health.tempC) : -1
 readonly property real cpuPct: {
  var v = health.cpuBusy
  return v !== undefined && v !== null && isFinite(Number(v)) ? Number(v) : -1
 }
 // «вільно 672 ГБ» → 672 + «ГБ».
 readonly property var freeParts: {
  var m = /(\d[\d\s.,]*)\s*([А-Яа-яA-Za-z]+)/.exec(dvrKnown ? String(dvrRuntime.freeSpaceText || "") : "")
  return m ? {value: m[1].replace(/\s+$/, ""), unit: m[2]} : ({value: "—", unit: ""})
 }
 readonly property var tiles: [
  {obj: "hardwareTileBattery", label: "Батарея", value: volts > 0 ? num(volts, 1) : "—", unit: "В",
   level: check.power.level === "bad" ? "bad" : "", hint: "Напруга батареї дрона від польотника."},
  {obj: "hardwareTileCell", label: "На елемент", value: cellV > 0 ? num(cellV, 2) : "—", unit: cellArrow === "" ? "В" : "",
   trend: cellArrow, alert: cellV > 0 && cellArrow === "↓" && telemetry.armed !== false && (check.power.level !== "ok" || (trends !== null && trends.cellWarning !== "")),
   level: check.power.level === "bad" ? "bad" : "", hint: "Напруга на одну банку: від 3,5 В — добре, нижче 3,5 В — жовтий; у польоті нижче 3,3 В — червоний. Стрілка — куди вона йде."},
  {obj: "hardwareTileLeft", label: "Залишок", value: leftState.available === true && leftState.seconds !== null && leftState.seconds !== undefined ? "~" + Math.max(0, Math.round(Number(leftState.seconds) / 60)) : "—",
   unit: "хв", alert: leftState.level === "bad", level: leftState.level === "bad" ? "bad" : "",
   hint: leftState.hint || "Скільки ще летіти, поки треба повертатися додому: рахується з батареї в польоті."},
  {obj: "hardwareTileTemp", label: "Камера", value: tempC >= 0 ? String(Math.round(tempC)) : "—", unit: "°C", trend: tempArrow,
   alert: tempC >= 0 && tempArrow === "↑" && (check.cameraHealth.level !== "ok" || (trends !== null && trends.tempWarning !== "")),
   level: check.cameraHealth.level === "bad" ? "bad" : "", hint: "Температура чипа камери: до 80 °C — добре, 80–90 °C — гарячий, від 90 °C — перегрів."},
  {obj: "hardwareTileCpu", label: "Процесор", value: cpuPct >= 0 ? String(Math.round(cpuPct)) : "—", unit: "%", alert: cpuPct >= 90,
   hint: "Наскільки зайнятий процесор камери."},
  {obj: "hardwareTileRecord", label: "Запис", value: freeParts.value, unit: freeParts.unit,
   level: check.recording.level === "bad" ? "bad" : "", alert: dvrKnown && dvrRuntime.lowSpace === true, hint: "Вільне місце на диску ПК для запису польоту."}]

 // --- rows ----------------------------------------------------------------------------------------------------------
 function fpsWord() {
  if (check.setup) return ""
  if (typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.lost) return check.restartShown ? "" : "немає кадрів"
  return typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.fps ? linkMonitor.fps + " к/с" : ""
 }
 readonly property bool hasTarget: typeof cameraZone !== "undefined" && cameraZone !== null && cameraZone.hasTarget === true
 readonly property string fpsNote: presetsKnown && videoPresets.fpsNote ? videoPresets.fpsNote : ""
 readonly property string cameraValue: {
  if (check.setup) return "дрона немає · налаштування екрана"
  if (check.restartShown) return "перезавантажується…"
  if (typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.lost) return "немає кадрів " + linkMonitor.lostSeconds + " с · відновлюю"
  var parts = [facts.version || "", fpsNote ? (presetsKnown && videoPresets.fpsBrief ? videoPresets.fpsBrief : fpsNote) : fpsWord(), hasTarget ? "ціль" : ""]
  return parts.filter(function(p) { return p !== "" }).join(" · ")
 }
 function videoValue() {
  var d = typeof linkDoctor !== "undefined" && linkDoctor !== null ? (linkDoctor.details || ({})) : ({})
  var parts = []
  var codec = d.codec || ({h265: "H.265", h264: "H.264"})[(root.facts.video || {}).codec] || ""
  if (codec) parts.push(codec)
  if (video.width && video.height) parts.push(video.width + "×" + video.height)
  else if (typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.frameSize) parts.push(linkMonitor.frameSize)
  if (typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.fps) parts.push(linkMonitor.fps + " к/с")
  if (d.hasStream) parts.push(num(d.kbps / 1000, 1) + " Мбіт/с")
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
 function softwareValue() {
  var ours = featuresKnown ? cameraFeatures.softwareText : ""
  var fw = [facts.firmware, facts.variant === "uhyliant" ? "" : facts.variant, facts.version].filter(function(p) { return p }).join(" ")
  return ours || fw || "версію ще не прочитано"
 }
 readonly property var agentNums: agentKnown && typeof cameraAgent.numbersFor === "function" ? (cameraAgent.state, cameraAgent.report, cameraAgent.numbersFor(deviceId, video)) : ({})
 // Every amber/red line behind a row's dot, in plain words with what to do (owner 2026-12-18: a yellow dot said nothing).
 function attentionRows(lines, prefix) {
  var out = []
  for (var i = 0; i < lines.length; i++) {
   var l = lines[i]
   if ((l.level !== "warn" && l.level !== "bad") || !l.reason) continue
   var text = l.reason.charAt(0).toUpperCase() + l.reason.slice(1)
   out.push({k: "Увага", v: text + (l.todo ? ". " + l.todo : ""), obj: prefix + out.length, level: l.level})
  }
  return out
 }
 readonly property var cameraRows: attentionRows(check.cameraLines, "hardwareCameraAttention").concat([
  {k: "Прошивка / агент", v: softwareValue() + (agentState !== "" ? " · агент " + agentState.split(" · ")[0] : ""), obj: "hardwareCameraSoftware", level: check.software.level === "warn" || check.agent.level === "warn" ? "warn" : ""},
  {k: "Відео", v: check.setup ? "—" : (fpsNote ? fpsNote + " · " : "") + videoValue(), obj: "hardwareCameraVideo", level: fpsNote !== "" || check.camera.level === "bad" ? check.camera.level === "bad" ? "bad" : "warn" : ""},
  {k: "Пресет", v: presetsKnown ? videoPresets.label : "—", obj: "hardwareCameraPreset"},
  {k: "Процесор", v: cpuPct >= 0 ? Math.round(cpuPct) + " %" : "—", obj: "hardwareCameraCpu", level: cpuPct >= 90 ? "warn" : ""}],
  // The chip's heat, coloured like the dot (check.cameraHealth): only when the camera tells it. Memory/flash is not
  // reported by any camera or agent, so it has no row (no empty rows).
  tempC >= 0 ? [{k: "Температура", v: Math.round(tempC) + " °C", obj: "hardwareCameraTemp", level: tempC >= 90 ? "bad" : (tempC >= 80 ? "warn" : "")}] : [],
  [{k: "Працює", v: agentNums.uptimeText || "—", obj: "hardwareCameraUptime"},
  {k: "Звук", v: audioShown ? cameraAudio.text : "вимкнено", obj: "hardwareCameraAudio", level: check.audio.level === "warn" ? "warn" : ""}],
  // «Тепловізор» / the USB device (owner 2026-12-16): how it is shown, what really arrives, its breaks.
  usbShown ? [{k: cameraPip.deviceName || "Тепловізор", v: cameraPip.summary, obj: "hardwareCameraUsb", level: cameraPip.lagging ? "warn" : ""}] : secondGone !== "" ? [{k: "Камера 2", v: secondGone, obj: "hardwareSecondCameraGone"}] : [])
 // «Камеру 2 не видно…» (second_camera): said, never a colour: the main video flies the drone.
 readonly property string secondGone: typeof secondCamera !== "undefined" && secondCamera !== null ? (secondCamera.missing[deviceId] || "") : ""
 readonly property bool usbShown: typeof cameraPip !== "undefined" && cameraPip !== null && cameraPip.available && cameraPip.cameraId === deviceId

 readonly property string fcWord: {
  if (check.setup) return "дрона немає"
  if (!fcLive) return fcSeen ? "немає даних" : "не видно"
  var parts = [telemetry.provider && telemetry.provider !== "setup" ? telemetry.provider : "", telemetry.flightMode || ""]
  var text = parts.filter(function(p) { return p !== "" }).join(" · ")
  return text !== "" ? text : "дані надходять"
 }
 // What «Польотник» unfolds to: the flight controller itself (the radio has its own row, owner 2026-12-16).
 readonly property var fcRows: attentionRows([check.fcLinkState, check.fc, check.power, check.gps], "hardwareFcAttention").concat([
  {k: "Дані", v: fcLive ? "надходять" : (check.restartShown ? "чекаю камеру" : (fcSeen ? "застаріли" : "немає")), obj: "hardwareFcData", level: fcLive || check.restartShown ? "" : "warn"},
  {k: "Протокол", v: fcLive && telemetry.provider && telemetry.provider !== "setup" ? telemetry.provider : "—", obj: "hardwareFcProtocol"},
  {k: "Режим", v: fcLive ? (telemetry.flightMode || "—") : "—", obj: "hardwareFcMode"},
  {k: "ARM", v: !fcLive || telemetry.armed === undefined || telemetry.armed === null ? "—" : (telemetry.armed === true ? "увімкнено" : "вимкнено"), obj: "hardwareFcArm"},
  {k: "Порт", v: typeof fcLink !== "undefined" && fcLink !== null && fcLink.text ? fcLink.text : "—", obj: "hardwareFcPort"},
  {k: "Батарея", v: fcLive ? powerValue() : "—", obj: "hardwareFcPower"},
  {k: "GPS дрона", v: fcLive ? gpsValue() : "—", obj: "hardwareFcGps"}])
 // The dish is not part of the hardware verdict (audit 2026-12-19): only a link to its own window.
 readonly property string starlinkValue: dishD.side === undefined ? "немає антени" : "стан — у вікні Starlink"
 // The radio on this PC, in a word: its own row in the list (owner 2026-12-16: «зник пункт пульт»).
 readonly property string radioValue: {
  if (typeof controllerRuntime === "undefined" || controllerRuntime === null) return "—"
  if (controllerRuntime.absent === true) return "не підключено"
  if (controllerRuntime.health !== "ready") return controllerRuntime.summary || "немає даних"
  if (check.controlOff.level === "bad") return check.controlOff.brief  // short: what to do; the verdict above says why
  var n = typeof controllerActions !== "undefined" && controllerActions !== null && controllerActions.channels ? controllerActions.channels.length : 0
  return n > 0 ? "готовий · " + n + " каналів" : "готовий"
 }
 readonly property bool bcActive: bcKnown && broadcastRuntime.active === true
 readonly property bool bcLive: bcKnown && broadcastRuntime.streaming === true
 readonly property string bcLevel: bcLive ? "ok" : (bcActive ? "warn" : "off")
 readonly property string bcValue: {
  if (!bcKnown) return "—"
  if (bcLive) return [broadcastRuntime.elapsedText, broadcastRuntime.bitrateText].filter(function(p) { return p }).join(" · ")
  if (bcActive) return "підключаюся…"
  return broadcastRuntime.destinationSet ? "вимкнено" : "немає адреси"
 }
 readonly property var bcOptions: bcKnown ? (broadcastRuntime.options || ({})) : ({})
 readonly property var bcRows: [
  {k: "Куди", v: bcKnown && broadcastRuntime.destinationSet ? [broadcastRuntime.protocol ? String(broadcastRuntime.protocol).toUpperCase() : "", broadcastRuntime.destinationMasked].filter(function(p) { return p }).join(" · ") : "адресу не задано", obj: "hardwareBroadcastWhere", action: bcKnown && !broadcastRuntime.destinationSet},
  {k: "Якість", v: bcKnown ? (bcOptions.size === "screen" ? "як екран" : (bcOptions.size || "720") + "p") + " · " + broadcastRuntime.bitrateText : "—", obj: "hardwareBroadcastQuality"},
  {k: "Затримка для глядачів", v: "—", obj: "hardwareBroadcastDelay", tip: "Станція не бачить, що відбувається в сервері трансляції."},
  {k: "Пропущено кадрів", v: "—", obj: "hardwareBroadcastSkipped"}]
 // «Запис відео» (owner 2026-12-17: the row «ПК» gave way to it). The PC kept awake in flight is said only when Windows
 // refused it: then the row turns amber with «ПК може заснути» (flight safety), else nothing about the PC.
 readonly property string recordValue: {
  var words = [dvrKnown && dvrRuntime.recording ? "іде" : "вимкнено"]
  if (pcKnown && pcPower.level === "warn") words.push("ПК може заснути")
  return words.join(" · ")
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
   // The USB device that is there now (camera_pip); what was read of the camera once would name the one before a swap.
   var usb = !(s.kind === "thermal" || s.id === "thermal" || w.streamId === "thermal") ? "" : (usbShown ? cameraPip.deviceName : (featuresKnown ? (cameraFeatures.usbText || "") : ""))
   // «· тепловізор» after a stream's plain number only: camera 2's own name says what is plugged in (a card is no thermal)
   var word = (s.kind || w.kind) === "thermal" && s.id !== "uh-thermal" ? " · тепловізор" : ""
   out.push({name: (s.name || w.name || ("Кам " + (s.number || w.number || i + 2))) + word, kind: s.kind || w.kind, number: s.number || w.number || i + 2,
             slot: s.slot === undefined ? (wins.length > i ? i : -1) : s.slot, fps: w.fps || 0, usb: usb, why: w.why || "", rest: w.rest || ""})
  }
  return out
 }

 // --- «Для діагностики» ---------------------------------------------------------------------------------------------
 function powerValue() {
  var t = telemetry, parts = []
  if (known(t.batteryVoltage) && Number(t.batteryVoltage) > 0) parts.push(num(t.batteryVoltage, 1) + " В")
  if (known(t.cellVoltage) && Number(t.cellVoltage) > 0) parts.push(num(t.cellVoltage, 2) + " В/банку" + (known(t.cellCount) && t.cellCount > 0 ? " (" + t.cellCount + "S)" : ""))
  if (known(t.current)) parts.push(num(t.current, 1) + " А")
  if (known(t.consumedMah)) parts.push("спожито " + Math.round(t.consumedMah) + " мА·год")
  if (known(t.batteryRemaining)) parts.push("залишок " + Math.round(t.batteryRemaining) + "%")
  return parts.length ? parts.join(" · ") : "польотник не надсилає дані батареї"
 }
 function gpsValue() {
  var t = telemetry
  if (root.gpsKnown) return gpsSource.value
  if (t.gpsFix === undefined || t.gpsFix === null) return "польотник не надсилає дані GPS"
  var fix = Number(t.gpsFix), parts = [fix <= 1 ? "немає фіксу" : (fix === 2 ? "2D" : "3D-фікс")]
  if (known(t.satellites)) parts.push("супутників " + t.satellites)
  if (known(t.hdop)) parts.push("HDOP " + num(t.hdop, 1))
  return parts.join(" · ")
 }
 readonly property string preparedText: {
  var known_ = typeof cameraPrepare !== "undefined" && cameraPrepare !== null && root.deviceId !== ""
  if (!known_) return ""
  var p = (cameraPrepare.states, cameraPrepare.preparedFor(root.deviceId))
  var busy = (cameraPrepare.states, cameraPrepare.stateText(root.deviceId))
  if (busy !== "") return busy
  if (p.note) return p.note
  if (!p.v) return "ще не підготовлено"
  function mark(ok) { return ok ? "✓" : "✗" }
  var wg = (p.wireguard || {}).state
  return ["вхід ключем ✓", "агент " + mark(p.agent), "сторож " + mark(p.guard), "WireGuard " + (wg === "ok" ? "✓" : wg === "failed" ? "✗" : "—"), "відео " + mark(p.video)].join(" · ")
 }
 readonly property string fixText: {
  if (root.autoFix === null || check.setup) return ""
  var done = root.autoFix.note || "", busy = root.autoFix.working || ""
  return done !== "" ? done : (busy !== "" ? "Виправляю сама: " + busy : "")
 }
 readonly property var diagRows: {
  var out = []
  out.push({k: "Польотник", v: check.setup ? "дрона немає" : (fcLive ? "дані надходять" + (telemetry.provider && telemetry.provider !== "setup" ? " · " + telemetry.provider : "") : (agentKnown && cameraAgent.stuckText && !fcLive ? "немає даних: " + cameraAgent.stuckText : (fcSeen ? "немає даних від польотника" : "не видно · політ без телеметрії"))),
            obj: "hardwareFlightController", level: root.levelOf(check.fc) === "bad" || root.levelOf(check.fc) === "warn" ? check.fc.level : ""})
  if (typeof fcLink !== "undefined" && fcLink !== null)
   out.push({k: "Порт польотника", v: fcLink.text + (fcLink.streaming && typeof fcPortBridge !== "undefined" && fcPortBridge !== null ? " · на ПК: " + fcPortBridge.text : ""), obj: "hardwareFcLink",
             level: root.levelOf(check.fcLinkState) === "warn" ? "warn" : ""})
  if (fcLive) out.push({k: "Живлення", v: powerValue(), obj: "hardwarePower", level: check.power.level === "warn" || check.power.level === "bad" ? check.power.level : ""})
  if (fcLive) out.push({k: "GPS дрона", v: gpsValue(), obj: "hardwareGps", level: check.gps.level === "warn" || check.gps.level === "bad" ? check.gps.level : ""})
  if (typeof controllerRuntime !== "undefined" && controllerRuntime !== null)
   out.push({k: "Пульт", v: check.radioMissing ? "не підключено: станція не керує дроном, лише дивиться" : (controllerRuntime.summary || "немає даних"), obj: "hardwareController", level: check.radioMissing ? "warn" : ""})
  if (agentKnown && !check.setup && ipState.text) out.push({k: "Керування пультом", v: ipState.text, obj: "hardwareIpControl"})
  if (featuresKnown && check.usb.level === "warn") out.push({k: "USB-відео", v: cameraFeatures.usbText, obj: "hardwareUsbVideo", level: "warn"})
  if (featuresKnown) out.push({k: "Стан камери", v: cameraFeatures.healthText || "—", obj: "hardwareCameraHealth", level: check.cameraHealth.level === "warn" || check.cameraHealth.level === "bad" ? check.cameraHealth.level : ""})
  var tips = typeof linkDoctor !== "undefined" && linkDoctor !== null ? (linkDoctor.cameraAdvice || []) : []
  for (var t = 0; t < tips.length; t++) out.push({k: "Порада щодо камери", v: tips[t], obj: "hardwareCameraAdvice"})
  if (preparedText !== "") out.push({k: "Підготовка камери", v: preparedText, obj: "hardwareCameraPrepare", level: check.prepare.level === "warn" ? "warn" : ""})
  var streams = otherStreams()
  for (var i = 0; i < streams.length; i++) {
   var s = streams[i]
   out.push({k: s.name, v: (s.slot < 0 ? "на паузі" : (s.fps > 0 ? s.fps + " к/с" : (s.why || s.rest || "підключення…"))) + (s.usb ? " · " + s.usb : ""), obj: "hardwareStream" + s.number,
             level: check.streams[i] && check.streams[i].level === "warn" ? "warn" : ""})
  }
  if (root.trends !== null && root.trends.cellWarning) out.push({k: "Батарея", v: root.trends.cellWarning, obj: "hardwareCellTrend", level: "warn"})
  if (root.trends !== null && root.trends.tempWarning) out.push({k: "Камера", v: root.trends.tempWarning, obj: "hardwareTempTrend", level: "warn"})
  for (i = 0; i < root.readiness.length; i++)
   if (root.readiness[i].level !== "ok") out.push({k: "Перед зльотом · " + root.readiness[i].label, v: root.readiness[i].text, obj: "hardwareTodoItem_" + root.readiness[i].key, tip: root.howTo(root.readiness[i].key), level: root.readiness[i].level === "bad" ? "bad" : "warn"})
  if (check.radioMissing) out.push({k: "Перед зльотом · Пульт", v: "не підключено: станція не керує дроном, лише дивиться", obj: "hardwareTodoItem_radio", level: "warn"})
  if (fixText !== "") out.push({k: "Станція сама", v: fixText, obj: "hardwareAutoFix"})
  out.push({k: "ПЗ камери", v: softwareValue(), obj: "hardwareSoftwareInfo"})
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

 // The title and × stand still; only the content under them scrolls (owner 2.1.14).
 WindowHeader {
  id: header
  objectName: "hardwareHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  icon: "drone"
  title: "Обладнання"
  titleName: "hardwareTitle"
  subtitle: typeof devicesModel !== "undefined" && devicesModel !== null ? devicesModel.activeName : ""
  closeName: "closeHardware"
  onCloseRequested: root.closeRequested()
 }

 ScrollView {
  id: scroll
  objectName: "hardwareScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 8
  contentWidth: width - theme.scrollGutter
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
  // The position the pilot scrolled to. A refresh rebuilds the unfolded rows; for a moment the content can be shorter
  // than the window, the Flickable clamps to the top and never comes back (owner 2026-12-18: the window jumped to the
  // top, «Для діагностики» could not be reached). A change that only follows such a clamp is not the pilot's: ignored, and
  // the position comes back as soon as the content is tall enough again.
  property real keptY: 0
  readonly property real maxY: Math.max(0, contentItem.contentHeight - contentItem.height)
  function restoreY() {
   var f = contentItem
   if (keptY > 0.5 && keptY <= maxY + 0.5 && Math.abs(f.contentY - keptY) > 0.5 && !f.dragging && !f.flicking) f.contentY = keptY
  }
  function takeY() {
   var f = contentItem
   if (f.contentY >= maxY - 0.5 && maxY < keptY - 0.5) return
   keptY = f.contentY
  }
  onMaxYChanged: restoreY()
  Connections {
   target: scroll.contentItem
   // Judged one step later: by then the content's new height is known (the clamp may come before it).
   function onContentYChanged() { Qt.callLater(scroll.takeY) }
  }
  ColumnLayout {
   id: content
   width: scroll.width - theme.scrollGutter // scroll.width, never availableWidth: the bar showing must not change the width
   spacing: 8
   // The verdict: the most important hardware issue.
   VerdictCard {
    id: verdictCard
    objectName: "hardwareTop"
    level: root.verdict.level
    title: root.verdict.text
    text: root.verdict.hint
    titleName: "hardwareTopText"
    textName: "hardwareSummary"
    HoverHint { text: "Головне про обладнання: чи можна летіти, а якщо ні — чому і що зробити."; delay: 700 }
   }
   // Six numbers.
   MetricTiles {
    objectName: "hardwareTiles"
    cols: 3
    items: root.tiles
   }
   UnifiedChart {
    objectName: "tempChart"
    visible: !check.setup
    title: "Температура камери"
    unit: "°C"
    values: root.hist.temp || []
    capacity: root.hist.span && root.hist.step ? root.hist.span / root.hist.step : 180
    threshold: 80
    low: 40
   }
   UnifiedChart {
    objectName: "batteryChart"
    visible: !check.setup
    title: "Батарея на елемент"
    unit: "В"
    decimals: 2
    values: root.hist.cell || []
    capacity: root.hist.span && root.hist.step ? root.hist.span / root.hist.step : 180
    threshold: 3.5
    inverted: true
    low: 3.3
   }
   // One row per part: a click unfolds its numbers or opens its window.
   FoldSection {
    objectName: "hardwareRows"
    framed: true
    foldable: false
    showTitle: false
    bodySpacing: 0
    ListRow {
     id: cameraRow
     objectName: "hardwareCamera"
     readonly property string level: root.worst(check.cameraLines)
     icon: "cpu"
     name: "Камера"
     value: root.cameraRebooting ? "перезавантажується…" : root.cameraValue
     dots: [level]
     topLine: false
     expanded: root.cameraOpen
     selfToggle: false
     showChevron: root.expanded
     onToggled: root.cameraOpen = !root.cameraOpen
     hint: "Камера на дроні: прошивка, кадри за секунду, хто що робить."
     KeyValueGrid { objectName: "hardwareCameraNumbers"; rowName: "hardwareCameraRow"; rows: root.cameraOpen ? root.cameraRows : [] }
     Flow {
      Layout.fillWidth: true
      spacing: 6
      WindowButton { objectName: "hardwareCameraPresets"; text: "Пресет"; hint: "Відкрити пресети відео камери."; onClicked: root.openPresets() }
      WindowButton { objectName: "hardwareCameraSettings"; visible: root.cameraSettingsWired; text: "⚙ Камера"; hint: "Налаштування, обслуговування і підготовка цієї камери."; onClicked: root.openCameraSettings() }
      WindowButton {
       objectName: "hardwareCameraReboot"
       visible: root.guardKnown && !check.setup
       enabled: !root.cameraRebooting
       danger: true
       text: "Перезавантажити камеру"
       hint: "Станція спитає ще раз і скаже, що зникне на цей час."
       onClicked: rebootDialog.open()
      }
     }
    }
    Repeater {
     model: root.otherStreams()
     ListRow {
      required property var modelData
      required property int index
      objectName: "hardwareStreamRow" + modelData.number
      icon: "camera"
      name: modelData.name
      value: modelData.slot < 0 ? "на паузі" : (modelData.fps > 0 ? modelData.fps + " к/с" : (modelData.why !== "" ? "не надсилає" : (modelData.rest !== "" ? "пауза" : "підключення…")))
      dots: [check.streams[index] ? check.streams[index].level : "off"]
      topLine: true
      showChevron: root.expanded
     }
    }
    ListRow {
     objectName: "hardwareFcRow"
     icon: "plane"
     name: "Польотник"
     value: root.fcWord
     dots: [root.worst([check.fcLinkState, check.fc, check.power, check.gps])]
     topLine: true
     expanded: root.fcOpen
     selfToggle: false
     showChevron: root.expanded
     onToggled: root.fcOpen = !root.fcOpen
     hint: "Польотник дрона: його дані, режим, батарея, GPS."
     KeyValueGrid { objectName: "hardwareFcNumbers"; rowName: "hardwareFcDetail"; rows: root.fcOpen ? root.fcRows : [] }
    }
    ListRow {
     objectName: "hardwareRadioRow"
     icon: "device-gamepad-2"
     name: "Пульт"
     value: root.radioValue
     dots: [root.levelOf(check.radio)]
     opens: true
     topLine: true
     showChevron: root.expanded
     hint: "Пульт на цьому ПК. Натисніть — стіки, перемикачі й керування дроном."
     onActivated: root.openController()
    }
    ListRow {
     objectName: "hardwareStarlinkRow"
     icon: "satellite"
     name: "Starlink"
     value: root.starlinkValue
     opens: true
     topLine: true
     showChevron: root.expanded
     hint: "Антена не входить до перевірки обладнання: її стан, оновлення і небо — у вікні Starlink. Натисніть, щоб відкрити."
     onActivated: root.openStarlink()
    }
    ListRow {
     id: bcRow
     objectName: "hardwareBroadcast"
     icon: "broadcast"
     name: "Трансляція"
     value: root.bcValue
     dots: [root.bcLevel]
     topLine: true
     expanded: root.broadcastOpen
     selfToggle: false
     showChevron: root.expanded
     onToggled: root.broadcastOpen = !root.broadcastOpen
     hint: "Пряма трансляція відео польоту. Скільки глядачів — станція не бачить."
     KeyValueGrid { objectName: "hardwareBroadcastNumbers"; rowName: "hardwareBroadcastRow"; rows: root.broadcastOpen ? root.bcRows : []; onClicked: root.openBroadcast() }
     Flow {
      Layout.fillWidth: true
      spacing: 6
      WindowButton { objectName: "hardwareBroadcastSettings"; text: "Налаштувати трансляцію ›"; onClicked: root.openBroadcast() }
      WindowButton { objectName: "hardwareBroadcastStop"; visible: root.bcActive; text: "Зупинити"; onClicked: broadcastRuntime.stop() }
     }
    }
    ListRow {
     objectName: "hardwareRecord"
     icon: "player-record"
     name: "Запис відео"
     value: root.recordValue
     dots: [root.worst([check.recording, check.pc])]
     opens: true
     topLine: true
     showChevron: root.expanded
     hint: "Запис відео польоту на цей ПК. Натисніть — налаштування запису."
     onActivated: root.openRecording()
    }
   }
   // Everything else, folded.
   FoldSection {
    id: diag
    objectName: "hardwareDiag"
    framed: true
    title: "Для діагностики"
    headerName: "hardwareDiagToggle"
    heading: root.expanded
    KeyValueGrid { objectName: "hardwareDiagBody"; rowName: "hardwareDiagRow"; boxed: true; rows: root.diagRows }
    Flow {
     Layout.fillWidth: true
     spacing: 6
     WindowButton {
      objectName: "hardwareGpsIgnore"
      visible: root.gpsKnown && !gpsSource.quiet && (check.gps.level === "warn" || check.gps.level === "bad")
      text: "Не вважати за проблему"
      hint: "Для цього дрона попередження про GPS більше не показується (назавжди). Повернути — у ⚙ камери на головному екрані."
      onClicked: gpsSource.setIgnored(true)
     }
     WindowButton { objectName: "hardwareControllerSetup"; text: "Налаштувати пульт"; hint: "Стіки, перемикачі й керування дроном через станцію."; onClicked: root.openController() }
     WindowButton { objectName: "hardwareOpenConnection"; text: "Зв’язок ›"; hint: "Відкрити вікно «Зв’язок»."; onClicked: root.openConnection() }
    }
   }
  }
 }

 Dialog {
  id: rebootDialog
  objectName: "hardwareRebootDialog"
  parent: Overlay.overlay
  anchors.centerIn: parent
  modal: true
  closePolicy: Popup.NoAutoClose // a question: only its buttons answer it
  width: Math.min(440, parent ? parent.width - 24 : 440)
  padding: 14
  background: Rectangle { color: theme.winBg; border.color: root.mayBeInAir ? theme.winBadText : theme.winBorderStrong; border.width: root.mayBeInAir ? 2 : 1; radius: 14 }
  contentItem: ColumnLayout {
   spacing: 10
   PlainText {
    text: "Перезавантажити камеру?"
    color: theme.winText; font.family: theme.font; font.pixelSize: 18; font.weight: Font.DemiBold
    Layout.fillWidth: true; wrapMode: Text.WordWrap
   }
   PlainText {
    objectName: "hardwareRebootText"
    text: root.mayBeInAir
     ? (root.telemetry.armed === true && root.fcLive ? "Дрон у повітрі" : "Дрон може бути в повітрі") + ": відео зникне на ~60 с, поки камера перезавантажується."
       + (root.steering ? " Керування з пульта через станцію теж зникне — польотник увімкне failsafe." : "")
     : "Відео зникне приблизно на 60 с, поки камера перезавантажується."
    color: root.mayBeInAir ? theme.winBadText : theme.winText2
    font.family: theme.font; font.pixelSize: 15; font.weight: root.mayBeInAir ? Font.DemiBold : Font.Normal
    Layout.fillWidth: true; wrapMode: Text.WordWrap
   }
   Flow {
    Layout.fillWidth: true
    layoutDirection: Qt.RightToLeft
    spacing: 8
    WindowButton {
     objectName: "hardwareRebootYes"
     danger: true
     text: root.mayBeInAir ? "Перезавантажити в польоті" : "Перезавантажити"
     onClicked: { rebootDialog.close(); cameraGuard.rebootConfirmed() }
    }
    WindowButton { objectName: "hardwareRebootCancel"; text: "Скасувати"; onClicked: rebootDialog.close() }
   }
  }
 }

 // The worst level of several checks: "bad" / "warn" / "unknown" / "ok" (off lines are not counted).
 function worst(lines) { return check.group(lines).level }
}
