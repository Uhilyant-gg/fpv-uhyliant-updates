import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Обладнання» in the approved design (owner 2026-12-15, docs/design/windows-concept/1-windows-compact.html and
// 2-windows-expanded.html): the header (drone · camera id · ×), the verdict (the most important hardware issue; the same
// verdicts as the flight bar: HardwareCheck), six numbers, the camera's temperature and the cell voltage of the last
// 15 minutes, one row per part (camera · flight controller · radio · Starlink · broadcast · recording; a click unfolds its
// numbers or opens its window). Every number once (owner 2026-12-23): the tiles' numbers are not repeated below, and
// there is no «Для діагностики». Only the hardware: the link is «Зв’язок»'s.
// Values come from live data only; what is not known is «—», never guessed. Nothing here blocks: no IO, no subprocess.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openController()  // the «Пульт» row: the sticks, the switches, the flight mode
 signal openStarlink()
 signal openRecording()  // «ПК» opens the recording settings
 signal openBroadcast()  // «Трансляція»: its settings window
 signal openCameraSettings()  // «⚙ Камера»: the camera's own window on the home screen
 property bool cameraSettingsWired: false  // the sheet says whether it can open the camera's ⚙; the button hides otherwise
 property var video: ({})
 property string decoder: ""  // who decodes the main video: "gpu" / "cpu" (LowLatencyPlayer.decoder)
 property var telemetry: ({})
 // The rows unfolded (the unfolded mockup has the camera and the broadcast open together).
 property bool cameraOpen: false
 property bool fcOpen: false
 property bool broadcastOpen: false
 // The unfolded look (2-windows-expanded.html): the rows show their ⌄/›.
 readonly property bool expanded: cameraOpen || fcOpen || broadcastOpen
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
 // During a ban: the station may not know the ARM switch (arm_block.hold_note), then it never says that it holds it.
 readonly property string holdNote: typeof armBlock !== "undefined" && armBlock !== null ? (armBlock.holdNote || "") : ""
 readonly property bool armHeld: agentKnown && cameraAgent.enabled === true && holdNote === ""
 // «Перезавантажити камеру» (owner 2026-12-16: in the air too). In the air = as «Вийти» and Starlink ask it: armed,
 // or the flight controller was seen and its data are gone.
 readonly property bool guardKnown: typeof cameraGuard !== "undefined" && cameraGuard !== null
 readonly property bool cameraRebooting: guardKnown && cameraGuard.rebooting === true
 // Another station flies this drone: its camera is not restarted from here, and the line under the button says so.
 readonly property string rebootHeld: agentKnown && typeof cameraAgent.restartWhy === "function" ? (cameraAgent.state, cameraAgent.report, cameraAgent.controlRole, cameraAgent.restartWhy(deviceId)) : ""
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
   return {level: "busy", text: "Камера перезапускається",
           hint: "Відео й дані польотника повернуться самі, приблизно за хвилину. " + (root.armHeld ? "Доти станція тримає тумблер ARM вимкненим." : "Доти не вмикайте ARM.")}
  // This station has just taken the drone over: the first picture is on its way.
  if (root.armReason !== "" && armBlock.zone === "arriving")
   return {level: "busy", text: "Відео ще відкривається",
           hint: root.armHeld ? "Доти станція тримає тумблер ARM вимкненим." : "Доти не вмикайте ARM."}
  if (root.armReason !== "" && !root.armByDishOnly) {
   var act = check.armAction(root.armReason)
   return {level: "problem", text: "Летіти не можна · " + root.armReason,
           hint: (act ? cap(act) + ". " : "") + (root.armHeld ? "Станція тримає тумблер ARM вимкненим, поки проблема не зникне."
                 : root.steering ? root.holdNote : "Керування йде не через станцію: вона не може заборонити ARM — не вмикайте ARM.")}
  }
  // A warning in red that stops nothing (fc_failsafe, owner 2026-12-24): never «Летіти не можна».
  if (check.level === "problem" && check.controlOff.mayFly === true && check.first("bad").brief === check.controlOff.brief)
   return {level: "problem", text: "Летіти небезпечно · " + check.controlOff.brief, hint: check.controlOff.todo || ""}
  // The controls are off until the pilot lowers the ARM switch: that is what keeps him on the ground, and what to do.
  if (check.level === "problem" && check.controlOff.level === "bad" && check.controlOff.mayFly !== true)
   return {level: "problem", text: "Летіти не можна · " + check.controlOff.brief, hint: check.controlOff.todo || ""}
  if (check.level === "problem") return {level: "problem", text: "Є несправність · " + check.first("bad").brief, hint: check.first("bad").todo || cap(check.first("bad").reason) + "."}
  // Never «Летіти можна» over a flight controller that went silent.
  if (check.level === "attention" && check.fcSeen && !check.fcLive && check.fc.level === "warn")
   return {level: "attention", text: "Немає даних польотника", hint: check.fc.todo}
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
   level: check.power.level === "bad" ? "bad" : "", hint: (check.cellMin > 0 ? "Напруга на одну банку. Нижче " + num(check.cellMin, 2) + " В (поріг попередження): на землі жовтий, у польоті червоний." : "Напруга на одну банку. Попередження про неї вимкнено.") + " Стрілка — куди вона йде."},
  {obj: "hardwareTileLeft", label: "Залишок", value: leftState.available === true && leftState.seconds !== null && leftState.seconds !== undefined ? "~" + Math.max(0, Math.round(Number(leftState.seconds) / 60)) : "—",
   unit: "хв", alert: leftState.level === "bad", level: leftState.level === "bad" ? "bad" : "",
   hint: leftState.hint || "Скільки ще летіти, поки треба повертатися додому: рахується з батареї в польоті."},
  {obj: "hardwareTileTemp", label: "Камера", value: tempC >= 0 ? String(Math.round(tempC)) : "—", unit: "°C", trend: tempArrow,
   alert: tempC >= 0 && tempArrow === "↑" && (check.cameraHealth.level !== "ok" || (trends !== null && trends.tempWarning !== "")),
   level: check.cameraHealth.level === "bad" ? "bad" : "", hint: "Температура чипа камери: до 80 °C — добре, 80–90 °C — гарячий, від 90 °C — перегрів."},
  {obj: "hardwareTileCpu", label: "Процесор", value: cpuPct >= 0 ? String(Math.round(cpuPct)) : "—", unit: "%", alert: cpuPct >= 90,
   hint: "Наскільки зайнятий процесор камери."},
  {obj: "hardwareTileRecord", label: "Місце", value: freeParts.value, unit: freeParts.unit,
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
  if (check.restartShown) return "перезапускається…"
  if (typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.lost) return "немає кадрів " + linkMonitor.lostSeconds + " с · відновлюю"
  if (check.videoElsewhere) return check.camera.level === "ok" ? "лише перегляд" : check.camera.reason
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
  if (check.videoElsewhere) return "йде станції, що керує"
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
 // A sentence an «Увага» line already says is not repeated by a row under it.
 readonly property var cameraAttention: attentionRows(check.cameraLines, "hardwareCameraAttention")
 function told(text) {
  var t = String(text || "").toLowerCase()
  return t !== "" && cameraAttention.some(function(r) { return r.v.toLowerCase().indexOf(t) >= 0 })
 }
 function untold(rows) { return rows.filter(function(r) { return !told(r.v) }) }
 readonly property var cameraRows: cameraAttention.concat(untold(cameraNotes()), [
  {k: "Прошивка", v: softwareValue() + (agentState !== "" ? " · " + agentState.split(" · ")[0] : ""), obj: "hardwareCameraSoftware", level: check.software.level === "warn" || check.agent.level === "warn" ? "warn" : ""},
  {k: "Відео", v: check.setup ? "—" : (fpsNote && !told(fpsNote) ? fpsNote + " · " : "") + videoValue(), obj: "hardwareCameraVideo", level: fpsNote !== "" || check.camera.level === "bad" ? check.camera.level === "bad" ? "bad" : "warn" : ""}],
  [{k: "Працює", v: agentNums.uptimeText || "—", obj: "hardwareCameraUptime"},
  {k: "Звук", v: audioShown ? cameraAudio.text : "вимкнено", obj: "hardwareCameraAudio", level: check.audio.level === "warn" ? "warn" : ""}],
  // «Тепловізор» / the USB device (owner 2026-12-16): how it is shown, what really arrives, its breaks.
  untold(usbShown ? [{k: cameraPip.deviceName || "Камера 2", v: cameraPip.summary, obj: "hardwareCameraUsb", level: cameraPip.lagging ? "warn" : ""}] : secondGone !== "" ? [{k: "Камера 2", v: secondGone, obj: "hardwareSecondCameraGone"}] : []))
 // What the station advises about the camera and what it is doing by itself.
 function cameraNotes() {
  var out = []
  var tips = typeof linkDoctor !== "undefined" && linkDoctor !== null ? (linkDoctor.cameraAdvice || []) : []
  for (var t = 0; t < tips.length; t++) out.push({k: "Порада щодо камери", v: tips[t], obj: "hardwareCameraAdvice"})
  // The camera itself took no new settings (somebody flies it, no room): camera_prepare.REFUSAL.
  var kept = typeof cameraPrepare !== "undefined" && cameraPrepare !== null && deviceId !== "" ? (cameraPrepare.states, cameraPrepare.preparedFor(deviceId)).note || "" : ""
  if (kept !== "") out.push({k: "Налаштування", v: kept, obj: "hardwareCameraRefused", level: "warn"})
  if (fixText !== "") out.push({k: "Станція сама", v: fixText, obj: "hardwareAutoFix"})
  return out
 }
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
  {k: "GPS дрона", v: fcLive ? gpsValue() : "—", obj: "hardwareFcGps"}],
  fcLive && powerValue() !== "" ? [{k: "Акумулятор", v: powerValue(), obj: "hardwareFcPower"}] : [],
  !check.setup && !fcLive && agentKnown && cameraAgent.stuckText ? [{k: "Чому немає даних", v: cameraAgent.stuckText, obj: "hardwareFcStuck", level: "warn"}] : [])
 // The dish is not part of the hardware verdict (audit 2026-12-19): its row is there only while it says its state.
 readonly property string starlinkValue: typeof starlinkDish !== "undefined" && starlinkDish !== null && starlinkDish.available === true
   ? String((starlinkDish.status || {}).stateShort || (starlinkDish.status || {}).stateText || "") : ""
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

 // --- numbers of the unfolded rows -------------------------------------------------------------------------------
 // What the tiles do not show already: the current, what was used and what is left.
 function powerValue() {
  var t = telemetry, parts = []
  if (known(t.current)) parts.push(num(t.current, 1) + " А")
  if (known(t.consumedMah)) parts.push("спожито " + Math.round(t.consumedMah) + " мА·год")
  if (known(t.batteryRemaining)) parts.push("залишок " + Math.round(t.batteryRemaining) + "%")
  return parts.join(" · ")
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
 readonly property string fixText: {
  if (root.autoFix === null || check.setup) return ""
  var done = root.autoFix.note || "", busy = root.autoFix.working || ""
  return done !== "" ? done : (busy !== "" ? "Виправляю сама: " + busy : "")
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
  pad: 12
  onCloseRequested: root.closeRequested()
 }

 ScrollView {
  id: scroll
  objectName: "hardwareScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 8
  contentWidth: width - theme.scrollGutter
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
  // Stays while something is below the fold, as in the camera's ⚙.
  ScrollBar.vertical.policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
  // The position the pilot scrolled to. A refresh rebuilds the unfolded rows; for a moment the content can be shorter
  // than the window, the Flickable clamps to the top and never comes back (owner 2026-12-18: the window jumped to the
  // top, the bottom rows could not be reached). A change that only follows such a clamp is not the pilot's: ignored, and
  // the position comes back as soon as the content is tall enough again. Only then: a change of the height that took
  // nothing away put the window back in the middle of the mouse wheel's glide, which Qt reports neither as a flick nor
  // as moving (trial 2.1.54-rc1; the scroll bar has no glide).
  property real keptY: 0
  property bool clamped: false
  // Any change of the height also ends the wheel's glide where it stands, so it waits for the end of the movement
  // (not when it gives back what a collapse took).
  contentHeight: 0
  function takeHeight() { if (clamped || !glide.running) contentHeight = content.implicitHeight }
  Timer { id: glide; interval: 150; onTriggered: scroll.takeHeight() }
  // The rebuilt rows may stay a few px shorter than before (virtual camera 2026-12-28: at the very end the window stood
  // about 270 px too high, where the clamp had left it): once the height stands, as near to the pilot's place as it goes.
  // keptY stays: the rows grow back = his place again.
  // putY: where it, or the clamp, put the window. More rows may come before takeY looks, and that place would pass for
  // the pilot's.
  property real putY: -1
  Timer {
   id: settle
   interval: 200
   onTriggered: {
    var f = scroll.contentItem
    if (!scroll.clamped || f.dragging || f.flicking) return
    scroll.putY = Math.min(scroll.keptY, scroll.maxY)
    f.contentY = scroll.putY
   }
  }
  readonly property real maxY: Math.max(0, contentItem.contentHeight - contentItem.height)
  function lookY() {
   var f = contentItem
   if (maxY < keptY - 0.5) {
    clamped = true
    if (f.contentY >= maxY - 0.5) putY = maxY
    settle.restart()
    return
   }
   if (!clamped || f.dragging || f.flicking) return
   clamped = false
   f.contentY = keptY
  }
  function takeY() {
   var f = contentItem
   if (f.contentY >= maxY - 0.5 && maxY < keptY - 0.5) return
   if (clamped && Math.abs(f.contentY - putY) < 0.5) return
   keptY = Math.max(0, Math.min(f.contentY, maxY))
   clamped = false
  }
  // The end stands still: a spring past it was taken for the pilot's place.
  Component.onCompleted: { contentItem.boundsBehavior = Flickable.StopAtBounds; takeHeight() }
  onMaxYChanged: lookY()
  Connections {
   target: scroll.contentItem
   // Judged one step later: by then the content's new height is known (the clamp may come before it).
   function onContentYChanged() { glide.restart(); Qt.callLater(scroll.takeY) }
  }
  ColumnLayout {
   id: content
   onImplicitHeightChanged: scroll.takeHeight()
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
    hint: "Головне про обладнання: чи можна летіти, а якщо ні — чому і що зробити."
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
    threshold: check.cellMin > 0 ? check.cellMin : NaN
    inverted: true
    low: check.cellMin > 0 ? Math.min(3.3, check.cellMin) : 3.3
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
     value: root.cameraRebooting ? "перезапускається…" : root.cameraValue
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
      WindowButton { objectName: "hardwareCameraSettings"; visible: root.cameraSettingsWired; text: "⚙ Камера"; hint: "Налаштування, обслуговування і підготовка цієї камери."; onClicked: root.openCameraSettings() }
      WindowButton {
       objectName: "hardwareCameraReboot"
       visible: root.guardKnown && !check.setup
       enabled: !root.cameraRebooting && root.rebootHeld === ""
       danger: true
       text: "Перезапустити камеру"
       hint: root.guardKnown && cameraGuard.doubt && cameraGuard.reportFor === root.deviceId ? cameraGuard.doubt : "Станція спитає ще раз і скаже, що зникне на цей час."
       onClicked: rebootDialog.open()
      }
     }
     PlainText {
      objectName: "hardwareRebootHeld"
      visible: root.guardKnown && !check.setup && text !== ""
      text: root.rebootHeld
      color: theme.winWarnText
      font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap
      Layout.fillWidth: true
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
      value: modelData.slot < 0 ? "на паузі" : (modelData.fps > 0 ? modelData.fps + " к/с" : (modelData.why !== "" ? "не надсилає" : (modelData.rest !== "" ? modelData.rest.split(" — ")[0] : "підключення…")))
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
     WindowButton {
      objectName: "hardwareGpsIgnore"
      visible: root.gpsKnown && !gpsSource.quiet && (check.gps.level === "warn" || check.gps.level === "bad")
      text: "Не вважати за проблему"
      hint: "Для цього дрона попередження про GPS більше не показується (назавжди). Повернути — у ⚙ камери на головному екрані."
      onClicked: gpsSource.setIgnored(true)
     }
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
     visible: root.starlinkValue !== ""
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
     // Grey while nothing is recorded: green would say a recording is fine (audit E14).
     dots: [(root.dvrKnown && dvrRuntime.recording) || check.recording.level !== "ok" || check.pc.level !== "ok" ? root.worst([check.recording, check.pc]) : "off"]
     opens: true
     topLine: true
     showChevron: root.expanded
     hint: "Запис відео польоту на цей ПК. Натисніть — налаштування запису."
     onActivated: root.openRecording()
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
    text: "Перезапустити камеру?"
    color: theme.winText; font.family: theme.font; font.pixelSize: 18; font.weight: Font.DemiBold
    Layout.fillWidth: true; wrapMode: Text.WordWrap
   }
   PlainText {
    objectName: "hardwareRebootText"
    text: root.mayBeInAir
     ? (root.telemetry.armed === true && root.fcLive ? "Дрон у повітрі" : "Дрон може бути в повітрі") + ": відео зникне на ~60 с, поки камера перезапускається."
       + (root.steering ? " Керування з пульта через станцію теж зникне — спрацює фейлсейв дрона." : "")
     : "Відео зникне приблизно на 60 с, поки камера перезапускається."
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
     enabled: root.rebootHeld === ""
     danger: true
     text: root.mayBeInAir ? "Перезапустити в польоті" : "Перезапустити"
     onClicked: { rebootDialog.close(); cameraGuard.rebootConfirmed() }
    }
    WindowButton { objectName: "hardwareRebootCancel"; text: "Скасувати"; onClicked: rebootDialog.close() }
   }
  }
 }

 // The worst level of several checks: "bad" / "warn" / "unknown" / "ok" (off lines are not counted).
 function worst(lines) { return check.group(lines).level }
}
