import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Зв’язок» in the approved design (owner 2026-12-15, docs/design/windows-concept/1-windows-compact.html and
// 2-windows-expanded.html): the header, the verdict, the path chips (Авто · WireGuard · Локальна · Адреса станції · IPv6),
// six numbers, the delay and loss charts of the last 15 minutes, the signal path (a click unfolds its numbers), this
// flight's events and «Для діагностики» folded. Only the link: the camera itself (fps, temperature) is «Обладнання»'s.
// The data comes from ConnectionCheck (the same verdicts as the flight bar) and the runtimes; nothing here blocks.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openStarlink()
 // «Графіки потоків» (owner 2026-12-16), from here since the delay graph left the flight bar.
 signal openCharts()
 signal measureDelay()
 signal openUdpGuide()
 signal openPreflight()
 signal openHardware()
 readonly property var advice: typeof linkDoctor !== "undefined" && linkDoctor ? (linkDoctor.advice || []) : []
 property var history: ({})
 property string linkLabel: ""
 property int outages: 0
 property string lastCause: ""
 property var outageList: []  // this flight's outages: {time, seconds, side, cause}
 property bool starlink: false
 // In flight (the drone is armed) the «Перед польотом» link is gone: it is for the ground only (owner 2026-12-15).
 readonly property bool inFlight: typeof telemetryRuntime !== "undefined" && telemetryRuntime !== null && (telemetryRuntime.fields || ({})).armed === true
 // How the main video comes: "udp", "tcp" (the spare way when UDP does not get through) or "" (owner, 2026-12-04).
 property string transport: ""
 // The link unfolded in the signal path ("" = none).
 property string openKey: ""
 property alias diagOpen: diag.open
 // The unfolded look (2-windows-expanded.html): section titles over the path and the events.
 readonly property bool expanded: diagOpen || openKey !== ""
 ConnectionCheck {
  id: check
  transport: root.transport
  video: typeof videoRuntime !== "undefined" && videoRuntime !== null ? videoRuntime.diagnostics : ({})
 }
 readonly property int outageCount: root.outageList.length > 0 ? root.outageList.length : root.outages
 // What the silent check at «Почати політ» found on the link (preflight_check.py): the exact cause of a red bar.
 readonly property var preflightLink: typeof preflightCheck !== "undefined" && preflightCheck !== null ? (preflightCheck.problems, preflightCheck.problemsFor("link")) : []
 readonly property bool watchKnown: typeof linkWatch !== "undefined" && linkWatch !== null
 readonly property var hist: watchKnown && linkWatch.history ? linkWatch.history : ({})
 readonly property bool fixKnown: typeof linkAutoFix !== "undefined" && linkAutoFix !== null
 readonly property var fixes: fixKnown ? (linkAutoFix.fixes || []) : []
 readonly property bool rtKnown: typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null
 readonly property bool known: !check.none
 readonly property bool hasStream: !!(check.doctor && check.doctor.hasStream)
 readonly property bool videoLost: check.lost
 readonly property int delayNow: check.delayMs > 0 ? check.delayMs : -1
 readonly property real lossNow: hasStream && !videoLost ? Number(check.doctor.lossPct || 0) : -1
 readonly property real jitterNow: hasStream && !videoLost ? Number(check.doctor.jitterMs || 0) : -1
 readonly property real kbpsNow: hasStream && !videoLost ? Number(check.doctor.kbps || 0) : -1
 // The USB camera's second stream (owner 2026-12-16: «бітрейт обох потоків разом»), bench 2.1.31: the tile had only the video.
 readonly property real secondKbps: typeof cameraPip !== "undefined" && cameraPip !== null ? Number(cameraPip.receivedKbps || 0) : 0
 readonly property bool presetsKnown: typeof videoPresets !== "undefined" && videoPresets !== null
 // The sheet is as tall as its content (the sheet adds its own margins).
 readonly property real fitHeight: header.height + 8 + content.implicitHeight

 // «IPv6» (owner, 2026-12-05 «включи»): looked at when the window opens and every 30 s.
 Timer {
  interval: 30000; repeat: true; triggeredOnStart: true
  running: root.visible && check.deviceId !== "" && check.rtKnown
  onTriggered: connectionsRuntime.checkIpv6(check.deviceId)
 }

 function num(v, digits) { return v === null || v === undefined || v < 0 ? "—" : theme.winNum(v, digits) }
 function shortAdvice(t) { var p = String(t).split(" → "); var r = p.length > 1 ? p.slice(1).join(" → ") : p[0]; return r.charAt(0).toUpperCase() + r.slice(1) }
 function lowerFirst(t) {
  t = String(t || "")
  if (/^(Starlink|WireGuard|ПК|UDP|TCP|IPv6|DNS|Wi-Fi)/.test(t)) return t
  return t.length ? t.charAt(0).toLowerCase() + t.slice(1) : t
 }

 // --- the verdict ---------------------------------------------------------------------------------------------------
 readonly property var headParts: String(check.headline.text || "").split(" → ")
 readonly property string headLevel: check.headline.level
 readonly property string pathName: check.lan ? "Локальна" : (check.kind === "cloud" ? "WireGuard" : (check.dish ? "Starlink дрона" : (check.kind === "static" ? "Адреса станції" : (check.kind === "starlink" ? "IPv6" : check.channelName))))
 // «через …»: the same name as it reads after the word.
 readonly property string throughName: check.lan ? "локальну мережу" : (check.kind === "static" && !check.dish ? "адресу станції" : root.pathName)
 readonly property string verdictText: {
  var t = root.headParts[0]
  if (headLevel === "off" || headLevel === "unknown" || headLevel === "busy") return t
  // This window judges the link only: whether to fly is «Обладнання»'s and ARM's to say.
  if (headLevel === "ok") return "Зв’язок у порядку"
  if (headLevel === "warn") return check.cap(t)
  return /^Відео немає/.test(t) ? t : "Проблема: " + root.lowerFirst(t)
 }
 readonly property string verdictLine: {
  if (headLevel === "ok" && check.videoElsewhere) return "Лише перегляд: відео з камери йде станції, що керує"
  if (headLevel === "ok") return "Відео йде через " + root.throughName + (root.delayNow >= 0 ? " · затримка " + root.delayNow + " мс" : "")
  return root.headParts.length > 1 ? check.cap(root.headParts.slice(1).join(" → ")) : ""
 }
 readonly property bool adviceAuto: root.advice.length > 0 && /«Авто»/.test(root.advice[0]) && presetsKnown && !(videoPresets.label, videoPresets.autoFor(0))

 // --- the path chips (Авто · WireGuard · Локальна · Адреса станції · IPv6) ---------------------------------------------------
 readonly property bool autoKnown: rtKnown && typeof connectionsRuntime.autoFor === "function"
 readonly property bool autoOn: autoKnown && check.deviceId !== "" && (connectionsRuntime.selected, connectionsRuntime.autoFor(check.deviceId))
 readonly property var kindsInfo: rtKnown && check.deviceId !== "" && typeof connectionsRuntime.availableKinds === "function"
   ? (connectionsRuntime.statuses, connectionsRuntime.availableKinds(check.deviceId)) : ({})
 function chipFor(kind, label) {
  var st = rtKnown ? ((connectionsRuntime.statuses[check.deviceId] || {})[kind] || {}) : ({})
  var info = root.kindsInfo[kind] || {}
  var available = info.available !== undefined ? info.available === true : st.state === "available"
  var level = st.state === "available" ? "ok" : (st.state === "unavailable" ? "bad" : "off")
  if (!available) level = "off"
  return {key: kind, label: label, level: level, available: available,
          reason: info.reason || (st.label ? label + ": " + st.label : label + ": зараз недоступно"),
          obj: "pathChip_" + kind, hint: st.label ? label + " · " + st.label : ""}
 }
 readonly property var chips: {
  if (!rtKnown || check.none) return []
  var out = []
  if (autoKnown) out.push({key: "auto", label: "Авто", level: root.headLevel === "ok" ? "ok" : (root.headLevel === "bad" ? "bad" : (root.headLevel === "warn" ? "warn" : "off")),
                           available: true, obj: "pathChip_auto", hint: "Станція сама вибирає найкращий шлях і перемикає без зупинки відео, коли він гіршає."})
  out.push(chipFor("cloud", "WireGuard"), chipFor("local", "Локальна"), chipFor("static", "Адреса станції"), chipFor("starlink", "IPv6"))
  return out
 }
 function choosePath(key) {
  if (key === "auto") { connectionsRuntime.setAuto(check.deviceId, true); return }
  if (root.autoKnown) connectionsRuntime.setAuto(check.deviceId, false)
  connectionsRuntime.select(check.deviceId, key)
 }

 // --- the signal path -----------------------------------------------------------------------------------------------
 readonly property var chain: check.links.filter(function(l) { return !l.hidden && l.key !== "drone" })
 function segmentName(key) {
  var p = root.pathName
  if (key === "camera") return "Камера → " + p
  if (key === "channel") return p + (check.lan ? " → ПК" : " → інтернет")
  if (key === "internet") return "Інтернет → ПК"
  return "ПК → екран"
 }
 // ONE short value per row (the whole reason is its hover hint and the verdict).
 function boxWord(l) {
  if (check.none || l.level === "off") return "—"
  if (l.level === "unknown") return "невідомо"
  var lat = check.link.state === "available" && check.known(check.link.latencyMs) ? check.link.latencyMs + " мс" : ""
  if (l.key === "camera") return l.level === "bad" ? "немає відео" : (l.level === "warn" ? "чекаю відео" : "відео є")
  if (l.key === "channel") {
   if (l.level === "bad") return "обрив"
   if (l.level === "warn") {
    var sh = check.dishStatus.alertsShort || []
    return (check.dishWarning !== "" ? (sh.length ? String(sh[0]).split(",")[0] : "перешкода") : "гірше") + (lat !== "" ? " · " + lat : "")
   }
   return lat !== "" ? lat : "працює"
  }
  if (l.key === "internet") return l.level === "bad" ? "немає" : (l.level === "warn" ? "повільний" : (check.dnsBest >= 0 ? check.dnsBest + " мс" : "є"))
  if (l.level === "bad") return "збій"
  if (l.level === "warn") return "повільний"
  if (check.split.pc !== undefined) return check.split.pc + " мс"
  var r = check.pc.reaching
  return r ? (r.wifi ? "Wi-Fi" : "дротовий") : "працює"
 }

 // --- this flight's events, newest first: outages, the station's own fixes, the path switches ------------------------
 readonly property var events: {
  var out = []
  for (var i = 0; i < root.outageList.length; i++) {
   var o = root.outageList[i]
   var why = o.cause ? String(o.cause).split(" · ")[0] : "відео не надходило"
   out.push({time: String(o.time).slice(0, 5), text: "обрив " + o.seconds + " с · " + root.lowerFirst(why), obj: "connectionOutageRow", at: String(o.time)})
  }
  for (i = 0; i < root.fixes.length; i++)
   out.push({time: String(root.fixes[i].time).slice(0, 5), text: "виправлено: " + root.fixes[i].text, obj: "connectionFix", at: String(root.fixes[i].time)})
  var pe = rtKnown && connectionsRuntime.pathEvents ? connectionsRuntime.pathEvents : []
  for (i = 0; i < pe.length; i++) out.push({time: String(pe[i].time).slice(0, 5), text: pe[i].text, obj: "connectionPathEvent", at: String(pe[i].time)})
  out.sort(function(a, b) { return a.at < b.at ? 1 : (a.at > b.at ? -1 : 0) })
  return out
 }

 // --- the report («Скопіювати звіт») ------------------------------------------------------------------------------
 function reportText() {
  var lines = ["Зв’язок · " + root.verdictText + (root.verdictLine ? " — " + root.verdictLine : ""),
               "Затримка " + (root.delayNow >= 0 ? root.delayNow + " мс" : "—") + " · втрати " + root.num(root.lossNow, 1) + " % · обривів " + root.outageCount
               + " · швидкість " + (root.kbpsNow >= 0 ? root.num(root.kbpsNow / 1000, 1) + " Мбіт/с" : "—") + " · тремтіння " + root.num(root.jitterNow) + " мс"]
  for (var i = 0; i < root.chain.length; i++) {
   var l = root.chain[i]
   lines.push(root.segmentName(l.key) + ": " + root.boxWord(l) + (l.reason ? " (" + l.reason + ")" : ""))
   var nums = check.numbersFor(l.key)
   for (var j = 0; j < nums.length; j++) lines.push("  " + (nums[j].k ? nums[j].k + ": " : "") + nums[j].v)
  }
  var diag = root.diagRows
  for (i = 0; i < diag.length; i++) lines.push((diag[i].k ? diag[i].k + ": " : "") + diag[i].v)
  for (i = 0; i < root.events.length; i++) lines.push(root.events[i].time + " " + root.events[i].text)
  return lines.join("\n")
 }
 TextEdit { id: clip; visible: false }
 function copyReport() { clip.text = root.reportText(); clip.selectAll(); clip.copy(); copied.restart() }
 Timer { id: copied; interval: 2500 }

 // «Для діагностики» in the mockup's order: the PC's network, its other networks, DNS, the video port, frames, FEC.
 readonly property var diagRows: {
  var out = [{k: "Мережа ПК", v: check.pc.text || "перевіряю…"}]
  if (check.pc.detail) out.push({k: "Інші мережі ПК", v: check.pc.detail})
  var dns = check.dns
  if (dns.length) {
   var names = [], times = []
   for (var i = 0; i < dns.length; i++) { names.push(dns[i].name); times.push(check.known(dns[i].ms) ? String(dns[i].ms) : "—") }
   out.push({k: "DNS " + names.join(" / "), v: times.join(" / ") + " мс"})
  } else out.push({k: "DNS", v: "перевіряю…"})
  var fw = typeof videoFirewall !== "undefined" && videoFirewall !== null ? videoFirewall.state : ""
  out.push({k: "Порт відео UDP", v: check.udpBlocked ? "закритий · брандмауер Windows блокує" : (fw === "ok" ? "відкритий · брандмауер ок" : (root.transport === "tcp" ? "не проходить · відео по TCP" : "—")),
            level: check.udpBlocked ? "bad" : ""})
  var lm = typeof linkMonitor !== "undefined" && linkMonitor !== null ? linkMonitor : null
  var got = lm && lm.framesReceived !== undefined ? Number(lm.framesReceived) : -1
  out.push({k: "Кадрів отримано / битих", v: got >= 0 ? got.toLocaleString(Qt.locale("uk_UA"), "f", 0) + " / " + Number(check.doctor.hiddenFrames || 0) : "—"})
  var fec = check.fecStatus.text || ""
  var rec = /відновлено (\d+)/.exec(fec)
  out.push({k: "FEC відновив", v: rec ? rec[1] + " пак." : (fec !== "" ? fec.replace(/^Авто · /, "") : "—")})
  if (check.actions.length) out.push({k: "Станція", v: check.actions.join(" · ")})
  for (i = 1; i < root.advice.length; i++) out.push({k: "Порада", v: root.advice[i]})
  return out
 }

 // The title and × stand still; only the content under them scrolls (owner 2.1.14).
 WindowHeader {
  id: header
  objectName: "connectionHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  icon: "antenna-bars-5"
  title: "Зв’язок"
  titleName: "connectionTitle"
  subtitle: flightClock.text
  closeName: "closeConnection"
  pad: 12
  onCloseRequested: root.closeRequested()
 }
 // «політ 12:40»: how long this flight goes, ticking only while the window is open.
 QtObject {
  id: flightClock
  property real now: Date.now()
  readonly property real started: typeof blackBox !== "undefined" && blackBox !== null && blackBox.startedMs ? blackBox.startedMs : 0
  readonly property string text: {
   if (started <= 0) return root.linkLabel
   var s = Math.max(0, Math.floor((now - started) / 1000))
   return "політ " + Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2)
  }
 }
 Timer { interval: 1000; repeat: true; running: root.visible && flightClock.started > 0; onTriggered: flightClock.now = Date.now() }

 ScrollView {
  id: scroll
  objectName: "connectionScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 8
  contentWidth: width - theme.scrollGutter
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
  // Stays while something is below the fold, as in the camera's ⚙.
  ScrollBar.vertical.policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
  ColumnLayout {
   id: content
   width: scroll.width - theme.scrollGutter // scroll.width, never availableWidth: the bar showing must not change the width (a wrap → height → bar loop hung 2.1.26)
   spacing: 8
   // The verdict: can I fly, why, what the station does; the advice's own action right in it.
   VerdictCard {
    id: verdict
    objectName: "connectionHeadline"
    level: root.headLevel
    title: root.verdictText
    text: root.verdictLine
    titleName: "connectionVerdict"
    textName: "connectionVerdictLine"
    Repeater {
     model: root.advice.slice(0, 1).filter(function() { return !check.setup })
     PlainText { objectName: "connectionAdviceLine"; text: root.shortAdvice(modelData); color: verdict.tone; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
    }
    PlainText {
     objectName: "connectionAdminNotice"
     visible: root.fixKnown && linkAutoFix.notice !== ""
     text: root.fixKnown ? linkAutoFix.notice : ""
     color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    // Another area's problem (#657): one small link, never the verdict or its colour.
    PlainText {
     objectName: "connectionOtherArea"
     visible: !!check.otherArea.text
     text: (check.otherArea.text || "") + " → Обладнання ›"
     color: theme.winAccentText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
     TapHandler { onTapped: root.openHardware() }
     HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
    Flow {
     Layout.fillWidth: true
     spacing: 6
     visible: !check.setup && (root.adviceAuto || !root.inFlight)
     WindowButton { objectName: "connectionAdviceAuto"; visible: root.adviceAuto; primary: true; text: "Увімкнути «Авто»"; onClicked: videoPresets.chooseFor(0, "1") }
     // «Перед польотом» only on the ground (#657).
     WindowButton { objectName: "connectionPreflight"; visible: !root.inFlight; text: "Перед польотом: що перевірити ›"; onClicked: root.openPreflight() }
    }
   }
   // Why the bar is red: what the silent check at «Почати політ» found.
   VerdictCard {
    objectName: "connectionPreflightCard"
    readonly property string firstLine: root.preflightLink.length ? root.preflightLink[0].label + ": " + root.preflightLink[0].text : ""
    visible: root.preflightLink.length > 0 && !check.setup
    level: "bad"
    title: "Чому червоне: перевірка зв’язку перед польотом"
    text: "Станція перевіряє зв’язок знову й знову (тест триває 20 с); щойно перевірка пройде, червоне зникне само."
      + (typeof armBlock !== "undefined" && armBlock !== null && armBlock.reason !== "" ? " Доти ARM заборонено." : "")
    Repeater {
     model: root.preflightLink
     PlainText { objectName: "connectionPreflightLine"; text: modelData.label + ": " + modelData.text + (modelData.detail ? " — " + modelData.detail : ""); color: theme.winBadText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
    }
   }
   // The video path: Авто or one way by hand; a dimmed chip says on hover why it cannot be used now.
   ChipSwitcher {
    objectName: "connectionPaths"
    visible: root.chips.length > 0
    items: root.chips
    current: root.autoOn ? "auto" : check.kind
    onChosen: function(key) { root.choosePath(key) }
   }
   // Six numbers.
   MetricTiles {
    objectName: "connectionTiles"
    cols: 3
    items: [
     {obj: "tileDelay", label: "Затримка", value: root.delayNow >= 0 ? String(root.delayNow) : "—", unit: "мс",
      level: root.delayNow < 0 ? "" : (root.delayNow > 250 ? "bad" : (root.delayNow > 100 ? "warn" : "ok")),
      hint: "Затримка відео по мережі, в один бік. Камера, цей ПК і монітор сюди не входять («Цей ПК» — у подробицях нижче)."},
     {obj: "tileLoss", label: "Втрати", value: root.num(root.lossNow, 1), unit: "%",
      level: root.lossNow < 0 ? "" : (root.lossNow >= 10 ? "bad" : (root.lossNow >= 1.5 ? "warn" : "ok"))},
     {obj: "tileOutages", label: "Обриви", value: String(root.outageCount), unit: "за політ",
      level: !root.known ? "" : (root.outageCount === 0 ? "ok" : (root.outageCount >= 3 ? "bad" : "warn"))},
     {obj: "tileSpeed", label: "Швидкість", value: root.kbpsNow >= 0 ? root.num((root.kbpsNow + root.secondKbps) / 1000, 1) : "—", unit: "Мбіт/с",
      hint: root.secondKbps > 0 && root.kbpsNow >= 0
            ? "Скільки зараз приходить від камери, обидва потоки разом: відео " + root.num(root.kbpsNow / 1000, 1) + " + друге (USB) " + root.num(root.secondKbps / 1000, 1) + " Мбіт/с."
            : "Скільки відео зараз приходить від камери."},
     {obj: "tileJitter", label: "Тремтіння", value: root.num(root.jitterNow), unit: "мс",
      level: root.jitterNow < 0 ? "" : (root.jitterNow >= 60 ? "bad" : (root.jitterNow >= 30 ? "warn" : "ok")),
      hint: "Наскільки нерівно приходять пакети відео; станція згладжує до 30 мс."},
     {obj: "tileMargin", label: "Запас", value: "—", unit: "",
      hint: "Скільки разів канал пропустив би більше за нинішнє відео. Станція ще не вміє це міряти."}]
   }
   UnifiedChart {
    objectName: "latencyChart"
    visible: !check.setup
    title: "Затримка"
    unit: "мс"
    values: root.hist.delay || []
    values2: root.hist.delay2 || []  // camera 2's own line, blue (owner 2026-12-16)
    lost: root.hist.lost || []
    capacity: root.hist.span && root.hist.step ? root.hist.span / root.hist.step : 180
    threshold: 100
    low: 0
   }
   UnifiedChart {
    objectName: "lossChart"
    visible: !check.setup
    title: "Втрати"
    unit: "%"
    decimals: 1
    values: root.hist.loss || []
    values2: root.hist.loss2 || []
    lost: root.hist.lost || []
    capacity: root.hist.span && root.hist.step ? root.hist.span / root.hist.step : 180
    threshold: 1.5
    low: 0
   }
   // What comes from each camera (owner 2026-12-16: camera 2's own line on the bitrate chart too), Mbit/s.
   UnifiedChart {
    objectName: "bitrateChart"
    visible: !check.setup
    title: "Швидкість"
    unit: "Мбіт/с"
    decimals: 1
    values: (root.hist.kbps || []).map(function(v) { return v === null || v === undefined ? null : v / 1000 })
    values2: (root.hist.kbps2 || []).map(function(v) { return v === null || v === undefined ? null : v / 1000 })
    lost: root.hist.lost || []
    capacity: root.hist.span && root.hist.step ? root.hist.span / root.hist.step : 180
    low: 0
   }
   // The signal path: one row per link, a click unfolds its numbers and the buttons that need the pilot.
   FoldSection {
    objectName: "connectionChain"
    framed: true
    title: "Шлях сигналу"
    heading: true
    foldable: false
    showTitle: root.expanded
    bodySpacing: 0
    Repeater {
     model: root.chain
     ListRow {
      required property var modelData
      required property int index
      objectName: "chainLink_" + modelData.key
      readonly property string level: modelData.level
      readonly property string reason: modelData.value
      readonly property color dot: check.color(modelData.level, theme)
      readonly property bool open: root.openKey === modelData.key
      leadLevel: modelData.level === "unknown" ? "off" : modelData.level
      name: root.segmentName(modelData.key)
      value: root.boxWord(modelData)
      topLine: index > 0
      expanded: open
      selfToggle: false
      showChevron: open
      onToggled: root.openKey = open ? "" : modelData.key
      hint: (modelData.level === "ok" || modelData.level === "off" || !modelData.reason ? "" : check.cap(modelData.reason) + ". ") + check.hintFor(modelData.key)
      KeyValueGrid {
       objectName: "connectionNumbers"
       rowName: "connectionNumber"
       rows: open ? (modelData.key === "camera" ? check.numbersFor("drone").concat(check.numbersFor("camera")) : check.numbersFor(modelData.key)) : []
      }
      Flow {
       Layout.fillWidth: true
       spacing: 6
       visible: children.length > 0
       WindowButton {
        objectName: "connectionAllowUdp"
        visible: modelData.key === "channel" && (root.transport === "tcp" || check.udpBlocked) && typeof videoFirewall !== "undefined" && videoFirewall !== null && videoFirewall.needed
        primary: true; text: "Дозволити UDP"
        hint: "Станція сама дозволить відео по UDP у брандмауері Windows. Windows один раз спитає дозвіл — натисніть «Так»."
        onClicked: videoFirewall.allow()
       }
       WindowButton { objectName: "connectionUdpGuide"; visible: modelData.key === "channel" && root.transport === "tcp"; text: "Як увімкнути UDP ›"; onClicked: root.openUdpGuide() }
       WindowButton {
        objectName: "connectionOpenStarlink"
        visible: modelData.key === "channel" && typeof starlinkDish !== "undefined" && starlinkDish !== null && starlinkDish.available
        text: "Антена Starlink ›"; hint: "Відкрити вікно Starlink: усі дані антени й мапа неба."
        onClicked: root.openStarlink()
       }
       WindowButton {
        objectName: "connectionMeasureDelay"
        visible: modelData.key === "pc"
        text: "Виміряти точно ›"
        hint: "Від об’єктива до екрана, разом з монітором: станція блимає квадратом, ви наводите на нього камеру, пів хвилини. Без цього станція показує оцінку."
        onClicked: root.measureDelay()
       }
      }
     }
    }
   }
   // This flight's events.
   FoldSection {
    objectName: "connectionOutages"
    framed: true
    visible: root.events.length > 0 && !check.setup
    title: "Події за політ"
    heading: true
    foldable: false
    showTitle: root.expanded
    EventsList { objectName: "connectionEvents"; moreName: "connectionOutagesMore"; rows: root.events; limit: root.expanded ? 8 : 3 }
   }
   // Everything else, folded.
   FoldSection {
    id: diag
    objectName: "connectionCharts"
    framed: true
    title: "Для діагностики"
    headerName: "connectionMoreCharts"
    heading: root.expanded
    KeyValueGrid { objectName: "connectionDiag"; rowName: "diagNetRow"; boxed: true; rows: root.diagRows }
    Flow {
     Layout.fillWidth: true
     spacing: 6
     WindowButton { objectName: "connectionStreamCharts"; text: "Графіки потоків ›"; onClicked: root.openCharts() }
     WindowButton { objectName: "connectionMeasure"; text: "Виміряти точно"; onClicked: root.measureDelay() }
     WindowButton { objectName: "connectionCopyReport"; text: copied.running ? "Скопійовано ✓" : "Скопіювати звіт"; onClicked: root.copyReport() }
    }
   }
  }
 }
}
