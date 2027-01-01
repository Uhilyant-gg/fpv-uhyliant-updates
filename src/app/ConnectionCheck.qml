import QtQuick

// «Зв’язок» as a chain (owner, 2026-12-05, option «В»): Дрон → Камера → канал → Інтернет → ПК. Each link is
// green / amber / red / grey with the reason in plain words when it is not fine, and its numbers for the
// panel; the flight bar's «Зв’язок» shows the worst link (the drone's own link is «Обладнання»'s, not counted
// here). Under the chain: what the station is doing about it, or nothing when all is well.
// Levels as in HardwareCheck: "bad", "warn", "ok", "off", "unknown".
QtObject {
 property var video: ({})
 property string transport: ""

 readonly property bool setup: typeof setupScreen !== "undefined" && setupScreen !== null && setupScreen.active === true
 readonly property string deviceId: typeof devicesModel !== "undefined" && devicesModel !== null ? devicesModel.activeId : ""
 readonly property bool rtKnown: typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null
 readonly property string kind: rtKnown ? (connectionsRuntime.selected[deviceId] || "") : ""
 readonly property var link: rtKnown ? ((connectionsRuntime.statuses[deviceId] || {})[kind] || ({})) : ({})
 readonly property bool doctorKnown: typeof linkDoctor !== "undefined" && linkDoctor !== null
 readonly property var doctor: doctorKnown ? (linkDoctor.details || ({})) : ({})
 readonly property string code: doctorKnown ? (linkDoctor.code || "") : ""
 property bool lost: typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.lost === true
 property int lostSeconds: typeof linkMonitor !== "undefined" && linkMonitor !== null ? linkMonitor.lostSeconds : 0
 // The station itself restarts the flown camera: its silence is expected (bench 2.1.44, bug 3).
 readonly property bool rebooting: lost && typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.cameraRestarting === true
 readonly property bool dishKnown: typeof starlinkDish !== "undefined" && starlinkDish !== null
 readonly property bool dish: dishKnown && starlinkDish.available === true
 readonly property var dishStatus: dish ? (starlinkDish.status || ({})) : ({})
 // No drone to look at: the whole chain is grey «не підключено», nothing amber or red.
 readonly property bool none: setup || deviceId === ""
 // A camera pushing to a static IP is not pinged: the video arriving is its answer.
 readonly property bool pushing: kind === "static" && doctor.hasStream === true && !lost
 readonly property bool playing: !lost && (video.state === "playing" || pushing || (typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.fps > 0))
 // Another station flies the camera and gets its video: no video is no break of this link; the camera's answers show it.
 readonly property bool videoElsewhere: typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.videoElsewhere === true
 readonly property bool cameraSilent: videoElsewhere && typeof linkPanel !== "undefined" && linkPanel !== null && (linkPanel.state || {}).cameraRed === true
 // What must come through this link does come: the video, or, where it goes to another station, the camera's answers.
 readonly property bool arriving: videoElsewhere ? !cameraSilent : playing
 readonly property bool lan: kind === "" || kind === "local"

 // reason: the whole cause (the chain in «Зв’язок», the hover hint); brief («short» is a reserved word in older Qt JS): what the flight bar shows in one line,
 // «<що>: <стан>» ≤ SHORT_MAX characters (owner 2026-12-09: «скороти опис, тільки конкретика»).
 readonly property int shortMax: 26
 readonly property int barMax: 31  // with « · 12 с» / « (+2)» only when it still fits
 function line(level, reason, brief) { return {level: level, reason: reason || "", brief: brief || reason || ""} }
 // The text itself when it is short enough, else its first part, else the fixed short words.
 function fit(text, fallback) {
  text = String(text || "")
  var head = text.split(" (")[0].split(" · ")[0].trim()  // without its explanation in brackets or after «·»
  return text !== "" && text.length <= shortMax ? text : (head !== "" && head.length <= shortMax ? head : fallback)
 }
 function pct(v) { return String(Math.round(Number(v) * 10) / 10).replace(".", ",") + " %" }
 function mbps(kbps) { return (Number(kbps) / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" }
 function known(v) { return v !== null && v !== undefined }

 // What the channel is, named by the station itself (never «не вибрано»).
 readonly property string channelName: {
  if (lan) return "Локальна мережа"
  if (kind === "cloud") return (dish ? "Starlink · " : "") + "WireGuard"
  if (dish) return "Starlink"
  return "SIM / інтернет"
 }
 readonly property string kindLabel: {
  return rtKnown ? connectionsRuntime.labelFor(deviceId, kind || "local") : ""
 }
 readonly property var dns: typeof dnsPing !== "undefined" && dnsPing !== null ? (dnsPing.results || []) : []
 readonly property int dnsBest: {
  var best = -1
  for (var i = 0; i < dns.length; i++) if (known(dns[i].ms) && (best < 0 || dns[i].ms < best)) best = dns[i].ms
  return best
 }
 readonly property var pc: typeof pcNetwork !== "undefined" && pcNetwork !== null ? (pcNetwork.state || ({})) : ({})
 readonly property var fecStatus: typeof videoFec !== "undefined" && videoFec !== null ? (videoFec.status || ({})) : ({})
 readonly property var ipv6: rtKnown && deviceId !== "" && connectionsRuntime.ipv6 ? (connectionsRuntime.ipv6[deviceId] || ({})) : ({})
 readonly property var split: doctorKnown ? (linkDoctor.delaySplit || ({})) : ({})
 readonly property bool delayKnown: typeof videoDelay !== "undefined" && videoDelay !== null
 // The video's delay as the flight bar shows it: the network's alone, one way (owner 2026-12-24). This PC's share, the
 // smoothing and «Виміряти» are in the details, named for what they are.
 readonly property int delayMs: split.channel !== undefined ? Number(split.channel) : 0
 // «cloud» is the group's WireGuard hub (wireguard_hub): only our firmware Uhiles has it.
 readonly property bool wg: kind === "cloud" && rtKnown && deviceId !== "" && connectionsRuntime.wireguardFor(deviceId) === true
 readonly property bool hubKnown: typeof wireguardHub !== "undefined" && wireguardHub !== null
 readonly property bool groupKnown: typeof groupServer !== "undefined" && groupServer !== null
 readonly property var hubReach: hubKnown ? (wireguardHub.reach || ({})) : ({})
 // Re-read whenever the hub changes (its meet tick emits «changed»).
 readonly property string meetReason: wg && hubKnown && wireguardHub.state === "ready" ? (hubReach, wireguardHub.meetReason(deviceId)) : ""
 // Both ends behind CGNAT: the camera goes through a Cloudflare TURN relay (wireguard_hub.relayFor, turn_relay.py).
 readonly property var relay: wg && hubKnown && wireguardHub.state === "ready" ? (hubReach, wireguardHub.relayFor(deviceId)) : ({})
 readonly property string relayText: relay.on ? "через ретранслятор Cloudflare" + (relay.ms >= 0 ? " · до нього " + relay.ms + " мс" : "") : ""
 // Why drones cannot reach the hub from the internet (CGNAT without IPv6: no relay, owner's decision 9), or "".
 readonly property string wgProblem: !wg ? "" : (!hubKnown || wireguardHub.state !== "ready" ? "WireGuard: " + (hubKnown ? wireguardHub.message : "не налаштовано")
   : (hubReach.state && hubReach.ok !== true && !arriving ? "WireGuard: " + hubReach.message : ""))
 readonly property string dishWarning: {
  if (!dish || lan) return ""
  if ((dishStatus.alerts || []).length) return "Starlink: " + dishStatus.alerts[0]
  return dishStatus.currentlyObstructed ? "Starlink: перешкода в небі" : ""
 }
 readonly property string dishShort: {
  var shorts = dishStatus.alertsShort || []
  if ((dishStatus.alerts || []).length) return shorts.length ? "Starlink: " + shorts[0] : fit(dishWarning, "Starlink: тривога антени")
  return dishWarning
 }
 // What happened to the PC's address for pushed video (★2): working / done go to «Станція: …», failed is the break.
 readonly property var addressNote: rtKnown && deviceId !== "" && connectionsRuntime.addressNotes ? (connectionsRuntime.addressNotes[deviceId] || ({})) : ({})
 // «Адреса станції» by itself (station_reach, owner 2026-12-10): the router's port, the camera's test packet, why not.
 readonly property bool reachKnown: typeof stationReach !== "undefined" && stationReach !== null
 readonly property var reach: kind === "static" && reachKnown && deviceId !== "" ? (stationReach.revision, connectionsRuntime.statuses, stationReach.verdictFor(deviceId)) : ({})
 // The camera looked for by its MAC after its address changed (★3).
 readonly property var followNote: typeof cameraFollow !== "undefined" && cameraFollow !== null && deviceId !== "" ? (cameraFollow.notes[deviceId] || ({})) : ({})
 // The camera's test UDP packet did not reach this PC (★8, udp_check): the firewall is the break.
 readonly property bool udpBlocked: typeof videoFirewall !== "undefined" && videoFirewall !== null && (videoFirewall.state === "blocked" || videoFirewall.state === "blocked-again")
 readonly property bool fcLive: typeof fcLink !== "undefined" && fcLink !== null && fcLink.streaming === true
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true

 // --- the links -----------------------------------------------------------------------------------------------
 readonly property var drone: {
  if (none || (rebooting && !fcLive)) return line("off")
  if (fcLive) return line("ok")
  return fcSeen ? line("bad", "польотник: немає даних") : line("off")
 }
 readonly property var camera: {
  if (none) return line("off")
  if (rebooting) return line("unknown", "камера перезапускається")
  if (lost) {
   if (code === "camera-silent") return line("bad", "камера на зв’язку, але не надсилає відео", "камера не шле відео")
   if (code === "camera-service") return line("bad", "відеосервіс камери не працює, камера перезапускає його", "відеосервіс камери впав")
   if (code === "video-only") return line("bad", "дані польотника є, а відео немає", "відео немає")
   if (code === "checking" || code === "" || code === "ok") return line("bad", "немає відео " + lostSeconds + " с")
   return line("unknown")  // the break is further along: the camera cannot be seen from here
  }
  // The camera's own load / heat is «Обладнання»'s verdict, never the link's (owner 2026-12-15): here only the chip `otherArea`.
  if (videoElsewhere) return cameraSilent ? line("bad", "камера не відповідає") : line("ok", "відео йде станції, що керує")
  return playing ? line("ok") : line("warn", "чекаю відео")
 }
 readonly property var channel: {
  if (none) return line("off")
  if (rebooting) return line("unknown")
  if (wgProblem !== "") return line(lost || !arriving ? "bad" : "warn", wgProblem, fit(wgProblem, hubKnown && wireguardHub.state === "ready" ? "WireGuard: ПК недосяжний" : "WireGuard: не готовий"))
  if (udpBlocked && (kind === "static" || transport === "tcp" || lost)) return line(lost || !arriving ? "bad" : "warn", "брандмауер Windows не пропускає відео по UDP", "брандмауер блокує UDP")
  if (kind === "static" && reach.blocked === true && !pushing) return line(lost || !arriving ? "bad" : "warn", reach.text, fit("Адреса станції: " + reach.short, fit(reach.short, "Адреса станції не працює")))
  if (kind === "static" && reach.level === "warn" && !pushing && !arriving) return line("warn", reach.text, fit("Адреса станції: " + reach.short, fit(reach.short, "Адреса станції: перевірка")))
  if (kind === "static" && addressNote.state === "failed") return line(lost || !arriving ? "bad" : "warn", addressNote.text, fit(addressNote.text, "адресу станції не задано"))
  if (lost) {
   if (pc.state === "problem") return line("unknown")  // the PC's own network is gone: that is the break (★1)
   if (code === "camera-unreachable" && lan && followNote.state === "failed") return line("bad", followNote.text, fit(followNote.text, "камеру не знайдено"))
   if (code === "camera-unreachable") {
    if (kind === "starlink" || dish) {
     var cause = dishWarning || (dishKnown ? (starlinkDish.lastOutageCause || "") : "")
     var said = cause ? (cause.indexOf("Starlink") === 0 ? cause : "Starlink: " + cause) : "камера не відповідає: ймовірно, зник зв’язок Starlink на дроні"
     return line("bad", said, dishWarning ? dishShort : fit(said.split(" (")[0], "Starlink дрона: немає"))
    }
    // Our firmware over WireGuard: why the camera is not found (the rendezvous, wireguard_hub.meetReason).
    if (wg && meetReason !== "") return line("bad", meetReason, fit(meetReason, "WireGuard: камери немає"))
    return line("bad", kind === "cloud" ? "камера не відповідає через WireGuard" : (lan ? "камера не відповідає в локальній мережі" : "камера не відповідає"), "камера не відповідає")
   }
   if (code === "no-packets") return line("bad", "від камери не приходить жодного пакета відео", "пакетів відео немає")
   if (code === "pc-offline" || code === "no-picture") return line("unknown")
   return line("unknown")
  }
  if (!pushing && link.state === "unavailable" && !arriving) return line("bad", "канал: " + (link.label || "недоступний"), fit("канал: " + (link.label || "недоступний"), "канал недоступний"))
  var loss = Number(doctor.lossPct || 0)
  if (loss >= 3) return line(loss >= 10 ? "bad" : "warn", "втрати " + pct(loss))
  if (dishWarning !== "") return line("warn", dishWarning, dishShort)
  if (delayMs > 250) return line("bad", "затримка по мережі " + delayMs + " мс")
  if (delayMs > 100) return line("warn", "затримка по мережі " + delayMs + " мс")
  if (Number(doctor.jitterMs || 0) >= 30) return line("warn", "відео приходить нерівно", "відео нерівне")
  if (transport === "tcp") return line("warn", "відео йде запасним, повільнішим шляхом", "запасний шлях")
  if (fecStatus.state === "attention") return line("warn", "захист від втрат: " + (fecStatus.text || "не працює"), "захист втрат не діє")
  if (relayText !== "" && (pushing || arriving)) return line("warn", relayText + " (прямого шляху немає)", "запасний сервер")
  if (pushing || link.state === "available" || arriving) return line("ok")
  return line("unknown", "перевіряю канал")
 }
 readonly property var internet: {
  if (none || lan) return line("off")
  if (doctor.internet === false || code === "pc-offline") return line("bad", "Інтернет ПК: немає")
  if (dns.length && dnsBest < 0) return line("bad", "Інтернет ПК: немає (жоден DNS-сервер не відповів)", "Інтернет ПК: немає")
  if (dnsBest > 150) return line("warn", "Інтернет ПК повільний: " + dnsBest + " мс", "Інтернет ПК: " + dnsBest + " мс")
  if (doctor.internet === true || dnsBest >= 0) return line("ok")
  return line("unknown", "перевіряю інтернет")
 }
 readonly property var pcLink: {
  if (none) return line("off")
  if (lost && !rebooting && code === "no-picture") return line("bad", "відео приходить, але не показується: чекаю повного кадру", "чекаю повного кадру")
  if (pc.state === "problem") return line("bad", "Мережа ПК: " + (pc.text || "немає"), fit("Мережа ПК: " + (pc.text || "немає"), fit(pc.text, "Мережа ПК пропала")))
  return lost ? line("unknown") : line("ok")
 }

 // Short words on each link (its reason when not fine) and the numbers that unfold under it.
 function value(l, okText) {
  if (none) return "не підключено"
  if (l.level === "unknown" && !l.reason) return "невідомо"
  if (l.level === "off") return l === drone ? "польотника не видно" : "не потрібен"
  return l.reason || okText
 }
 readonly property var links: [
  {key: "drone", name: "Дрон", level: drone.level, reason: drone.reason, value: value(drone, "польотник на зв’язку")},
  {key: "camera", name: "Камера", level: camera.level, reason: camera.reason,
   value: value(camera, typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.fps > 0 ? linkMonitor.fps + " к/с" : "відео є")},
  {key: "channel", name: channelName, level: channel.level, reason: channel.reason,
   value: value(channel, link.state === "available" && known(link.latencyMs) ? link.latencyMs + " мс" : (pushing ? "відео надходить" : "працює"))},
  {key: "internet", name: "Інтернет", level: internet.level, reason: internet.reason, hidden: lan,
   value: value(internet, dnsBest >= 0 ? "✓ " + dnsBest + " мс" : "є")},
  {key: "pc", name: "ПК", level: pcLink.level, reason: pcLink.reason,
   value: value(pcLink, split.pc !== undefined ? "≈ " + split.pc + " мс у ПК" : "працює")}
 ]

 function row(k, v, tip) { return {k: k, v: String(v), tip: tip || ""} }
 // «IPv6 камери» / «IPv6 ПК» in plain words (owner 2026-12-12); the addresses only in the hover hint.
 function ipv6Rows() {
  if (!ipv6.text) return []
  if (ipv6.state === "unknown" || ipv6.pc === undefined) return [row("IPv6", ipv6.text)]
  var cam = ipv6.cameraKnown === false ? "ще не перевірено"
    : (ipv6.camera ? "є" + (ipv6.pc ? " · прямий шлях " + (ipv6.direct ? "працює" : "закритий (роутер або оператор)") : "") : "немає")
  var pc = ipv6.pc ? (ipv6.internet ? "є" : "є, але інтернету через нього немає") : "немає"
  return [row("IPv6 камери", cam, ipv6.camera ? "Адреса камери: " + ipv6.camera : ""),
          row("IPv6 ПК", pc, ipv6.pc ? "Адреса цього ПК: " + ipv6.pc : "")]
 }
 function numbersFor(key) {
  var out = []
  if (key === "drone") {
   out.push(row("Польотник", fcLive ? "дані надходять" : (fcSeen ? "дані були, зараз немає" : "не видно · політ без телеметрії")))
   if (typeof fcLink !== "undefined" && fcLink !== null && fcLink.text) out.push(row("Порт", fcLink.text))
  } else if (key === "camera") {
   var lm = typeof linkMonitor !== "undefined" && linkMonitor !== null ? linkMonitor : null
   if (lm) out.push(row("Кадри", lm.fps + " к/с" + (lm.frameSize ? " · " + lm.frameSize : "")))
   if (doctor.codec) out.push(row("Кодек", doctor.codec + (known(doctor.refreshS) ? " · оновлення смугою за " + String(doctor.refreshS).replace(".", ",") + " с, повний кадр лише після втрат" : known(doctor.keyframeS) ? " · повний кадр кожні " + String(doctor.keyframeS).replace(".", ",") + " с" : "")))
   if (known(doctor.keyframeKb) && known(doctor.frameKb)) out.push(row("Розмір кадру", "повний " + String(doctor.keyframeKb).replace(".", ",") + " КБ · звичайний " + String(doctor.frameKb).replace(".", ",") + " КБ"))
   if (lost) out.push(row("Відео", "немає " + lostSeconds + " с"))
  } else if (key === "channel") {
   out.push(row("Шлях", kindLabel || channelName))
   if (link.label && !pushing) out.push(row("Затримка до камери", link.label))
   if (doctor.hasStream) {
    out.push(row("Втрати", pct(doctor.lossPct || 0)))
    out.push(row("Нерівність", Math.round(doctor.jitterMs || 0) + " мс"))
    // with the USB camera's second stream (owner 2026-12-16): both together on the link
    var second = typeof cameraPip !== "undefined" && cameraPip !== null ? Number(cameraPip.receivedKbps || 0) : 0
    out.push(row("Бітрейт", second > 0 ? mbps((doctor.kbps || 0) + second) + " разом · відео " + mbps(doctor.kbps || 0) + " + друге (USB) " + mbps(second) : mbps(doctor.kbps || 0)))
    if (doctor.smoothingMs) out.push(row("Згладжування", doctor.smoothingMs + " мс"))
    if (doctor.hiddenFrames) out.push(row("Сховано битих кадрів", doctor.hiddenFrames + " (пауза " + Math.round(doctor.frozenMs || 0) + " мс)"))
   }
   if (transport !== "") out.push(row("Спосіб відео", transport === "tcp" ? "TCP (запасний) · UDP не проходить" : "UDP"))
   if (fecStatus.text) out.push(row("Захист від втрат", fecStatus.text))
   if (dish) out.push(row("Starlink", (dishStatus.stateText || "") + " · " + dishStatus.latencyMs + " мс · небо закрите " + String(dishStatus.obstructedPct || 0).replace(".", ",") + " %"))
   else if (dishKnown && (kind === "starlink") && starlinkDish.reason) out.push(row("Starlink", starlinkDish.reason))
   if (kind === "static" && reach.text) out.push(row("Адреса станції", reach.text))
   if (kind === "static" && reach.detail) out.push(row("Порт на роутері", reach.detail))
   if (wg) out.push(row("WireGuard", hubKnown ? (wireguardHub.state === "ready" ? (hubReach.message || "хаб працює") : wireguardHub.message) : "—"))
   if (relayText !== "") out.push(row("Ретранслятор", relayText.replace("через ", "")))
   // The group's hub (the group server) works or does not answer.
   if (groupKnown && groupServer.wireguardText) out.push(row("WireGuard групи", groupServer.wireguardText))
   out = out.concat(ipv6Rows())
  } else if (key === "internet" || (key === "pc" && lan)) {
   // The DNS servers and «Усі мережі ПК» are under «▸ Для діагностики» (diagRows), not here (owner 2026-12-15).
   if (key === "internet") out.push(row("Інтернет ПК", doctor.internet === true ? "є" : (doctor.internet === false ? "немає · перевірте роутер або провайдера" : "перевіряю…")))
  }
  if (key === "pc") {
   out.unshift(row("Мережа ПК", pc.text || "перевіряю…"))
   if (split.total !== undefined) {
    out.push(row("Затримка по мережі", split.channel + " мс в один бік"))
    out.push(row(split.measured ? "Камера, ПК і монітор" : "Цей ПК", (split.measured ? "" : "≈ ") + split.pc + " мс" + (split.measured ? "" : " · камера й монітор не враховані")))
   }
   if (delayKnown && videoDelay.resultMs > 0) out.push(row("Виміряно точно", videoDelay.resultMs + " мс о " + videoDelay.resultAt))
  }
  return out
 }

 // What only a technician needs, for «▸ Для діагностики» of the «Зв’язок» window: every DNS server and all the PC's networks.
 function diagRows() {
  var out = []
  for (var i = 0; i < dns.length; i++)
   out.push(row("DNS " + dns[i].name, known(dns[i].ms) ? dns[i].ms + " мс" + (dns[i].answered < dns[i].tries ? " (відповів " + dns[i].answered + " з " + dns[i].tries + ")" : "") : "не відповідає"))
  if (!dns.length) out.push(row("DNS", "перевіряю…"))
  if (pc.detail) out.push(row("", pc.detail))
  return out
 }

 // What the station is doing about it, in its own words; nothing when all is well.
 readonly property var actions: {
  var out = []
  if (none) return out
  if (lost) out.push(lan || kind === "cloud" || kind === "starlink" ? "шукаю камеру кожні 2 с і перепідключаю відео" : "чекаю відео від камери й перепідключаю його")
  if (followNote.state === "done" || (lost && followNote.state === "working")) out.push(followNote.text)
  if (kind === "static" && (addressNote.state === "working" || addressNote.state === "done")) out.push(addressNote.text)
  if (transport === "tcp") out.push("показую відео по TCP, кожні 30 с пробую UDP")
  var m = /запас (\d+) %/.exec(fecStatus.text || "")
  if (fecStatus.state === "ready" && m) out.push("захист від втрат " + m[1] + " %")
  var held = typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.held === true
  if (held) out.push("тримаю останній чистий кадр і попросила в камери новий")
  else if (Number(doctor.hiddenFrames || 0) > 0) out.push("сховала битих кадрів: " + doctor.hiddenFrames)
  return out
 }

 // --- for the flight bar --------------------------------------------------------------------------------------
 // A problem of another window's area: a small link chip under the verdict, never the verdict or its colour (owner 2026-12-15).
 readonly property var otherArea: code === "camera-health" && !none ? {text: "Камера перевантажена", target: "hardware"} : ({})
 readonly property var all: [camera, channel, internet, pcLink]
 function first(level) { for (var i = 0; i < all.length; i++) if (all[i].level === level) return all[i]; return null }
 function count(level) { var n = 0; for (var i = 0; i < all.length; i++) if (all[i].level === level) n++; return n }
 // "problem" / "attention" / "unknown" / "ready" and a short reason ("" when fine).
 // «Зв’язок погіршується» (link_watch, owner 2026-12-10): loss / delay / jitter rising over ~10 s while the video
 // still plays: amber before an outage, never over a red or amber link of its own.
 readonly property bool watchKnown: typeof linkWatch !== "undefined" && linkWatch !== null
 readonly property bool worsening: watchKnown && linkWatch.worsening === true && !lost && !none
 readonly property string trendText: worsening ? (linkWatch.trendText || "") : ""
 readonly property string level: count("bad") ? "problem" : rebooting ? "busy" : (count("warn") || worsening ? "attention" : lost && !none ? "problem" : (setup ? "unknown" : (count("unknown") && first("unknown").reason ? "unknown" : "ready")))
 readonly property string reason: {
  if (level === "ready") return ""
  if (setup) return "дрона немає"
  if (level === "busy") return camera.reason
  var lv = level === "problem" ? "bad" : (level === "attention" ? "warn" : "unknown")
  var n = count(lv), f = first(lv)
  if (!f) return lost ? "немає відео " + lostSeconds + " с" : "зв’язок погіршується"  // no link to blame: the video, or the trend alone
  var tail = lost && level === "problem" && f !== camera ? " · " + lostSeconds + " с" : (n > 1 ? " (+" + (n - 1) + ")" : "")
  return (f.brief + tail).length <= barMax ? f.brief + tail : f.brief
 }
 readonly property var reasons: {
  var out = []
  for (var i = 0; i < all.length; i++) if (all[i].reason && all[i].level !== "ok" && all[i].level !== "off") out.push(all[i].reason)
  return out
 }
 // --- the window's top line (owner 2026-12-10, point 1) -----------------------------------------------------------
 // What is wrong + what the station does or what the pilot should do, from the same worst link as the bar:
 // «Відео немає: камера не відповідає → шукаю камеру й перепідключаю відео»; all well: «Усе гаразд · Локальна · 12 мс».
 readonly property string shortChannel: lan ? "Локальна" : (kind === "cloud" ? "WireGuard" : (kind === "static" ? "Адреса станції" : (kind === "starlink" ? (dish ? "Starlink" : "IPv6") : channelName)))
 readonly property int headMs: link.state === "available" && known(link.latencyMs) ? Number(link.latencyMs) : delayMs
 function cap(text) { text = String(text || ""); return text.length ? text.charAt(0).toUpperCase() + text.slice(1) : text }
 // With the video lost the drone may be flying: never advice to cut power or restart (bench 2.1.51), only what the
 // station does by itself.
 function todo(l) {
  if (l === pcLink) {
   if (lost && code === "no-picture") return "станція попросила в камери повний кадр"
   if (pc.state === "problem") return "перевірте Wi-Fi або кабель цього ПК"
   return "знизьте пресет відео"
  }
  if (l === internet) return "перевірте роутер або інтернет цього ПК"
  if (l === camera) {
   if (code === "camera-service") return "чекаю, поки камера запустить його знову"
   if (code === "camera-silent" || code === "video-only") return "станція просить у камери відео"
   if (lost) return "шукаю причину й перепідключаю відео"
   return "станція підключає відео"
  }
  // the channel
  if (wgProblem !== "") return lost ? "станція перепідключає WireGuard" : "станція стежить за WireGuard"
  if (udpBlocked) return "потрібен дозвіл Windows: натисніть «Дозволити UDP» (ланка каналу)"
  if (kind === "static" && (reach.blocked === true || reach.level === "warn")) return "станція просить роутер відкрити порт; не вийде — виберіть WireGuard"
  if (kind === "static" && addressNote.state === "failed") return "у ⚙ камери натисніть «Підготувати ще раз»"
  if (lost) {
   if (code === "no-packets") return "чекаю відео від камери; перевірте тип підключення в її ⚙"
   return "шукаю камеру й перепідключаю відео"
  }
  var loss = Number(doctor.lossPct || 0)
  if (loss >= 3) return "станція вмикає захист від втрат; не мине — знизьте пресет"
  if (dishWarning !== "") return "тримайте дрон під відкритим небом"
  if (delayMs > 100) return "знизьте пресет відео або виберіть швидший спосіб зв’язку"
  if (Number(doctor.jitterMs || 0) >= 30) return "станція згладжує відео"
  if (transport === "tcp") return "натисніть «Дозволити UDP» (ланка каналу)"
  if (fecStatus.state === "attention") return "станція пробує знову"
  return "шукаю камеру"
 }
 readonly property var headline: {
  if (none) return {level: "off", text: setup ? "Дрона немає — налаштування екрана" : "Камеру не вибрано"}
  var f = first("bad") || first("warn")
  if (!f && worsening) return {level: "warn", text: "Зв’язок погіршується: " + trendText + " → тримайте дрон ближче, станція стежить"}
  if (!f && rebooting) return {level: "busy", text: "Камера перезапускається → відео повернеться саме, приблизно за хвилину"}
  if (!f) {
   // Never «✓» nor a calm «чекаю» while the video is lost (audit E2), whatever the links say.
   if (lost) return {level: "bad", text: "Відео немає " + lostSeconds + " с → " + todo(camera)}
   if (videoElsewhere) return {level: "ok", text: "Лише перегляд · відео йде станції, що керує"}
   if (!playing) return {level: "unknown", text: "Чекаю відео від камери…"}
   return {level: "ok", text: "Усе гаразд · " + shortChannel + (headMs > 0 ? " · " + headMs + " мс" : "")}
  }
  var reason = f.reason || f.brief || ""
  var what = lost ? (f === camera && (code === "checking" || code === "" || code === "ok") ? "Відео немає " + lostSeconds + " с" : "Відео немає: " + reason) : cap(reason)
  return {level: f.level, text: what + " → " + todo(f)}
 }

 // Hover on a link (owner 2026-12-10, point 6): what it is and what can break there, in plain words.
 function hintFor(key) {
  var h = {
   drone: "Польотник дрона: його дані (АКБ, GPS, висота) йдуть через камеру. Ламається: дріт між камерою й польотником, польотник вимкнений.",
   camera: "Камера на дроні: знімає й надсилає відео. Ламається: живлення камери, перегрів, відеосервіс камери завис.",
   channel: "Шлях відео від камери до ПК (" + channelName + "). Ламається: слабкий сигнал, перешкоди, роутер, брандмауер Windows, WireGuard.",
   internet: "Інтернет цього ПК: потрібен, коли дрон далеко. Ламається: роутер, провайдер, SIM, тарілка Starlink.",
   pc: "Цей ПК: приймає й показує відео. Ламається: Wi-Fi або кабель ПК, перевантажений процесор, затримка екрана."
  }
  return (h[key] || "") + " Натисніть — цифри цієї ланки."
 }
 function color(level, theme) {
  return level === "bad" ? theme.bad : (level === "warn" ? theme.warn : (level === "ok" ? theme.ok : theme.textDim))
 }
}
