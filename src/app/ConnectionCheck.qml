import QtQuick

// One verdict for the lines of «Зв’язок» about the link in flight (owner, 2026-12-05): the panel colours its dots
// from here and the flight bar's «Зв’язок» shows the worst of them. Lines the panel refreshes only while it is
// open (Мережа ПК, IPv6, DNS-пінг) are a look, not the link: they never colour the bar.
// Levels as in HardwareCheck: "bad", "warn", "ok", "off", "unknown".
QtObject {
 property var video: ({})
 property string transport: ""

 readonly property bool setup: typeof setupScreen !== "undefined" && setupScreen !== null && setupScreen.active === true
 readonly property string deviceId: typeof devicesModel !== "undefined" && devicesModel !== null ? devicesModel.activeId : ""
 readonly property string kind: typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null ? (connectionsRuntime.selected[deviceId] || "") : ""
 readonly property var link: typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null ? ((connectionsRuntime.statuses[deviceId] || {})[kind] || ({})) : ({})
 readonly property var doctor: typeof linkDoctor !== "undefined" && linkDoctor !== null ? (linkDoctor.details || ({})) : ({})
 property bool lost: typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.lost === true
 property int lostSeconds: typeof linkMonitor !== "undefined" && linkMonitor !== null ? linkMonitor.lostSeconds : 0
 readonly property bool dishKnown: typeof starlinkDish !== "undefined" && starlinkDish !== null

 function line(level, reason) { return {level: level, reason: reason || ""} }

 readonly property var videoLine: {
  if (setup) return line("off")
  if (lost) return line("bad", "немає відео " + lostSeconds + " с")
  if (video.state !== "playing") return line("warn", "чекаю відео")
  return line("ok")
 }
 // A camera pushing to a static IP is not pinged: the video arriving is its answer.
 readonly property bool pushing: kind === "static" && doctor.hasStream === true && !lost
 readonly property var channel: {
  if (setup) return line("off")
  if (pushing || link.state === "available") return line("ok")
  if (kind === "") return line("warn", "тип зв’язку не вибрано")
  if (link.state === "unavailable") return line("bad", "канал: " + (link.label || "недоступний"))
  return line("warn", "канал: " + (link.label || "немає даних"))
 }
 readonly property var doctorLine: typeof linkDoctor !== "undefined" && linkDoctor !== null && linkDoctor.level === "warning" && !setup
   ? line("warn", "зв’язок нестабільний") : line("off")
 readonly property var transportLine: transport === "tcp" ? line("warn", "відео по TCP: UDP не проходить") : (transport !== "" ? line("ok") : line("off"))
 readonly property int delayMs: {
  var split = typeof linkDoctor !== "undefined" && linkDoctor !== null ? (linkDoctor.delaySplit || {}) : {}
  if (split.total !== undefined) return Number(split.total)
  return typeof videoDelay !== "undefined" && videoDelay !== null ? Number(videoDelay.resultMs || 0) : 0
 }
 readonly property var delay: delayMs <= 0 || setup ? line("off")
   : (delayMs <= 150 ? line("ok") : (delayMs <= 300 ? line("warn", "затримка відео " + delayMs + " мс") : line("bad", "затримка відео " + delayMs + " мс")))
 readonly property var internet: {
  if (kind === "" || kind === "local" || setup) return line("off")
  if (doctor.internet === true) return line("ok")
  return doctor.internet === false ? line("bad", "немає інтернету на ПК") : line("unknown", "перевіряю інтернет")
 }
 readonly property var fec: {
  var st = typeof videoFec !== "undefined" && videoFec !== null ? (videoFec.status || {}) : {}
  if (deviceId === "" || setup) return line("off")
  if (st.state === "ready" || st.state === "ok") return line("ok")
  return st.state === "attention" ? line("warn", "захист від втрат: " + (st.text || "потребує уваги")) : line("off")
 }
 readonly property var zerotier: {
  if (kind !== "cloud") return line("off")
  var rt = typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null ? connectionsRuntime : null
  return rt && rt.zerotierState === "ok" ? line("ok") : line("bad", "ZeroTier: " + ((rt ? rt.zerotierText : "") || "немає даних"))
 }
 readonly property var starlink: {
  if (!dishKnown || !starlinkDish.available) return line("off")
  var st = starlinkDish.status || {}
  if ((st.alerts || []).length) return line("warn", "Starlink: " + st.alerts[0])
  return st.currentlyObstructed ? line("warn", "Starlink: небо закрите") : line("ok")
 }
 readonly property var fix: {
  var known = typeof diagnosticsRuntime !== "undefined" && diagnosticsRuntime !== null
  var f = known ? ((diagnosticsRuntime.snapshot.networkHealth || {}).remediation || null) : null
  return f ? line("warn", "станція може виправити: " + f.title) : line("off")
 }

 readonly property var all: [videoLine, channel, doctorLine, transportLine, delay, internet, zerotier, starlink, fec, fix]
 function first(level) { for (var i = 0; i < all.length; i++) if (all[i].level === level) return all[i]; return null }
 function count(level) { var n = 0; for (var i = 0; i < all.length; i++) if (all[i].level === level) n++; return n }
 // For the flight bar: "problem" / "attention" / "unknown" / "ready" and a short reason ("" when fine).
 readonly property string level: count("bad") ? "problem" : (count("warn") ? "attention" : (count("unknown") || setup ? "unknown" : "ready"))
 readonly property string reason: {
  if (level === "ready") return ""
  if (setup && level === "unknown") return "дрона немає"
  var lv = level === "problem" ? "bad" : (level === "attention" ? "warn" : "unknown")
  var n = count(lv), f = first(lv)
  return f.reason + (n > 1 ? " (+" + (n - 1) + ")" : "")
 }
 readonly property var reasons: {
  var out = []
  for (var i = 0; i < all.length; i++) if (all[i].reason && all[i].level !== "ok" && all[i].level !== "off") out.push(all[i].reason)
  return out
 }
 function color(level, theme) {
  return level === "bad" ? theme.bad : (level === "warn" ? theme.warn : (level === "ok" ? theme.ok : theme.textDim))
 }
}
