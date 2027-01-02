import QtQuick

// One verdict for every line of «Обладнання» (owner, 2026-12-05): the panel colours its dots from here and the
// flight bar's «Обладнання» shows the worst of the same lines, so the two never disagree.
// Levels: "bad" (red), "warn" (amber), "ok" (green), "off" (grey: not used / nothing to check) and
// "unknown" (grey: not known yet). Only ok/off everywhere is «усе працює».
QtObject {
 id: check
 property var video: ({})
 property var telemetry: ({})

 // Setting up the flight screen there is no drone on purpose: its lines say so, nothing is red.
 readonly property bool setup: typeof setupScreen !== "undefined" && setupScreen !== null && setupScreen.active === true
 readonly property bool lost: typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.lost === true
 // Another station flies the camera and gets its video: no picture here is no fault of anything (two PCs, 2026-12-31).
 readonly property bool videoElsewhere: typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.videoElsewhere === true
 // The station itself restarts the flown camera (an update, «Перезавантажити камеру»): all that comes through the camera
 // is silent on purpose and back with it — no red, no advice to switch the drone off (bench 2.1.44, bug 3).
 readonly property bool rebooting: typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.cameraRestarting === true
 readonly property bool restartShown: !setup && rebooting && camera.level !== "ok"
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale" && telemetry.provider !== "setup"
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 readonly property var health: typeof cameraFeatures !== "undefined" && cameraFeatures !== null ? ((cameraFeatures.features || {}).health || {}) : ({})

 // No picture / no commands (link_panel.py): what follows from it is told in the flight bar's red message, so these
 // lines are grey «—», never a second red (owner 2026-12-23).
 readonly property var panel: typeof linkPanel !== "undefined" && linkPanel !== null ? linkPanel.state : ({})
 readonly property bool noPicture: panel.videoRed === true
 readonly property bool noCommands: panel.controlsRed === true
 // …unless the cause is here (link_panel's cause: the PC's radio, the flight controller, the camera itself): then its
 // own line is the one red place and «Зв’язок» keeps its colour (owner 2026-12-23, bench 2.1.50).
 readonly property bool pictureHere: noPicture && panel.videoCause !== undefined && panel.videoCause !== "link"
 readonly property bool commandsHere: noCommands && panel.controlsCause !== undefined && panel.controlsCause !== "link"
 // Advice to cut power, restart or reflash only for a drone known disarmed on fresh data; a lost link means unknown
 // (bench 2.1.51: «вимкніть і ввімкніть дрон» 7 s after the link was lost).
 readonly property bool grounded: !setup && !lost && fcLive && telemetry.armed === false && (telemetry.freshness || {}).armed !== false
 function follows(l, same) { return same && (l.level === "bad" || l.level === "warn") ? line("unknown", l.reason, l.brief) : l }
 function known(v) { return v !== undefined && v !== null && v !== "" && isFinite(Number(v)) && Number(v) >= 0 }
 // reason: the whole cause (the panel, the hover hint); brief («short» is a reserved word in older Qt JS): what the flight bar shows in one line, «<що>: <стан>»
 // ≤ shortMax characters (owner 2026-12-09: «скороти опис, тільки конкретика»).
 readonly property int shortMax: 26
 readonly property int barMax: 31  // with « (+2)» only when it still fits
 // todo: what the pilot does about an amber line (or that nothing is needed); verdict: the longer sentence for the panel's top line
 // (the bar uses brief). The panel never says a bare «це лише попередження» (owner 2026-12-15): what exactly + what to do.
 function line(level, reason, brief, todo, verdict) { return {level: level, reason: reason || "", brief: brief || reason || "", todo: todo || "", verdict: verdict || ""} }
 function fit(text, fallback) {
  text = String(text || "")
  var head = text.split(" (")[0].split(" · ")[0].trim()  // without its explanation in brackets or after «·»
  return text !== "" && text.length <= shortMax ? text : (head !== "" && head.length <= shortMax ? head : fallback)
 }
 function deg(v) { return String(Math.round(Number(v))) + " °C" }

 readonly property var camera: follows(cameraNow, noPicture && !pictureHere)
 readonly property var cameraNow: {
  if (setup) return line("off")
  if (rebooting && (lost || video.state !== "playing")) return line("unknown", "камера перезапускається")
  if (videoElsewhere) return panel.cameraRed === true ? line("unknown", "камера не відповідає") : line("ok")
  if (!video.streamId) return line("bad", "камера: немає відео")
  if (lost) return line("bad", "камера: немає кадрів")
  if (video.state === "error") return line("bad", "камера: помилка відео")
  if (video.state !== "playing") return line("warn", "камера: підключення…", "", "Зачекайте кілька секунд: станція підключає відео сама.")
  // Fewer frames than set (real SSC30KQ 2026-12-10: 5 instead of 30 after a reboot; the camera's agent reads them).
  var vp = typeof videoPresets !== "undefined" && videoPresets !== null ? videoPresets : null
  if (vp !== null && vp.fpsNote) return line("warn", vp.fpsNote, vp.fpsBrief, "Нічого робити не треба: станція повертає частоту кадрів сама." + (grounded ? " Якщо не минає — натисніть «Перезапустити камеру» в «Обладнанні»." : ""))
  return line("ok")
 }
 readonly property var cameraHealth: follows(cameraHealthNow, noPicture && !pictureHere && health.videoService === false)
 readonly property var cameraHealthNow: {
  if (rebooting) return line("off")  // silent on purpose, back with the camera
  // An answer up to a minute old never outvotes the picture on the screen (bench 2.1.53, F1).
  if (health.videoService === false && !(video.state === "playing" && !lost && !noPicture)) return line("bad", "камера: відеосервіс не працює", "відеосервіс камери впав")
  var t = health.tempC
  if ((t === undefined || t === null) && health.cpuOverloaded) return line("warn", "камера перевантажена · можливі посмикування відео", "камера перевантажена", "Знизьте пресет відео або дайте камері охолонути.")
  if (t === undefined || t === null) return health.videoService ? line("ok") : line(setup ? "off" : "unknown", "стан камери ще не перевірено")
  if (t >= 90) return line("bad", "камера: перегрів " + deg(t))
  if (t >= 80) return line("warn", "камера гаряча " + deg(t), "", "Дайте камері охолонути: тінь, обдув, не тримайте дрон на сонці.")
  if (health.cpuOverloaded) return line("warn", "камера перевантажена · можливі посмикування відео", "камера перевантажена", "Знизьте пресет відео або дайте камері охолонути.")
  return line("ok")
 }
 readonly property var usb: {
  // The USB device's video is «Камера 2 · USB», its own stream (fw#67): the line follows that stream, not a flag the
  // camera no longer sends (2.1.33 bench: «USB-відео не працює» while camera 2 gave 25 fps). Listed: its own line in
  // `streams` judges the frames (closed by the pilot = off); amber only when the device is there and camera 2 is not
  // offered at all while the main video plays.
  var u = typeof cameraFeatures !== "undefined" && cameraFeatures !== null ? ((cameraFeatures.features || {}).usb || {}) : {}
  // Plugged in and silent after the camera's restart: not listed as camera 2 at all, so it is said here (bench 2.1.48).
  var trouble = typeof cameraPip !== "undefined" && cameraPip !== null ? (cameraPip.usbTrouble || "") : ""
  // …and once: a camera 2 that keeps its window says it on its own line (`streams`).
  if (trouble !== "" && !rebooting && !setup && !secondShownLost) {
   var said = grounded ? trouble : trouble.split(": вимкніть")[0]
   return line("warn", said, said, grounded ? cameraPip.usbTroubleTodo : "Камера дрона пробує повернути її сама. Для польоту камера 2 не потрібна.")
  }
  if (rebooting || setup || !u.device || typeof extraWindows === "undefined" || extraWindows === null) return line("off")
  // …nor one the camera had when it was read once: it says itself that nothing is plugged in (a device being swapped)
  if (typeof cameraPip !== "undefined" && cameraPip !== null && cameraPip.noDevice === true) return line("off")
  var list = extraWindows.sources || []
  for (var i = 0; i < list.length; i++) {
   if (list[i].kind !== "thermal") continue
   var w = list[i].slot >= 0 ? ((extraWindows.windows || [])[list[i].slot] || {}) : {}
   return list[i].slot >= 0 && (w.fps || 0) > 0 ? line("ok") : line("off")
  }
  return video.state === "playing" && !videoElsewhere ? line("warn", "камера 2 (USB) не передає відео", "камера 2: немає відео", "Перевірте кабель USB-пристрою на дроні; для польоту камера 2 не потрібна.") : line("off")
 }
 // Camera 2 the drone had is not there and its window is open: that window's line tells it.
 readonly property bool secondShownLost: {
  if (typeof extraWindows === "undefined" || extraWindows === null) return false
  var list = extraWindows.sources || []
  for (var i = 0; i < list.length; i++) if (list[i].kind === "thermal" && list[i].lost === true && list[i].slot >= 0) return true
  return false
 }
 // Sound from the camera's microphone (Uhiles 0.2.8+). An older image sends none: said on the line, not a fault.
 readonly property var audio: {
  var a = typeof cameraAudio !== "undefined" && cameraAudio !== null ? cameraAudio : null
  if (a === null || setup || rebooting || videoElsewhere) return line("off")
  if (a.state === "playing") return line("ok")
  if (a.state === "no-output") return line("warn", "на цьому ПК немає виходу звуку", "звук: немає виходу на ПК", "Підключіть навушники чи колонки до ПК; на політ це не впливає.")
  if (a.state === "waiting" && a.available) return line("warn", "звук з камери пропав", "", "Нічого робити не треба: станція відновить звук сама; на політ це не впливає.")
  return line("off")
 }
 readonly property var software: {
  var f = typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null && typeof devicesModel !== "undefined" && devicesModel !== null
    ? (connectionsRuntime.cameraFacts[devicesModel.activeId] || {}) : {}
  var cf = typeof cameraFeatures !== "undefined" && cameraFeatures !== null ? cameraFeatures : null
  if (cf && cf.softwareText !== "") return cf.softwareUpdate ? line("warn", "є нова прошивка камери", "", "Оновіть камеру на землі (⚙ камери → «Обслуговування»); у польоті не оновлюйте.") : line("ok")
  return f.firmware || f.variant || f.version ? line("ok") : line(setup || videoElsewhere ? "off" : "unknown", "версію прошивки камери ще не прочитано", "прошивка: ще читаю")
 }
 readonly property var agent: {
  var s = typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.agentText : ""
  if (s === "" || rebooting) return line("off")
  if (s.indexOf("працює") === 0) return line("ok")
  if (s === "не відповідає") return line("warn", "прошивка камери не відповідає", "", grounded ? "Станція запускає її знову сама. Якщо не минає — натисніть «Перезапустити камеру» в «Обладнанні»; без цього Авто-режим і керування з пульта не працюють."
    : (lost ? "Зв’язок з камерою втрачено: станція перепідключається сама." : "Станція пробує зв’язатися сама. Без цього Авто-режим і керування з пульта не працюють."))
  return line("unknown", "прошивка камери: " + s, fit("прошивка камери: " + s, "прошивка камери: невідомо"))
 }
 readonly property var prepare: {
  var id = typeof devicesModel !== "undefined" && devicesModel !== null ? devicesModel.activeId : ""
  if (typeof cameraPrepare === "undefined" || cameraPrepare === null || id === "" || rebooting) return line("off")
  var busy = (cameraPrepare.states, cameraPrepare.stateText(id))
  if (busy !== "") return line("warn", "камеру ще готую", "", "Зачекайте: станція готує камеру й сама скаже, коли готово.")
  return (cameraPrepare.states, cameraPrepare.preparedFor(id)).v ? line("ok") : line(setup ? "off" : "unknown", "камеру ще не підготовлено", "камера: не підготовлена")
 }
 readonly property var fcLinkState: {
  if (typeof fcLink === "undefined" || fcLink === null) return line("off")
  if (fcLink.streaming) return line("ok")
  if (setup || rebooting) return line("off")
  return fcLink.text.indexOf("не знайдено") >= 0 ? line("warn", "польотник на портах камери не знайдено", "польотник: не знайдено", grounded ? "Перевірте дріт UART. Потім натисніть «Перезапустити камеру» в «Обладнанні»: під час запуску вона сама шукає польотник." : "Перевірте дріт UART між камерою й польотником: камера шукає польотник під час увімкнення.") : line("unknown", "порт польотника: " + fcLink.text, fit("порт польотника: " + fcLink.text, "порт польотника: шукаю"))
 }
 readonly property var fc: follows(fcNow, noPicture)
 readonly property var fcNow: {
  if (setup) return line("off")
  // There (heartbeats) and sending nothing else: its telemetry rates are 0 (audit 2.1.48; mavlink_runtime, fc_advice).
  if (fcLive && telemetry.link && telemetry.link.quietAdvice) return line("warn", "польотник на зв’язку, але не надсилає свої дані", "польотник: без даних", grounded ? telemetry.link.quietAdvice : "Польотник треба налаштувати, коли дрон на землі й роззброєний; зараз нічого не робіть.")
  if (fcLive) return line("ok")
  // Silent on purpose, back with the camera: still checking until its data come, never green (bench 2.1.46: «усе працює»
  // for 9 s, and the data did not come at all; bench 2.1.47: a green dot at «немає даних» while the camera restarted).
  if (rebooting) return line("unknown", "чекаю дані польотника", "", "Зачекайте кілька секунд.")
  var stuck = typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.stuckText : ""
  if (stuck) return line("bad", "польотник: немає даних — " + stuck, "прошивка камери не відповідає", stuck.indexOf("інша станція") >= 0 ? "Нічого не робіть: камера звільниться, коли та станція закінчить." : "Станція пробує зв’язатися сама.")
  // The flight screen has just opened: the data are due in a few seconds (bench 2.1.46: amber for 2–5 s at every «▶»).
  if (!fcSeen && typeof fcLink !== "undefined" && fcLink !== null && fcLink.expecting === true) return line("unknown", "чекаю дані польотника", "", "Зачекайте кілька секунд.")
  // Amber as its message (owner 2026-12-23: red is only «no picture» and «commands do not reach the drone»).
  return fcSeen ? line("warn", "польотник: немає даних", "", "Станція пробує відновити дані сама. Поки їх немає, не видно батареї, GPS і режиму.") : line("warn", "польотник не видно", "", "Перевірте живлення польотника й дріт до камери; без нього політ буде без телеметрії.")
 }
 // The flight message about the same thing (flight_alerts): the line here is never calmer than it.
 function alertLevel(code) {
  var all = typeof flightAlerts !== "undefined" && flightAlerts !== null ? (flightAlerts.alerts || []) : []
  for (var i = 0; i < all.length; i++) if (all[i].code === code) return all[i].level === "critical" ? "bad" : "warn"
  return ""
 }
 // The cell voltage the battery message warns at (flight_alerts: the pilot's own, else the controller's, else 3.5 V);
 // 0 = the pilot switched that warning off.
 readonly property real cellMin: {
  var limits = typeof station !== "undefined" && station !== null ? (station.alertThresholds || {}) : {}
  return limits.cellVoltageMin === undefined ? 3.5 : Number(limits.cellVoltageMin)
 }
 readonly property var power: {
  var t = telemetry
  if (!fcLive || !known(t.batteryVoltage) || Number(t.batteryVoltage) <= 0) return line("off")
  var cell = known(t.cellVoltage) ? Number(t.cellVoltage) : -1, left = known(t.batteryRemaining) ? Number(t.batteryRemaining) : -1
  // A drone may fly on two: the emptiest counts (as in preflight_check).
  var others = t.otherBatteries || [], second = false
  for (var i = 0; i < others.length; i++) {
   var c = known(others[i].cellVoltage) ? Number(others[i].cellVoltage) : -1, p = known(others[i].batteryRemaining) ? Number(others[i].batteryRemaining) : -1
   if (c > 0 && (cell <= 0 || c < cell)) cell = c
   if (p >= 0 && (left < 0 || p < left)) { left = p; second = true }
  }
  var byPercent = second && left < 20 && !(cell > 0 && cell < cellMin)  // the other one's percent, not the first one's volts
  var words = cell > 0 && !byPercent ? String(cell.toFixed(2)).replace(".", ",") + " В/банку" : Math.round(left) + "%"
  // On the ground a low battery is only amber, however low (owner 2026-12-21); red stays for a drone that flies.
  var low = cell > 0 && cell < cellMin
  // 0 is also what a monitor with no capacity set sends: from the second battery never red (as in flight_alerts).
  if ((t.armed === true && (low || (left >= (second ? 1 : 0) && left < 10))) || alertLevel("cell-voltage-low") === "bad") return line("bad", "батарея розряджена: " + words, "батарея: " + words)
  if (low || alertLevel("cell-voltage-low") === "warn" || (left >= 0 && left < 20)) return line("warn", "батарея низька: " + words, "батарея: " + words, "Замініть акумулятор на заряджений перед польотом.", "батарея: " + words + " — низька")
  return line("ok")
 }
 // The dish is not hardware here (audit 2026-12-19): its alerts, update and sky live in the «Starlink» window.
 readonly property var gps: {
  // ONE decision (gps_source.verdict): a drone without GPS, «Не вважати за проблему», the position from Starlink, and
  // the last GPS answer held through a late poll (owner 2026-12-10: the GPS flickered amber ↔ green indoors).
  var src = typeof gpsSource !== "undefined" && gpsSource !== null ? gpsSource : null
  if (src !== null) return setup || (rebooting && !fcLive) ? line("off") : line(src.level, src.brief)
  var fix = telemetry.gpsFix
  if (!fcLive || fix === undefined || fix === null) return line("off")
  return Number(fix) >= 3 ? line("ok") : line("warn", Number(fix) === 2 ? "GPS: лише 2D" : "GPS: немає фіксу", "", "Дочекайтеся 3D-фіксу під відкритим небом.")
 }
 readonly property var controlOff: !setup && typeof cameraAgent !== "undefined" && cameraAgent !== null ? (cameraAgent.controlOff || ({})) : ({})
 readonly property var controller: {
  var h = typeof controllerRuntime !== "undefined" && controllerRuntime !== null ? controllerRuntime.health : ""
  var why = typeof controllerRuntime !== "undefined" && controllerRuntime !== null ? controllerRuntime.summary : ""
  if (h === "ready") {
   // The radio is fine, but the drone does not listen to it and the pilot can change that (the ARM switch up before
   // «▶», bench 2.1.45): never a green «усе працює» over controls that are off (camera_agent.control_off).
   if (controlOff.level) return line(controlOff.level, controlOff.text, controlOff.brief, controlOff.todo)
   return line("ok")
  }
  if (h === "problem") return line("bad", "пульт: " + (why || "не працює"), fit(why ? "пульт: " + why : "", "пульт: не працює"))
  if (h === "attention") return line("warn", "пульт: " + (why || "потребує уваги"), fit(why ? "пульт: " + why : "", "пульт: потребує уваги"), "Перевірте кабель USB пульта й стіки в «Налаштувати».")
  return line("off")  // no radio on this PC: the drone flies from its own radio
 }
 // No radio on this PC: amber everywhere (owner 2026-12-15 «жовті», it replaces the 2026-12-12 rule): in «ПК», in the
 // flight bar's «Обладнання» and in «Готово до польоту»; the station only watches, it does not control the drone.
 readonly property bool radioMissing: !setup && controller.level === "off" && typeof controllerRuntime !== "undefined"
   && controllerRuntime !== null && controllerRuntime.absent === true
 readonly property var radio: commandsHere && panel.controlsCause === "radio" ? line("bad", "пульт не відповідає: команди не доходять до дрона", "пульт не відповідає") : radioMissing ? line("warn", "пульт не підключено: станція не керує дроном, лише дивиться", "пульт не підключено", "Підключіть пульт кабелем USB і натисніть «Налаштувати».") : follows(controller, noCommands && !commandsHere)
 readonly property var recording: {
  if (typeof dvrRuntime === "undefined" || dvrRuntime === null) return line("off")
  if (dvrRuntime.lowSpace) return line("warn", "мало місця для запису", "", "Звільніть місце на диску ПК або видаліть старі записи.")
  return dvrRuntime.recording ? line("ok") : line("off")
 }
 // «ПК» (pc_power): the PC will not sleep or restart during the flight; amber when Windows did not take it or waits to restart.
 readonly property var pc: {
  if (typeof pcPower === "undefined" || pcPower === null) return line("off")
  var lv = pcPower.level
  return lv === "warn" ? line("warn", "ПК: " + pcPower.text, pcPower.brief, "Поставте ПК на живлення й вимкніть сон у налаштуваннях електроживлення Windows.") : line(lv === "ok" ? "ok" : "off")
 }
 // A window with no frames. Camera 2 knows why (extra_windows: «why» = it cannot send, «rest» = the camera itself stopped it: its heat, or a pause of an older firmware):
 // that is told, as its own window does, never «відновлює потік сама» (bench 2.1.47).
 function silent(name, w) {
  // The window's top says the short words and, under them, the reason itself.
  function told(text, head) { text = text.indexOf(head) === 0 ? text.slice(head.length) : text; return text.charAt(0).toUpperCase() + text.slice(1) }
  var why = grounded ? String(w.why || "") : String(w.why || "").split(": вимкніть")[0]
  if (why) return line("warn", name + ": " + why, fit(name + ": не надсилає", "потік: не надсилає"), told(why, "не надсилає: ") + ". Для польоту камера 2 не потрібна.")
  if (w.rest) return line("warn", name + ": " + w.rest, fit(name + ": " + restWord(w.rest), "потік: " + restWord(w.rest)), told(w.rest, restWord(w.rest) + " — ") + ".")
  return line("warn", name + ": немає кадрів", fit(name + ": немає кадрів", "потік: немає кадрів"), "Станція відновлює потік сама; якщо кадрів нема — перевірте цю камеру.")
 }
 // «пауза», «зупинено»: the first word of camera 2's own reason (camera_pip).
 function restWord(text) { return text.split(" — ")[0] }
 // The camera's other streams (their windows): a window with no frames is amber.
 readonly property var streams: {
  var out = []
  if (typeof extraWindows === "undefined" || extraWindows === null) return out
  var wins = extraWindows.windows || [], list = extraWindows.sources || []
  for (var i = 0; i < list.length; i++) {
   var s = list[i]
   // The map has no frames of its own.
   if (s.kind === "map") continue
   var w = s.slot >= 0 ? (wins[s.slot] || {}) : {}
   out.push(s.slot < 0 || setup || (videoElsewhere && !((w.fps || 0) > 0)) || (rebooting && !((w.fps || 0) > 0)) ? line("off") : ((w.fps || 0) > 0 ? line("ok") : silent(s.name || "потік", w)))
  }
  return out
 }

 // In the panel's order: the camera, the drone, the station.
 readonly property var all: [camera].concat(streams, [cameraHealth, usb, audio, software, agent, prepare, fcLinkState, fc, power, gps, radio, recording, pc])
 function first(level) { for (var i = 0; i < all.length; i++) if (all[i].level === level) return all[i]; return null }
 function count(level) { var n = 0; for (var i = 0; i < all.length; i++) if (all[i].level === level) n++; return n }
 // For the flight bar: "problem" / "busy" (the station restarts the camera) / "attention" / "unknown" / "ready" and a short reason.
 readonly property string level: count("bad") ? "problem" : restartShown ? "busy" : (count("warn") ? "attention" : (count("unknown") || setup ? "unknown" : "ready"))
 readonly property string reason: {
  if (level === "busy") return camera.reason
  var lv = level === "problem" ? "bad" : (level === "attention" ? "warn" : (level === "unknown" ? "unknown" : ""))
  if (lv === "") return "усе працює"
  if (lv === "unknown") return setup ? "дрона немає" : (noPicture ? camera.reason : "ще перевіряю")
  var n = count(lv), f = first(lv)
  var tail = n > 1 ? " (+" + (n - 1) + ")" : ""
  return (f.brief + tail).length <= barMax ? f.brief + tail : f.brief
 }
 readonly property var reasons: {
  var out = []
  for (var i = 0; i < all.length; i++) if (all[i].reason && all[i].level !== "ok" && all[i].level !== "off") out.push(all[i].reason)
  return out
 }
 // «Обладнання»'s three groups (owner 2026-12-10, point 2): Камера / Дрон / ПК, each its worst line.
 readonly property var cameraLines: [camera].concat(streams, [cameraHealth, usb, audio, software, agent, prepare])
 readonly property var droneLines: [fcLinkState, fc, power, gps]
 readonly property var pcLines: [radio, recording, pc]
 function rank(level) { return level === "bad" ? 3 : (level === "warn" ? 2 : (level === "unknown" ? 1 : 0)) }
 // {level, brief, problem}: problem = red or amber (the group's line is coloured).
 function group(lines) {
  var worst = null, n = 0
  for (var i = 0; i < lines.length; i++) {
   var l = lines[i]
   if (rank(l.level) === 0) continue
   if (worst === null || rank(l.level) > rank(worst.level)) { worst = l; n = 1 }
   else if (rank(l.level) === rank(worst.level)) n++
  }
  if (worst === null) return {level: setup ? "off" : "ok", brief: setup ? "дрона немає" : "усе працює", problem: false}
  if (worst.level === "unknown") return {level: "unknown", brief: (restartShown || noPicture) && lines.indexOf(camera) >= 0 ? camera.reason : "ще перевіряю", problem: false}
  return {level: worst.level, brief: worst.brief + (n > 1 ? " (+" + (n - 1) + ")" : ""), problem: true}
 }
 // What the pilot should do about «ARM заборонено» (arm_block.critical's reasons), in a few words.
 function armAction(reason) {
  var r = String(reason || "")
  if (r.indexOf("Зв’язок") === 0) return "подробиці — у «Зв’язок»"
  if (r.indexOf("Starlink") === 0) return "дочекайтеся, поки антена оновиться"
  if (r.indexOf("відео") === 0) return "станція відновлює відео сама"
  if (r.indexOf("камера перезапускається") === 0) return "відео повернеться саме"
  if (r.indexOf("камера:") === 0) return r.indexOf("Оновити") >= 0 ? "оновіть прошивку камери на головному екрані" : "станція готує камеру сама"
  return ""
 }
 // The main thing in one line (owner 2026-12-10, point 1): {level: "ready"/"attention"/"problem"/"unknown", text}.
 // The order: «ARM заборонено» (arm_block), then the worst line, then an early warning by trend, then «готово».
 function top(armReason, trendWarning) {
  if (setup) return {level: "unknown", text: "Налаштування екрана: дрона немає"}
  if (armReason) {
   var act = armAction(armReason)
   return {level: "problem", text: "ARM заборонено: " + armReason + (act ? " → " + act : "")}
  }
  var lv = level === "problem" ? "bad" : (level === "attention" ? "warn" : "")
  if (lv !== "") return {level: level, text: "⚠ " + first(lv).reason}
  if (trendWarning) return {level: "attention", text: "⚠ " + trendWarning}
  if (level === "unknown") return {level: "unknown", text: noPicture ? "Відео немає — решту обладнання видно, коли повернеться картинка" : "Перевіряю обладнання…"}
  return {level: "ready", text: "✓ Готово до польоту"}
 }
 // A dot's colour for a level (the panel's lines).
 function color(level, theme) {
  return level === "bad" ? theme.bad : (level === "warn" ? theme.warn : (level === "ok" ? theme.ok : theme.textDim))
 }
}
