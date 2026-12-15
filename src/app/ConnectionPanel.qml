import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Зв’язок» as a chain (owner, 2026-12-05, option «В»): Дрон → Камера → канал → Інтернет → ПК, each link
// green / amber / red / grey with its reason; under it what the station is doing about it; a click on a link
// unfolds its numbers. No buttons for what the station does by itself (the delay estimate, the DNS ping every
// 30 s, refreshing the network): only what needs the pilot stays («Дозволити UDP», «Виміряти точно»).
// On top: the main thing in one line; below the chain: the last minute in one strip, the outages folded in one line.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openStarlink()
 signal measureDelay()
 signal openUdpGuide()
 readonly property var advice: typeof linkDoctor !== "undefined" && linkDoctor ? (linkDoctor.advice || []) : []
 property var history: ({})
 property string linkLabel: ""
 property int outages: 0
 property string lastCause: ""
 property var outageList: []  // this flight's outages: {time, seconds, side, cause}
 property bool starlink: false
 // How the main video comes: "udp", "tcp" (the spare way when UDP does not get through) or "" (owner, 2026-12-04).
 property string transport: ""
 // The link unfolded under the chain ("" = none).
 property string openKey: ""
 // The same verdicts as the flight bar's «Зв’язок» (owner, 2026-12-05).
 ConnectionCheck {
  id: check
  transport: root.transport
  video: typeof videoRuntime !== "undefined" && videoRuntime !== null ? videoRuntime.diagnostics : ({})
 }
 readonly property var chain: check.links.filter(function(l) { return !l.hidden })
 // The count and the rows come from one place (2026-12-09: «Обривів за політ: 4» over 2 rows — the bar counted every
 // flicker of the picture, the link doctor only whole outages): the doctor's list when there is one.
 readonly property int outageCount: root.outageList.length > 0 ? root.outageList.length : root.outages
 // What the silent check at «Почати політ» found on the link (preflight_check.py): the exact cause of a red bar
 // (owner 2026-12-09: the chain was green, the bar said «Краще не летіти» and nothing here said why).
 readonly property var preflightLink: typeof preflightCheck !== "undefined" && preflightCheck !== null ? (preflightCheck.problems, preflightCheck.problemsFor("link")) : []
 // The last minute in one strip (link_watch: 1 sample a second, so the graphs repaint at most once a second).
 readonly property bool watchKnown: typeof linkWatch !== "undefined" && linkWatch !== null
 readonly property var graph: watchKnown ? (linkWatch.graph || ({})) : ({})
 readonly property bool fixKnown: typeof linkAutoFix !== "undefined" && linkAutoFix !== null
 readonly property var fixes: fixKnown ? (linkAutoFix.fixes || []) : []
 property bool outagesOpen: false
 property bool moreCharts: false
 // «Обривів: 3 · останній 21:11, 4 с, камера не відповідала» (owner: «щоб не займало багато місця»).
 readonly property string outageLine: {
  if (root.outageCount <= 0) return ""
  var head = "Обривів: " + root.outageCount
  var o = root.outageList.length ? root.outageList[root.outageList.length - 1] : null
  if (!o) return head + (root.lastCause ? " · останній: " + root.lastCause : "")
  var why = o.cause ? o.cause.split(" · ")[0] : (o.side !== "не визначено" ? "бік: " + o.side : "")
  why = why.length ? why.charAt(0).toLowerCase() + why.slice(1) : ""
  return head + " · останній " + String(o.time).slice(0, 5) + ", " + o.seconds + " с" + (why ? ", " + why : "")
 }
 readonly property bool hasHistory: {
  for (var k in root.history) if ((root.history[k] || []).length) return true
  return false
 }

 // «IPv6» (owner, 2026-12-05 «включи»): looked at when the window opens and every 30 s; shown under the channel.
 Timer {
  interval: 30000; repeat: true; triggeredOnStart: true
  running: root.visible && check.deviceId !== "" && check.rtKnown
  onTriggered: connectionsRuntime.checkIpv6(check.deviceId)
 }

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

 // One value of the last minute: its name, a sparkline coloured by the chain's thresholds (lost seconds in red),
 // the current number big beside it and the time it last got worse.
 component Spark: RowLayout {
  id: spark
  property string title: ""
  property string unit: ""
  property int digits: 0
  property real scale: 1
  property var info: ({})   // {values, levels, now, level, worseAt}
  property var lost: []
  property real floor: 1
  property real warnAt: -1
  property real badAt: -1
  readonly property color tone: info.level === "bad" ? theme.bad : (info.level === "warn" ? theme.warn : (info.level === "ok" ? theme.ok : theme.accent))
  readonly property string current: info.now === null || info.now === undefined ? "—" : root.num(info.now / scale, digits) + unit
  Layout.fillWidth: true
  spacing: 8
  Text { text: spark.title; color: theme.textDim; font.pixelSize: 12; Layout.preferredWidth: 64 }
  Canvas {
   id: sparkCanvas
   Layout.fillWidth: true
   Layout.preferredHeight: 26
   property var d: spark.info
   onDChanged: requestPaint()
   onWidthChanged: requestPaint()
   onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    ctx.fillStyle = theme.surface2; ctx.fillRect(0, 0, width, height)
    var vals = (d && d.values) || [], levels = (d && d.levels) || [], lostMarks = spark.lost || []
    var top = spark.floor
    for (var i = 0; i < vals.length; i++) if (vals[i] !== null && vals[i] !== undefined) top = Math.max(top, vals[i])
    function y(v) { return height - 2 - (height - 4) * Math.min(v, top) / top }
    // The amber / red zones, faint: where the line enters them is where it got worse.
    if (spark.warnAt > 0 && spark.warnAt < top) { ctx.globalAlpha = 0.14; ctx.fillStyle = theme.warn; ctx.fillRect(0, 0, width, y(spark.warnAt)); ctx.globalAlpha = 1 }
    if (spark.badAt > 0 && spark.badAt < top) { ctx.globalAlpha = 0.16; ctx.fillStyle = theme.bad; ctx.fillRect(0, 0, width, y(spark.badAt)); ctx.globalAlpha = 1 }
    var step = width / 59, start = 60 - vals.length
    ctx.globalAlpha = 0.45; ctx.fillStyle = theme.bad
    for (i = 0; i < lostMarks.length; i++) if (lostMarks[i]) ctx.fillRect((60 - lostMarks.length + i) * step - step / 2, 0, step, height)
    ctx.globalAlpha = 1
    ctx.lineWidth = 2
    for (i = 1; i < vals.length; i++) {
     if (vals[i] === null || vals[i] === undefined || vals[i - 1] === null || vals[i - 1] === undefined) continue
     var lv = levels[i] || ""
     ctx.strokeStyle = lv === "bad" ? theme.bad : (lv === "warn" ? theme.warn : (lv === "ok" ? theme.ok : theme.accent))
     ctx.beginPath(); ctx.moveTo((start + i - 1) * step, y(vals[i - 1])); ctx.lineTo((start + i) * step, y(vals[i])); ctx.stroke()
    }
   }
  }
  ColumnLayout {
   spacing: 0
   Layout.preferredWidth: 92
   Text { objectName: "sparkNow"; text: spark.current; color: spark.tone; font.pixelSize: 17; font.bold: true; font.family: theme.mono; Layout.alignment: Qt.AlignRight }
   Text { visible: !!spark.info.worseAt; text: "гірше з " + (spark.info.worseAt || ""); color: spark.tone; font.pixelSize: 11; Layout.alignment: Qt.AlignRight }
  }
 }

 // The title and «Закрити» stand still; only the content under them scrolls (owner 2.1.14).
 RowLayout {
  id: header
  objectName: "connectionHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  Text { text: "Зв’язок"; color: theme.text; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
  Button { objectName: "closeConnection"; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
 }
 ScrollView {
  id: scroll
  objectName: "connectionScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 10
  contentWidth: availableWidth
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
  ColumnLayout {
   width: scroll.availableWidth - theme.scrollGutter
   spacing: 10
   // The main thing in one line: what is wrong + what the station does or what to do (owner 2026-12-10, point 1).
   Rectangle {
    objectName: "connectionHeadline"
    readonly property string text: check.headline.text
    readonly property string level: check.headline.level
    Layout.fillWidth: true
    implicitHeight: headCol.implicitHeight + 16
    radius: 8
    color: level === "bad" ? theme.badTint : (level === "warn" ? theme.warnTint : (level === "ok" ? theme.okTint : theme.unknownTint))
    border.color: check.color(level, theme)
    ColumnLayout {
     id: headCol
     anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
     spacing: 3
     RowLayout {
      Layout.fillWidth: true
      spacing: 8
      Rectangle { width: 12; height: 12; radius: 6; color: check.color(parent.parent.parent.level, theme); Layout.alignment: Qt.AlignTop; Layout.topMargin: 4 }
      Text { text: check.headline.text; color: theme.text; font.pixelSize: 16; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
     // What the station fixed by itself (link_autofix), the last three, newest first.
     Repeater {
      model: root.fixes.slice(-3).reverse()
      Text { objectName: "connectionFix"; text: "✓ виправлено о " + String(modelData.time).slice(0, 5) + ": " + modelData.text; color: theme.ok; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
     Text {
      objectName: "connectionAdminNotice"
      visible: root.fixKnown && linkAutoFix.notice !== ""
      text: root.fixKnown ? linkAutoFix.notice : ""
      color: theme.warn; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
    }
   }
   // The chain: one box per link, an arrow between them; the broken one names its reason.
   RowLayout {
    objectName: "connectionChain"
    Layout.fillWidth: true
    spacing: 2
    Repeater {
     model: root.chain
     RowLayout {
      objectName: "chainLink_" + modelData.key
      readonly property string level: modelData.level
      readonly property string value: modelData.value
      readonly property color dot: check.color(modelData.level, theme)
      Layout.fillWidth: true
      Layout.preferredWidth: 100
      spacing: 2
      Text { visible: index > 0; text: "→"; color: theme.textFaint; font.pixelSize: 16; Layout.alignment: Qt.AlignVCenter }
      Rectangle {
       Layout.fillWidth: true
       Layout.alignment: Qt.AlignTop
       implicitHeight: box.implicitHeight + 14
       radius: 8
       readonly property bool open: root.openKey === modelData.key
       color: modelData.level === "bad" ? theme.badTint : (modelData.level === "warn" ? theme.warnTint : (modelData.level === "ok" ? theme.okTint : theme.unknownTint))
       border.width: open ? 2 : 1
       border.color: open ? theme.accent : check.color(modelData.level, theme)
       ColumnLayout {
        id: box
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 7
        spacing: 2
        RowLayout {
         spacing: 5
         Rectangle { width: 9; height: 9; radius: 5; color: check.color(modelData.level, theme) }
         Text { text: modelData.name; color: theme.textDim; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
        }
        Text {
         text: modelData.value
         color: modelData.level === "off" || modelData.level === "unknown" ? theme.textDim : theme.text
         font.pixelSize: 13; font.bold: modelData.level === "bad" || modelData.level === "warn"
         wrapMode: Text.Wrap; Layout.fillWidth: true
        }
       }
       TapHandler { onTapped: root.openKey = root.openKey === modelData.key ? "" : modelData.key }
       HoverHint { text: check.hintFor(modelData.key) }
      }
     }
    }
   }
   // What the station is doing about it; nothing when all is well.
   Text {
    objectName: "connectionActions"
    visible: check.actions.length > 0
    text: "Станція: " + check.actions.join(" · ")
    color: theme.text; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   Rectangle {
    objectName: "connectionPreflight"
    readonly property string firstLine: root.preflightLink.length ? root.preflightLink[0].label + ": " + root.preflightLink[0].text : ""
    visible: root.preflightLink.length > 0 && !check.setup
    Layout.fillWidth: true
    implicitHeight: preflightCol.implicitHeight + 16
    radius: 8; color: theme.badTint; border.color: theme.bad
    ColumnLayout {
     id: preflightCol
     anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
     spacing: 3
     Text { text: "Чому червоне: перевірка зв’язку перед польотом"; color: theme.bad; font.pixelSize: 12; font.bold: true }
     Repeater {
      model: root.preflightLink
      ColumnLayout {
       Layout.fillWidth: true
       spacing: 1
       Text { objectName: "connectionPreflightLine"; text: modelData.label + ": " + modelData.text; color: theme.text; font.pixelSize: 13; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
       Text { visible: !!modelData.detail; text: modelData.detail || ""; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
      }
     }
     Text {
      text: "Станція перевіряє зв’язок ще раз по 20 с; щойно перевірка пройде, червоне зникне само."
        + (typeof armBlock !== "undefined" && armBlock !== null && armBlock.reason !== "" ? " Доти ARM заборонено." : "")
      color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
    }
   }
   // The unfolded link: its numbers, and only the buttons that need the pilot.
   Rectangle {
    objectName: "connectionNumbers"
    visible: root.openKey !== ""
    Layout.fillWidth: true
    implicitHeight: numbersCol.implicitHeight + 16
    radius: 8; color: theme.surface2; border.color: theme.line
    ColumnLayout {
     id: numbersCol
     anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
     spacing: 3
     Repeater {
      model: root.openKey !== "" ? check.numbersFor(root.openKey) : []
      RowLayout {
       objectName: "connectionNumber"
       readonly property string label: modelData.k
       readonly property string text: modelData.v
       Layout.fillWidth: true
       spacing: 8
       Text { visible: modelData.k !== ""; text: modelData.k; color: theme.textDim; font.pixelSize: 12; Layout.preferredWidth: 150; wrapMode: Text.Wrap }
       Text { text: modelData.v; color: modelData.k !== "" ? theme.text : theme.textDim; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
       // An address, when there is one, only on hover (owner 2026-12-12: no raw IPs in the text).
       HoverHint { text: modelData.tip || ""; delay: 600 }
      }
     }
     Flow {
      Layout.fillWidth: true
      spacing: 6
      Button {
       objectName: "connectionAllowUdp"
       visible: root.openKey === "channel" && (root.transport === "tcp" || check.udpBlocked) && typeof videoFirewall !== "undefined" && videoFirewall !== null && videoFirewall.needed
       height: 28; font.pixelSize: 12; text: "Дозволити UDP"
       onClicked: videoFirewall.allow()
       HoverHint { text: "Станція сама дозволить відео по UDP у брандмауері Windows. Windows один раз спитає дозвіл — натисніть «Так»." }
      }
      Button {
       objectName: "connectionUdpGuide"
       visible: root.openKey === "channel" && root.transport === "tcp"
       height: 28; font.pixelSize: 12; flat: true; text: "Як увімкнути UDP ›"
       onClicked: root.openUdpGuide()
      }
      Button {
       objectName: "connectionOpenStarlink"
       visible: root.openKey === "channel" && typeof starlinkDish !== "undefined" && starlinkDish !== null && starlinkDish.available
       height: 28; font.pixelSize: 12; flat: true; text: "Антена Starlink ›"
       onClicked: root.openStarlink()
       HoverHint { text: "Відкрити панель Starlink: усі дані антени й мапа неба." }
      }
      Button {
       objectName: "connectionMeasureDelay"
       visible: root.openKey === "pc"
       height: 28; font.pixelSize: 12; flat: true; text: "Виміряти точно ›"
       onClicked: root.measureDelay()
       HoverHint { text: "Від об’єктива до екрана, разом з монітором: станція блимає квадратом, ви наводите на нього камеру, пів хвилини. Без цього станція показує оцінку." }
      }
     }
    }
   }
   // The last minute in one strip: loss, delay, bitrate — big numbers, colours by the chain's thresholds.
   ColumnLayout {
    objectName: "connectionGraph"
    visible: !check.setup && root.watchKnown && (root.graph.at || []).length > 0
    Layout.fillWidth: true
    spacing: 4
    Text { text: "Остання хвилина (найновіше справа; червоні смуги — відео не було)"; color: theme.textDim; font.pixelSize: 11 }
    Spark { objectName: "sparkLoss"; title: "Втрати"; unit: " %"; digits: 1; info: root.graph.loss || ({}); lost: root.graph.lost || []; floor: 4; warnAt: 3; badAt: 10 }
    Spark { objectName: "sparkDelay"; title: "Затримка"; unit: " мс"; info: root.graph.delay || ({}); lost: root.graph.lost || []; floor: 200; warnAt: 150; badAt: 300 }
    Spark { objectName: "sparkBitrate"; title: "Бітрейт"; unit: " Мб/с"; digits: 1; scale: 1000; info: root.graph.kbps || ({}); lost: root.graph.lost || []; floor: 1000 }
   }
   // This flight's outages: one line, unfolds to the list (newest first).
   Text {
    objectName: "connectionSummary"
    visible: root.outageCount > 0 && !check.setup
    text: root.outageLine + (root.outageList.length > 0 ? (root.outagesOpen ? "  ▾" : "  ▸") : "")
    color: theme.text; font.pixelSize: 13; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true
    TapHandler { enabled: root.outageList.length > 0; onTapped: root.outagesOpen = !root.outagesOpen }
    HoverHint { text: "Натисніть — усі обриви цього польоту: час, тривалість, причина." }
   }
   ColumnLayout {
    objectName: "connectionOutages"
    visible: root.outagesOpen && root.outageList.length > 0 && !check.setup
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
      Text { text: o.cause || ("бік: " + o.side); color: o.cause ? theme.text : theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
    }
    Text {
     objectName: "connectionOutagesMore"
     visible: root.outageList.length > 8
     text: "і ще " + (root.outageList.length - 8) + " раніше"
     color: theme.textDim; font.pixelSize: 12
    }
   }
   // What to do about what the station sees («втрати на боці дрона → знизьте пресет»).
   Rectangle {
    objectName: "connectionAdvice"
    visible: root.advice.length > 0 && !check.setup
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
   Text {
    objectName: "connectionMoreCharts"
    visible: root.hasHistory
    text: (root.moreCharts ? "▾ " : "▸ ") + "Більше графіків: пінг, кадри, нерівність" + (root.starlink ? ", Starlink" : "")
    color: theme.textDim; font.pixelSize: 12
    TapHandler { onTapped: root.moreCharts = !root.moreCharts }
   }
   ColumnLayout {
   objectName: "connectionCharts"
   visible: root.hasHistory && root.moreCharts
   Layout.fillWidth: true
   spacing: 10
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
    objectName: "chartJitter"
    title: "Нерівність доставки, мс"
    current: root.num(root.last("jitter")) + " мс"
    floor: 30
    series: [{values: root.history.jitter || [], color: theme.warn}]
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
}
