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
 // Everything about the network and the link lives here (owner, 2026-12-02): the channel, the
 // internet on this PC, ZeroTier, the dish in short, the charts and the PC network in detail.
 readonly property string deviceId: typeof devicesModel !== "undefined" && devicesModel ? devicesModel.activeId : ""
 readonly property string kind: typeof connectionsRuntime !== "undefined" && connectionsRuntime ? (connectionsRuntime.selected[deviceId] || "") : ""
 readonly property var link: typeof connectionsRuntime !== "undefined" && connectionsRuntime ? ((connectionsRuntime.statuses[deviceId] || {})[kind] || ({})) : ({})
 readonly property var doctor: typeof linkDoctor !== "undefined" && linkDoctor ? (linkDoctor.details || ({})) : ({})
 readonly property bool dishKnown: typeof starlinkDish !== "undefined" && starlinkDish !== null
 readonly property var netSnap: typeof diagnosticsRuntime !== "undefined" && diagnosticsRuntime ? (diagnosticsRuntime.snapshot || ({})) : ({})
 readonly property var netHealth: netSnap.networkHealth || ({})
 property bool netOpen: false
 function stateColor(state) { return state === "available" ? theme.ok : (state === "unavailable" ? theme.bad : theme.warn) }
 function streamText() {
  var d = root.doctor
  if (!d.hasStream) return ""
  return "втрачено " + String(d.lossPct).replace(".", ",") + "% пакетів · нерівність " + Math.round(d.jitterMs) + " мс · " + (d.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" + (d.smoothingMs ? " · згладжування " + d.smoothingMs + " мс" : "")
 }
 property var history: ({})
 property string linkLabel: ""
 property int outages: 0
 property string lastCause: ""
 property bool starlink: false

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
   width: scroll.availableWidth
   spacing: 10
   RowLayout {
    Layout.fillWidth: true
    Text { text: "Зв’язок"; color: theme.text; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
    Button { objectName: "closeConnection"; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
   }
   Text {
    objectName: "connectionSummary"
    text: (root.linkLabel || "Тип зв’язку не вибрано") + " · обривів за політ: " + root.outages + (root.lastCause ? " · останній: " + root.lastCause : "")
    color: theme.text; font.pixelSize: 14; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   HealthRow {
    objectName: "connectionChannel"
    // A camera pushing to a static IP is not pinged: the video arriving is its answer.
    readonly property bool pushing: root.kind === "static" && root.doctor.hasStream === true && !(typeof linkMonitor !== "undefined" && linkMonitor && linkMonitor.lost)
    title: "Канал зв’язку" + (root.linkLabel ? " · " + root.linkLabel : "")
    value: pushing ? "камера надсилає відео" : (root.link.state === "available" && root.link.latencyMs !== null && root.link.latencyMs !== undefined ? "затримка " + root.link.label : (root.link.label || "немає даних"))
    detail: root.streamText()
    dot: pushing ? theme.ok : root.stateColor(root.link.state)
   }
   HealthRow {
    objectName: "connectionInternet"
    visible: root.kind !== "" && root.kind !== "local"
    title: "Інтернет на цьому ПК"
    value: root.doctor.internet === true ? "є" : (root.doctor.internet === false ? "немає · перевірте роутер або провайдера" : "перевіряю…")
    dot: root.doctor.internet === true ? theme.ok : (root.doctor.internet === false ? theme.bad : theme.warn)
   }
   HealthRow {
    objectName: "connectionZeroTier"
    visible: root.kind === "cloud"
    title: "ZeroTier на цьому ПК"
    value: connectionsRuntime.zerotierText || "немає даних"
    dot: connectionsRuntime.zerotierState === "ok" ? theme.ok : theme.bad
   }
   HealthRow {
    objectName: "connectionStarlink"
    visible: root.dishKnown && (root.starlink || starlinkDish.available)
    title: "Антена Starlink на дроні"
    value: root.dishKnown && starlinkDish.available ? starlinkDish.status.stateText + " · " + starlinkDish.status.latencyMs + " мс · небо закрите на " + String(starlinkDish.status.obstructedPct).replace(".", ",") + "%" : (root.dishKnown ? (starlinkDish.reason || "дані ще не отримано") : "")
    dot: !root.dishKnown || !starlinkDish.available ? theme.textDim : ((starlinkDish.status.alerts || []).length || starlinkDish.status.currentlyObstructed ? theme.warn : theme.ok)
    Button { objectName: "connectionOpenStarlink"; text: "Starlink ▸"; onClicked: root.openStarlink() }
   }
   // A quick check of the internet from this PC: well-known DNS servers (owner, 2026-12-02).
   HealthRow {
    id: dnsRow
    objectName: "connectionDnsPing"
    readonly property bool known: typeof dnsPing !== "undefined" && dnsPing !== null
    readonly property var results: known ? dnsPing.results : []
    title: "Швидка перевірка інтернету · сервери DNS" + (known && dnsPing.checkedAt ? " · " + dnsPing.checkedAt : "")
    value: !known ? "недоступно" : (dnsPing.running ? "перевіряю…" : (dnsPing.summary || "натисніть «Перевірити», щоб виміряти"))
    dot: !known || dnsPing.running || results.length === 0 ? theme.textDim : (dnsPing.summary.indexOf("Інтернет працює") === 0 ? theme.ok : (dnsPing.summary.indexOf("Інтернету немає") === 0 ? theme.bad : theme.warn))
    ColumnLayout {
     width: parent.width
     spacing: 4
     Repeater {
      model: dnsRow.results
      Text {
       required property var modelData
       text: modelData.name + " " + modelData.host + " — " + (modelData.ms === null || modelData.ms === undefined ? "не відповідає" : modelData.ms + " мс" + (modelData.answered < modelData.tries ? " (відповів " + modelData.answered + " з " + modelData.tries + ")" : ""))
       color: modelData.ms === null || modelData.ms === undefined ? theme.bad : theme.text
       font.pixelSize: 13; font.family: theme.mono
      }
     }
     Button {
      objectName: "connectionDnsPingRun"
      text: typeof dnsPing !== "undefined" && dnsPing && dnsPing.running ? "Перевіряю…" : "Перевірити"
      enabled: typeof dnsPing !== "undefined" && dnsPing !== null && !dnsPing.running
      onClicked: dnsPing.run()
      HoverHint { text: "Станція тричі звертається до Cloudflare 1.1.1.1, Google 8.8.8.8 і Quad9 9.9.9.9 і показує найкращий час відповіді. Займає кілька секунд." }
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
   // The PC network in detail (was «Мережа ПК детально»): needed rarely, when something does not work.
   Button {
    objectName: "connectionNetworkToggle"
    Layout.topMargin: 6
    flat: true
    text: (root.netOpen ? "Мережа ПК детально ▾" : "Мережа ПК детально ▸") + (root.netHealth.state === "problem" || root.netHealth.state === "attention" ? " · потребує уваги" : "")
    onClicked: root.netOpen = !root.netOpen
   }
   ColumnLayout {
    objectName: "connectionNetwork"
    visible: root.netOpen
    Layout.fillWidth: true
    spacing: 6
    HealthRow {
     title: "Мережа ПК"
     value: ({ready: "готова", attention: "потребує уваги", problem: "проблема", unknown: "невідомо"})[root.netHealth.state] || "невідомо"
     detail: root.netHealth.problem || ""
     expanded: true
     dot: root.netHealth.state === "ready" ? theme.ok : (root.netHealth.state === "problem" ? theme.bad : (root.netHealth.state === "attention" ? theme.warn : theme.textDim))
    }
    RowLayout {
     visible: root.netHealth.remediation !== null && root.netHealth.remediation !== undefined
     Layout.fillWidth: true
     Text { text: root.netHealth.remediation ? "Рекомендована дія: " + root.netHealth.remediation.title : ""; color: theme.ok; wrapMode: Text.Wrap; Layout.fillWidth: true }
     Button { objectName: "connectionNetworkFix"; text: "Виправити"; onClicked: diagnosticsRuntime.applyRemediation(root.netHealth.remediation.action); HoverHint { text: "Виконати лише запропоновану безпечну дію та повторно оцінити стан." } }
    }
    Text {
     text: "Остання дія станції: " + (root.netSnap.lastRemediation && root.netSnap.lastRemediation.action ? (root.netSnap.lastRemediation.title || "безпечна дія станції") + " · " + (root.netSnap.lastRemediation.ok ? "виконано" : "не виконано") : "немає")
     color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    RowLayout {
     Layout.fillWidth: true
     Button { objectName: "connectionExport"; text: "Зберегти діагностику у файл"; onClicked: exportPath.text = diagnosticsRuntime.export(); HoverHint { text: "Зберегти очищений від секретів діагностичний пакет для підтримки." } }
     Text { id: exportPath; Layout.fillWidth: true; color: theme.ok; elide: Text.ElideMiddle }
    }
   }
  }
 }
}
