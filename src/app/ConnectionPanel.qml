import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Зв’язок»: the last minute of the link on one time scale — delay, frames, losses, unevenness,
// bitrate, the delay to the screen and, over Starlink, the dish. Above: the link in short words.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openStarlink()
 signal measureDelay()
 signal openUdpGuide()
 // Everything about the network and the link lives here (owner, 2026-12-02): the channel, the
 // internet on this PC, ZeroTier, the dish in short, the charts and the PC network in detail.
 // In the simulation: the simulated camera (its id is "") and its simulated link.
 readonly property bool sim: typeof setupSim !== "undefined" && setupSim !== null && setupSim.active
 readonly property string deviceId: !sim && typeof devicesModel !== "undefined" && devicesModel ? devicesModel.activeId : ""
 readonly property string kind: typeof connectionsRuntime !== "undefined" && connectionsRuntime ? (connectionsRuntime.selected[deviceId] || "") : ""
 readonly property var link: typeof connectionsRuntime !== "undefined" && connectionsRuntime ? ((connectionsRuntime.statuses[deviceId] || {})[kind] || ({})) : ({})
 readonly property var doctor: typeof linkDoctor !== "undefined" && linkDoctor ? (linkDoctor.details || ({})) : ({})
 // R2 ideas 1 and 8 (owner, 2026-12-04): the delay in two parts and short advice, from the station itself.
 readonly property var split: typeof linkDoctor !== "undefined" && linkDoctor ? (linkDoctor.delaySplit || ({})) : ({})
 readonly property var advice: typeof linkDoctor !== "undefined" && linkDoctor ? (linkDoctor.advice || []) : []
 readonly property bool dishKnown: typeof starlinkDish !== "undefined" && starlinkDish !== null
 readonly property bool pcKnown: typeof pcNetwork !== "undefined" && pcNetwork !== null
 Component.onCompleted: if (pcKnown) pcNetwork.setActive(true)
 Component.onDestruction: if (pcKnown) pcNetwork.setActive(false)
 function stateColor(state) { return state === "available" ? theme.ok : (state === "unavailable" ? theme.bad : theme.warn) }
 function streamText() {
  var d = root.doctor
  if (!d.hasStream) return ""
  return "втрачено " + String(d.lossPct).replace(".", ",") + "% пакетів · нерівність " + Math.round(d.jitterMs) + " мс · " + (d.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" + (d.smoothingMs ? " · згладжування " + d.smoothingMs + " мс" : "") + (d.hiddenFrames ? " · сховано битих кадрів " + d.hiddenFrames + " (пауза " + Math.round(d.frozenMs) + " мс)" : "")
 }
 property var history: ({})
 property string linkLabel: ""
 property int outages: 0
 property string lastCause: ""
 property var outageList: []  // this flight's outages: {time, seconds, side, cause}
 property bool starlink: false
 // How the main video comes: "udp", "tcp" (the spare way when UDP does not get through) or "" (owner, 2026-12-04).
 property string transport: ""

 function last(name) { var v = root.history[name] || []; return v.length ? v[v.length - 1] : null }
 function num(v, digits) { return v === null || v === undefined || v < 0 ? "—" : Number(v).toFixed(digits || 0).replace(".", ",") }

 // One chart: lines of the last 60 s, scaled to their own highest value.
 component Chart: ColumnLayout {
  id: chart
  property string title: ""
  property string current: ""
  property var series: []   // [{values, color}]
  property real floor: 1
  Layout.fillWidth: true
  spacing: 2
  RowLayout {
   Layout.fillWidth: true
   Text { text: chart.title; color: theme.textDim; font.pixelSize: 12; Layout.fillWidth: true }
   Text { text: chart.current; color: theme.text; font.pixelSize: 13; font.bold: true; font.family: theme.mono }
  }
  Canvas {
   id: canvas
   Layout.fillWidth: true
   Layout.preferredHeight: 54
   property var data: chart.series
   onDataChanged: requestPaint()
   onWidthChanged: requestPaint()
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    ctx.fillStyle = theme.surface2; ctx.fillRect(0, 0, width, height)
    var top = chart.floor
    for (var s = 0; s < data.length; s++) for (var i = 0; i < (data[s].values || []).length; i++) { var v = data[s].values[i]; if (v !== null && v >= 0) top = Math.max(top, v) }
    var step = width / 59
    for (s = 0; s < data.length; s++) {
     var vals = data[s].values || [], start = 60 - vals.length
     ctx.strokeStyle = data[s].color; ctx.lineWidth = 2; ctx.beginPath()
     var pen = false
     for (i = 0; i < vals.length; i++) {
      v = vals[i]
      var x = (start + i) * step
      if (v === null || v === undefined || v < 0) { pen = false; continue }
      var y = height - 3 - (height - 6) * v / top
      if (pen) ctx.lineTo(x, y); else ctx.moveTo(x, y)
      pen = true
     }
     ctx.stroke()
    }
   }
  }
 }

 ScrollView {
  id: scroll
  anchors.fill: parent
  contentWidth: availableWidth
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
  ColumnLayout {
   width: scroll.availableWidth - theme.scrollGutter
   spacing: 10
   RowLayout {
    Layout.fillWidth: true
    Text { text: "Зв’язок"; color: theme.text; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
    Button { objectName: "closeConnection"; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
   }
   Text {
    objectName: "connectionSummary"
    readonly property var lastOne: root.outageList.length ? root.outageList[root.outageList.length - 1] : null
    text: (root.linkLabel || "Тип зв’язку не вибрано") + " · обривів за політ: " + Math.max(root.outages, root.outageList.length)
      + (lastOne ? "" : (root.lastCause ? " · останній: " + root.lastCause : ""))  // the list below names each one
    color: theme.text; font.pixelSize: 14; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   // Every outage of this flight: when, how long, on which side and why (newest first).
   ColumnLayout {
    objectName: "connectionOutages"
    visible: root.outageList.length > 0
    Layout.fillWidth: true
    spacing: 2
    Repeater {
     model: Math.min(8, root.outageList.length)
     RowLayout {
      readonly property var o: root.outageList[root.outageList.length - 1 - index]
      Layout.fillWidth: true
      spacing: 8
      Text { text: o.time; color: theme.textDim; font.pixelSize: 12; font.features: { "tnum": 1 } }
      Text { text: o.seconds + " с"; color: theme.text; font.pixelSize: 12; Layout.preferredWidth: 40 }
      Text { text: o.side; color: o.side === "не визначено" ? theme.textDim : theme.warn; font.pixelSize: 12; font.bold: true; Layout.preferredWidth: 110 }
      Text { text: o.cause; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
    }
   }
   // What to do about what the station sees («втрати на боці дрона → знизьте пресет»).
   Rectangle {
    objectName: "connectionAdvice"
    visible: root.advice.length > 0
    Layout.fillWidth: true
    implicitHeight: adviceCol.implicitHeight + 16
    radius: 8; color: theme.surface2; border.color: theme.warn
    ColumnLayout {
     id: adviceCol
     anchors.fill: parent; anchors.margins: 8; spacing: 4
     Text { text: "Порада"; color: theme.warn; font.pixelSize: 12; font.bold: true }
     Repeater {
      model: root.advice
      Text { objectName: "connectionAdviceLine"; text: modelData; color: theme.text; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
    }
   }
   ColumnLayout {
   Layout.fillWidth: true
   spacing: 6
   CompactLine {
    objectName: "connectionChannel"
    // A camera pushing to a static IP is not pinged: the video arriving is its answer.
    readonly property bool pushing: root.kind === "static" && root.doctor.hasStream === true && !(typeof linkMonitor !== "undefined" && linkMonitor && linkMonitor.lost)
    title: "Канал"
    value: pushing ? "камера надсилає відео" : (root.link.state === "available" && root.link.latencyMs !== null && root.link.latencyMs !== undefined ? "затримка " + root.link.label : (root.link.label || "немає даних"))
    detail: root.streamText()
    dot: pushing ? theme.ok : root.stateColor(root.link.state)
   }
   // The whole delay, lens to screen (owner, 2026-12-03): measured on request with a flashing square.
   CompactLine {
    objectName: "connectionTransport"
    visible: root.transport !== ""
    title: "Спосіб відео"
    value: root.transport === "tcp" ? "TCP (запасний) · UDP не проходить" : "UDP"
    detail: root.transport === "tcp"
     ? "Відео має йти по UDP: так втрачений пакет не затримує наступні кадри. Зараз UDP від камери не доходить, і станція показує відео по TCP — затримка більша. Причина зазвичай у роутері, брандмауері або мережі провайдера. Що зробити: підключіться «Через ZeroTier» або в тій самій локальній мережі; дозвольте програмі станції вхідний UDP у брандмауері Windows (кнопка «Дозволити UDP», якщо вона є). Станція раз на 30 секунд сама перевіряє UDP і, щойно він проходить, повертає відео на нього без перерви."
     : "Відео йде по UDP: без очікування втрачених пакетів, найменша затримка."
    dot: root.transport === "tcp" ? theme.warn : theme.ok
    Button {
     objectName: "connectionAllowUdp"
     visible: root.transport === "tcp" && typeof videoFirewall !== "undefined" && videoFirewall !== null && videoFirewall.needed
     height: 28; font.pixelSize: 12; text: "Дозволити UDP"
     onClicked: videoFirewall.allow()
     HoverHint { text: "Станція сама дозволить відео по UDP у брандмауері Windows. Windows один раз спитає дозвіл — натисніть «Так»." }
    }
    Button {
     objectName: "connectionUdpGuide"
     visible: root.transport === "tcp"
     height: 28; font.pixelSize: 12; flat: true; text: "Як увімкнути UDP ›"
     onClicked: root.openUdpGuide()
     HoverHint { text: "Відкрити інструкцію «Відео по UDP»: що перевірити й що зробити." }
    }
   }
   CompactLine {
    objectName: "connectionVideoDelay"
    readonly property bool known: typeof videoDelay !== "undefined" && videoDelay !== null
    readonly property bool parts: root.split.total !== undefined
    readonly property int total: parts ? root.split.total : (known ? videoDelay.resultMs : 0)
    title: "Затримка відео"
    value: parts ? (root.split.measured ? "" : "≈ ") + root.split.total + " мс: канал " + root.split.channel + " · цей ПК" + (root.split.measured ? " і камера " : " ") + root.split.pc
      : (!known ? "—" : (videoDelay.resultMs > 0 ? videoDelay.resultMs + " мс · виміряно о " + videoDelay.resultAt : "не виміряно"))
    detail: (parts ? root.split.words + " " : "") + "Канал — дорога від камери до ПК; цей ПК — згладжування, розшифрування й показ. "
      + (known && videoDelay.resultMs > 0 ? "Виміряно о " + videoDelay.resultAt + "."
        : (root.split.pcTimed ? "Частку цього ПК станція виміряла сама, без монітора; «Виміряти» — повністю, разом з монітором: станція блимає квадратом, ви наводите на нього камеру, пів хвилини."
          : "Оцінка; «Виміряти» — точно, від об’єктива до екрана: станція блимає квадратом, ви наводите на нього камеру, пів хвилини."))
    dot: total <= 0 ? theme.textDim : (total <= 150 ? theme.ok : (total <= 300 ? theme.warn : theme.bad))
    Button { objectName: "connectionMeasureDelay"; text: "Виміряти"; flat: true; font.pixelSize: 12; onClicked: root.measureDelay() }
   }
   CompactLine {
    objectName: "connectionInternet"
    visible: root.kind !== "" && root.kind !== "local"
    title: "Інтернет ПК"
    value: root.doctor.internet === true ? "є" : (root.doctor.internet === false ? "немає · перевірте роутер або провайдера" : "перевіряю…")
    dot: root.doctor.internet === true ? theme.ok : (root.doctor.internet === false ? theme.bad : theme.warn)
   }
   // The PC network (owner, 2026-12-04: no «Мережа ПК детально»): one line, «Виправити» only when the
   // station has a fix that can help. Read in the background (owner, 2.0.43 tests: it had no data and the
   // old «Виправити» stalled the video); the file for the developer is the last line here.
   CompactLine {
    id: pcLine
    objectName: "connectionNetwork"
    readonly property var pc: root.pcKnown ? pcNetwork.state : ({})
    title: "Мережа ПК"
    value: pc.text || "перевіряю…"
    detail: pc.detail || ""
    dot: pc.state === "ready" ? theme.ok : (pc.state === "problem" ? theme.bad : (pc.state === "attention" ? theme.warn : theme.textDim))
    Button {
     objectName: "connectionNetworkFix"
     // By id: the button sits in the line's button row, which has no `pc` (it was always shown).
     visible: pcLine.pc.fix === true
     text: "Знайти камеру"; flat: true; font.pixelSize: 12
     onClicked: pcNetwork.fix()
     HoverHint { text: "Станція ще раз пошукає камеру в мережах цього ПК (у фоні, відео не зупиняється)." }
    }
   }
   // «IPv6» (owner, 2026-12-05 «включи»): only shows whether the provider gives IPv6 and a direct path works:
   // the first step towards our own link without ZeroTier. Looked at when the window opens and every 30 s.
   CompactLine {
    id: ipv6Line
    objectName: "connectionIpv6"
    readonly property bool known: typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null
    readonly property var r: known && root.deviceId !== "" ? (connectionsRuntime.ipv6[root.deviceId] || ({})) : ({})
    visible: root.deviceId !== ""
    title: "IPv6"
    value: r.text || "перевіряю…"
    detail: "Лише показ, нічого не змінює. IPv6 дає провайдер (Starlink дає завжди, мобільні оператори — не всі). З ним відео в майбутньому зможе йти з камери на станцію напряму, без ZeroTier, з меншою затримкою. «Прямий шлях закритий» — IPv6 є, але роутер або оператор не пускає з’єднання."
    dot: r.state === "ready" ? theme.ok : (r.state === "attention" ? theme.warn : theme.textDim)
    Timer {
     interval: 30000; repeat: true; triggeredOnStart: true
     running: ipv6Line.known && ipv6Line.visible && root.visible
     onTriggered: connectionsRuntime.checkIpv6(root.deviceId)
    }
   }
   // «Захист від втрат» (owner, 2026-12-05): spare packets for the video; how many, what the losses are, what
   // they mended. Set in each video preset (Авто / Увімкнено / Вимкнено).
   CompactLine {
    objectName: "connectionFec"
    readonly property var st: typeof videoFec !== "undefined" && videoFec !== null ? videoFec.status : ({})
    visible: root.deviceId !== ""
    title: "Захист від втрат"
    value: st.text || "чекаю відео"
    detail: "Камера після кожного кадру додає запасні пакети, і станція відновлює з них загублені пакети до показу, тому картинка не сиплеться. Загальний бітрейт не росте: на запас іде частина бітрейту пресета. Довгі обриви запас не рятує: тоді станція одразу просить у камери повний кадр. Перемикач — у кожному пресеті відео."
    dot: st.state === "ready" || st.state === "ok" ? theme.ok : (st.state === "attention" ? theme.warn : theme.textDim)
   }
   CompactLine {
    objectName: "connectionZeroTier"
    visible: root.kind === "cloud"
    title: "ZeroTier"
    value: connectionsRuntime.zerotierText || "немає даних"
    dot: connectionsRuntime.zerotierState === "ok" ? theme.ok : theme.bad
   }
   CompactLine {
    objectName: "connectionStarlink"
    visible: root.dishKnown && (root.starlink || starlinkDish.available)
    title: "Starlink"
    value: root.dishKnown && starlinkDish.available ? starlinkDish.status.stateText + " · " + starlinkDish.status.latencyMs + " мс · небо закрите " + String(starlinkDish.status.obstructedPct).replace(".", ",") + "%" : (root.dishKnown ? (starlinkDish.reason || "дані ще не отримано") : "")
    dot: !root.dishKnown || !starlinkDish.available ? theme.textDim : ((starlinkDish.status.alerts || []).length || starlinkDish.status.currentlyObstructed ? theme.warn : theme.ok)
    Button { objectName: "connectionOpenStarlink"; text: "▸"; flat: true; width: 32; height: 28; padding: 0; onClicked: root.openStarlink(); HoverHint { text: "Відкрити панель Starlink: усі дані антени й карта неба." } }
   }
   // A quick check of the internet from this PC: well-known DNS servers (owner, 2026-12-02).
   CompactLine {
    id: dnsRow
    objectName: "connectionDnsPing"
    readonly property bool known: typeof dnsPing !== "undefined" && dnsPing !== null
    readonly property var results: known ? dnsPing.results : []
    title: "DNS-пінг"
    value: !known ? "недоступно" : (dnsPing.running ? "перевіряю…" : (results.length === 0 ? "натисніть «Перевірити»" : results.map(function(r) { return r.name + " " + (r.ms === null || r.ms === undefined ? "—" : r.ms) }).join(" · ") + " мс"))
    detail: known && results.length ? dnsPing.summary + " · " + dnsPing.checkedAt + " · " + results.map(function(r) { return r.name + " " + r.host + " — " + (r.ms === null || r.ms === undefined ? "не відповідає" : r.ms + " мс" + (r.answered < r.tries ? " (відповів " + r.answered + " з " + r.tries + ")" : "")) }).join(", ") : ""
    dot: !known || dnsPing.running || results.length === 0 ? theme.textDim : (dnsPing.summary.indexOf("Інтернет працює") === 0 ? theme.ok : (dnsPing.summary.indexOf("Інтернету немає") === 0 ? theme.bad : theme.warn))
    Button {
     objectName: "connectionDnsPingRun"
     height: 28; font.pixelSize: 12; flat: true
     text: typeof dnsPing !== "undefined" && dnsPing && dnsPing.running ? "…" : "Перевірити"
     enabled: typeof dnsPing !== "undefined" && dnsPing !== null && !dnsPing.running
     onClicked: dnsPing.run()
     HoverHint { text: "Станція тричі звертається до Cloudflare 1.1.1.1, Google 8.8.8.8 і Quad9 9.9.9.9 і показує найкращий час відповіді, мс. Займає кілька секунд." }
    }
   }
   // A safe fix the station knows, only when there is one. The report file for the developer is made by the
   // station itself (owner, 2026-12-05 «менше кнопок»: no «Звіт…» buttons; «Польотні логи» → «Звіти»).
   CompactLine {
    id: reportRow
    objectName: "connectionFix"
    readonly property bool known: typeof diagnosticsRuntime !== "undefined" && diagnosticsRuntime !== null
    readonly property var fix: known ? ((diagnosticsRuntime.snapshot.networkHealth || {}).remediation || null) : null
    visible: fix !== null
    title: "Виправлення"
    value: fix ? "станція може виправити: " + fix.title : ""
    dot: theme.warn
    Button {
     objectName: "connectionReportFix"
     height: 28; font.pixelSize: 12; flat: true; text: "Виправити"
     onClicked: diagnosticsRuntime.applyRemediation(reportRow.fix.action)
     HoverHint { text: "Виконати лише цю безпечну дію станції й знову перевірити стан." }
    }
   }
   }
   Text { Layout.topMargin: 6; text: "Остання хвилина, найновіше справа."; color: theme.textDim; font.pixelSize: 12 }
   Chart {
    objectName: "chartPing"
    title: "Пінг: до дрона (зелений) і до сервера групи (синій), мс"
    current: "дрон " + root.num(root.last("drone")) + " · сервер " + root.num(root.last("server"))
    floor: 150
    series: [{values: root.history.drone || [], color: theme.ok}, {values: root.history.server || [], color: theme.accent}]
   }
   Chart {
    objectName: "chartFps"
    title: "Кадри/с: основний потік (зелений), інші (синій, жовтий)"
    current: root.num(root.last("fps")) + " к/с"
    floor: 30
    series: [{values: root.history.fps || [], color: theme.ok}, {values: root.history.fps2 || [], color: theme.accent}, {values: root.history.fps3 || [], color: theme.warn}]
   }
   Chart {
    objectName: "chartLoss"
    title: "Втрати пакетів, %"
    current: root.num(root.last("loss"), 1) + "%"
    floor: 5
    series: [{values: root.history.loss || [], color: theme.bad}]
   }
   Chart {
    objectName: "chartJitter"
    title: "Нерівність доставки, мс"
    current: root.num(root.last("jitter")) + " мс"
    floor: 30
    series: [{values: root.history.jitter || [], color: theme.warn}]
   }
   Chart {
    objectName: "chartBitrate"
    title: "Бітрейт: реальний (зелений) і заданий (сірий), Мбіт/с"
    current: root.num(root.last("kbps") / 1000, 1) + " / " + root.num(root.last("setKbps") / 1000, 1)
    floor: 2000
    series: [{values: root.history.setKbps || [], color: theme.textFaint}, {values: root.history.kbps || [], color: theme.ok}]
   }
   Chart {
    objectName: "chartScreen"
    title: "Затримка від камери до екрана (оцінка), мс"
    current: root.num(root.last("screen")) + " мс"
    floor: 150
    series: [{values: root.history.screen || [], color: theme.accent}]
   }
   Chart {
    objectName: "chartStarlink"
    visible: root.starlink
    title: "Starlink: затримка антени, мс (синій) і втрати, % ×10 (червоний)"
    current: root.num(root.last("dishMs")) + " мс · " + root.num(root.last("dishDrop"), 1) + "%"
    floor: 60
    series: [{values: root.history.dishMs || [], color: theme.accent}, {values: (root.history.dishDrop || []).map(function(v) { return v === null ? null : v * 10 }), color: theme.bad}]
   }
  }
 }
}
