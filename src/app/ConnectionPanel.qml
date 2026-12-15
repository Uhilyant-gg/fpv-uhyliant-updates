import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Зв’язок» (owner, 2026-12-15, rebuilt): the title, the verdict («Летіти можна · …» / «Проблема: …») with what the
// station does, four big numbers, «Де йде сигнал» (Дрон → канал → Інтернет → ПК, one word each, a click opens the
// numbers), one chart of the last 5 minutes, the outages, and «Для діагностики» folded. No buttons for what the station
// does by itself: only «Дозволити UDP», «Виміряти точно» and the advice's own action («Увімкнути «Авто»») stay.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openStarlink()
 signal measureDelay()
 signal openUdpGuide()
 signal openPreflight()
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

 // --- «Зв’язок» in six blocks (owner 2026-12-15) ---------------------------------------------------------------------
 // 1 title · 2 the verdict (can I fly, what is wrong, what the station does) · 3 four big numbers · 4 where the signal
 // goes (click a box → its details) · 5 one chart of the last 5 minutes · 6 the outages. Everything else is folded
 // under «Для діагностики». Only data the station already has; «—» when unknown.
 readonly property bool known: !check.none
 readonly property var lm: typeof linkMonitor !== "undefined" && linkMonitor !== null ? linkMonitor : null
 readonly property bool hasStream: !!(check.doctor && check.doctor.hasStream)
 readonly property bool videoLost: check.lost
 readonly property int delayNow: check.delayMs > 0 ? check.delayMs : -1
 readonly property real lossNow: hasStream && !videoLost ? Number(check.doctor.lossPct || 0) : -1
 readonly property int fpsNow: lm && !videoLost ? Number(lm.fps || 0) : -1
 readonly property var presetsKnown: typeof videoPresets !== "undefined" && videoPresets !== null
 readonly property int fpsTarget: {
  if (!presetsKnown) return -1
  var w = (videoPresets.label, videoPresets.busy, videoPresets.wantFor(0)) || ({})
  return w.fps ? Number(w.fps) : -1
 }
 function shortAdvice(t) { var p = String(t).split(" → "); var r = p.length > 1 ? p.slice(1).join(" → ") : p[0]; return r.charAt(0).toUpperCase() + r.slice(1) }
 function levelTone(level) { return level === "bad" ? theme.bad : (level === "warn" ? theme.warn : (level === "ok" ? theme.ok : theme.textDim)) }
 function levelTint(level) { return level === "bad" ? theme.badTint : (level === "warn" ? theme.warnTint : (level === "ok" ? theme.okTint : theme.unknownTint)) }
 function lowerFirst(t) {
  t = String(t || "")
  if (/^(Starlink|WireGuard|ПК|UDP|TCP|IPv6|DNS|Wi-Fi)/.test(t)) return t
  return t.length ? t.charAt(0).toLowerCase() + t.slice(1) : t
 }
 // The station's headline is «що не так → що робити»: the left part is the sentence, the right part the line under it.
 readonly property var headParts: String(check.headline.text || "").split(" → ")
 readonly property string headLevel: check.headline.level
 readonly property string verdictText: {
  var t = root.headParts[0]
  if (headLevel === "off" || headLevel === "unknown") return t
  if (headLevel === "ok") return "Летіти можна · усе гаразд"
  if (headLevel === "warn") return "Летіти можна · " + root.lowerFirst(t)
  return /^Відео немає/.test(t) ? t : "Проблема: " + root.lowerFirst(t)
 }
 readonly property string verdictLine: {
  if (headLevel === "ok") return root.headParts[0].replace(/^Усе гаразд · /, "")
  return root.headParts.length > 1 ? check.cap(root.headParts.slice(1).join(" → ")) : ""
 }
 readonly property bool adviceAuto: root.advice.length > 0 && /«Авто»/.test(root.advice[0]) && presetsKnown && !(videoPresets.label, videoPresets.autoFor(0))
 // The strip: the camera (the drone) → the link → the internet → this PC.
 readonly property var chain: check.links.filter(function(l) { return !l.hidden && l.key !== "drone" })
 readonly property string linkName: check.lan ? "LAN" : (check.kind === "cloud" ? "WireGuard" : (check.dish ? "Starlink дрона" : (check.kind === "static" ? "Адреса станції" : check.channelName)))
 function boxName(key) { return key === "camera" ? "Дрон" : (key === "channel" ? root.linkName : (key === "internet" ? "Інтернет" : "ПК")) }
 // ONE short word per box (the whole reason is its hover hint and the verdict).
 function boxWord(l) {
  if (check.none || l.level === "off") return "—"
  if (l.level === "unknown") return "невідомо"
  var lat = check.link.state === "available" && check.known(check.link.latencyMs) ? " · " + check.link.latencyMs + " мс" : ""
  if (l.key === "camera") return l.level === "bad" ? "немає відео" : (l.level === "warn" ? "чекаю відео" : "відео є")
  if (l.key === "channel") {
   if (l.level === "bad") return "обрив"
   if (l.level === "warn") {
    var sh = check.dishStatus.alertsShort || []
    return (check.dishWarning !== "" ? (sh.length ? String(sh[0]).split(",")[0] : "перешкода") : "гірше") + lat
   }
   return lat !== "" ? lat.slice(3) : "працює"
  }
  if (l.key === "internet") return l.level === "bad" ? "немає" : (l.level === "warn" ? "повільний" : (check.dnsBest >= 0 ? check.dnsBest + " мс" : "є"))
  if (l.level === "bad") return "збій"
  if (l.level === "warn") return "повільний"
  var r = check.pc.reaching
  return r ? (r.wifi ? "Wi-Fi" : "дротовий") : "працює"
 }
 // The last 5 minutes (link_watch.longGraph): the delay a second, red where there was no video.
 readonly property var longGraph: watchKnown ? (linkWatch.longGraph || ({})) : ({})
 readonly property var longDelay: longGraph.delay || []
 property bool diagOpen: false
 readonly property var outageRows: root.outageList.slice().reverse()

 component Tile: Rectangle {
  id: tile
  property string title: ""
  property string value: "—"
  property string level: ""
  Layout.fillWidth: true
  Layout.preferredWidth: 1
  Layout.preferredHeight: 92
  radius: 8
  color: root.levelTint(level)
  border.color: level === "" ? theme.line : root.levelTone(level)
  Text { objectName: "tileTitle"; text: tile.title; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
         anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8 }
  Text { objectName: "tileValue"; text: tile.value; color: tile.level === "" ? theme.text : root.levelTone(tile.level); font.pixelSize: 26; font.bold: true
         elide: Text.ElideRight; anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 8 }
 }

 // The title and «Закрити» stand still; only the content under them scrolls (owner 2.1.14).
 RowLayout {
  id: header
  objectName: "connectionHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  Text { objectName: "connectionTitle"; text: root.linkLabel !== "" ? "Зв’язок · " + root.linkLabel : "Зв’язок"; color: theme.text; font.pixelSize: theme.title; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
  Button {
   id: closeBtn; objectName: "closeConnection"; flat: true; text: "Закрити"; onClicked: root.closeRequested()
   contentItem: Text { text: closeBtn.text; color: theme.text; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: theme.surface2; border.color: theme.lineStrong }
  }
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
   spacing: 12
   // 2. The verdict: one sentence, one short line, the button for the advice that has an action.
   Rectangle {
    objectName: "connectionHeadline"
    readonly property string text: root.verdictText
    readonly property string level: root.headLevel
    Layout.fillWidth: true
    implicitHeight: headCol.implicitHeight + 20
    radius: 10
    color: root.levelTint(level)
    border.width: 2
    border.color: root.levelTone(level)
    ColumnLayout {
     id: headCol
     anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 10
     spacing: 4
     RowLayout {
      Layout.fillWidth: true
      spacing: 8
      Rectangle { width: 14; height: 14; radius: 7; color: root.levelTone(parent.parent.parent.level); Layout.alignment: Qt.AlignTop; Layout.topMargin: 4 }
      Text { objectName: "connectionVerdict"; text: root.verdictText; color: theme.text; font.pixelSize: 18; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
     Text { objectName: "connectionVerdictLine"; visible: text !== ""; text: root.verdictLine; color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
     // The advice the station already makes (link_advice); the first line here, the rest under «Для діагностики».
     Repeater {
      model: root.advice.slice(0, 1).filter(function() { return !check.setup })
      Text { objectName: "connectionAdviceLine"; text: root.shortAdvice(modelData); color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
     Button {
      objectName: "connectionPreflight"
      visible: !check.setup
      text: "Перед польотом: що перевірити ›"
      flat: true; font.pixelSize: 14
      contentItem: Text { text: parent.text; font: parent.font; color: theme.accent; verticalAlignment: Text.AlignVCenter }
      onClicked: root.openPreflight()
     }
     Button {
      objectName: "connectionAdviceAuto"
      visible: root.adviceAuto
      text: "Увімкнути «Авто»"
      font.pixelSize: 14
      Layout.preferredHeight: 34
      contentItem: Text { text: parent.text; font: parent.font; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
      background: Rectangle { radius: 7; color: theme.accent }
      onClicked: videoPresets.chooseFor(0, "1")
     }
     // What the station fixed by itself (link_autofix), the last three, newest first.
     Repeater {
      model: root.fixes.slice(-3).reverse()
      Text { objectName: "connectionFix"; text: "✓ виправлено о " + String(modelData.time).slice(0, 5) + ": " + modelData.text; color: theme.ok; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
     Text {
      objectName: "connectionAdminNotice"
      visible: root.fixKnown && linkAutoFix.notice !== ""
      text: root.fixKnown ? linkAutoFix.notice : ""
      color: theme.warn; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
    }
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
     Text { text: "Чому червоне: перевірка зв’язку перед польотом"; color: theme.bad; font.pixelSize: 14; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
     Repeater {
      model: root.preflightLink
      ColumnLayout {
       Layout.fillWidth: true
       spacing: 1
       Text { objectName: "connectionPreflightLine"; text: modelData.label + ": " + modelData.text; color: theme.text; font.pixelSize: 14; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
       Text { visible: !!modelData.detail; text: modelData.detail || ""; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
      }
     }
     Text {
      text: "Станція перевіряє зв’язок ще раз по 20 с; щойно перевірка пройде, червоне зникне само."
        + (typeof armBlock !== "undefined" && armBlock !== null && armBlock.reason !== "" ? " Доти ARM заборонено." : "")
      color: theme.textDim; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
    }
   }
   // 3. Four big numbers, coloured by the chain's own thresholds.
   RowLayout {
    objectName: "connectionTiles"
    Layout.fillWidth: true
    spacing: 8
    Tile {
     objectName: "tileDelay"; title: "Затримка до екрана"
     value: root.delayNow >= 0 ? root.delayNow + " мс" : "—"
     level: root.delayNow < 0 ? "" : (root.delayNow > 300 ? "bad" : (root.delayNow > 150 ? "warn" : "ok"))
    }
    Tile {
     objectName: "tileFps"; title: "Кадри"
     value: root.fpsNow >= 0 ? root.fpsNow + (root.fpsTarget > 0 ? " / " + root.fpsTarget : "") : "—"
     level: root.fpsNow < 0 ? (root.videoLost ? "bad" : "") : (root.fpsNow === 0 ? "bad" : (root.fpsTarget > 0 && root.fpsNow < root.fpsTarget * 0.7 ? "warn" : "ok"))
    }
    Tile {
     objectName: "tileLoss"; title: "Втрати"
     value: root.lossNow >= 0 ? root.num(root.lossNow, 1) + " %" : "—"
     level: root.lossNow < 0 ? "" : (root.lossNow >= 10 ? "bad" : (root.lossNow >= 1.5 ? "warn" : "ok"))
    }
    Tile {
     objectName: "tileOutages"; title: "Обриви за політ"
     value: String(root.outageCount)
     level: !root.known ? "" : (root.outageCount === 0 ? "ok" : (root.outageCount >= 3 ? "bad" : "warn"))
    }
   }
   // 4. Where the signal goes: equal boxes, one word each; a click opens the numbers of that link.
   Text { text: "Де йде сигнал"; color: theme.textDim; font.pixelSize: 14; font.bold: true }
   RowLayout {
    objectName: "connectionChain"
    Layout.fillWidth: true
    spacing: 2
    Repeater {
     model: root.chain
     RowLayout {
      objectName: "chainLink_" + modelData.key
      readonly property string level: modelData.level
      readonly property string value: root.boxWord(modelData)
      readonly property string reason: modelData.value
      readonly property color dot: check.color(modelData.level, theme)
      Layout.fillWidth: true
      Layout.preferredWidth: 1
      Layout.alignment: Qt.AlignTop
      spacing: 2
      Text { visible: index > 0; text: "→"; color: theme.textFaint; font.pixelSize: 16; Layout.alignment: Qt.AlignVCenter }
      Rectangle {
       Layout.fillWidth: true
       Layout.preferredHeight: 82
       radius: 8
       readonly property bool open: root.openKey === modelData.key
       color: root.levelTint(modelData.level)
       border.width: open ? 2 : 1
       border.color: open ? theme.accent : check.color(modelData.level, theme)
       Rectangle { id: boxDot; width: 10; height: 10; radius: 5; color: check.color(modelData.level, theme); anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 8 }
       Text {
        text: root.boxName(modelData.key)
        color: theme.textDim; font.pixelSize: 14
        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
        anchors.left: boxDot.right; anchors.leftMargin: 5; anchors.right: parent.right; anchors.rightMargin: 4; anchors.top: parent.top; anchors.topMargin: 5
       }
       Text {
        text: root.boxWord(modelData)
        color: modelData.level === "off" || modelData.level === "unknown" ? theme.textDim : theme.text
        font.pixelSize: 14; font.bold: true
        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 8
       }
       TapHandler { onTapped: root.openKey = root.openKey === modelData.key ? "" : modelData.key }
       HoverHint { text: (modelData.level === "ok" || modelData.level === "off" || !modelData.reason ? "" : check.cap(modelData.reason) + ". ") + check.hintFor(modelData.key) }
      }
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
      model: root.openKey !== "" ? (root.openKey === "camera" ? check.numbersFor("drone").concat(check.numbersFor("camera")) : check.numbersFor(root.openKey)) : []
      RowLayout {
       objectName: "connectionNumber"
       readonly property string label: modelData.k
       readonly property string text: modelData.v
       Layout.fillWidth: true
       spacing: 8
       Text { visible: modelData.k !== ""; text: modelData.k; color: theme.textDim; font.pixelSize: 14; Layout.preferredWidth: 150; wrapMode: Text.Wrap }
       Text { text: modelData.v; color: modelData.k !== "" ? theme.text : theme.textDim; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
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
       height: 30; font.pixelSize: 14; text: "Дозволити UDP"
       onClicked: videoFirewall.allow()
       HoverHint { text: "Станція сама дозволить відео по UDP у брандмауері Windows. Windows один раз спитає дозвіл — натисніть «Так»." }
      }
      Button {
       objectName: "connectionUdpGuide"
       visible: root.openKey === "channel" && root.transport === "tcp"
       height: 30; font.pixelSize: 14; flat: true; contentItem: Text { text: parent.text; font: parent.font; color: theme.accent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
       text: "Як увімкнути UDP ›"
       onClicked: root.openUdpGuide()
      }
      Button {
       objectName: "connectionOpenStarlink"
       visible: root.openKey === "channel" && typeof starlinkDish !== "undefined" && starlinkDish !== null && starlinkDish.available
       height: 30; font.pixelSize: 14; flat: true; contentItem: Text { text: parent.text; font: parent.font; color: theme.accent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
       text: "Антена Starlink ›"
       onClicked: root.openStarlink()
       HoverHint { text: "Відкрити панель Starlink: усі дані антени й мапа неба." }
      }
      Button {
       objectName: "connectionMeasureDelay"
       visible: root.openKey === "pc"
       height: 30; font.pixelSize: 14; flat: true; contentItem: Text { text: parent.text; font: parent.font; color: theme.accent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
       text: "Виміряти точно ›"
       onClicked: root.measureDelay()
       HoverHint { text: "Від об’єктива до екрана, разом з монітором: станція блимає квадратом, ви наводите на нього камеру, пів хвилини. Без цього станція показує оцінку." }
      }
     }
    }
   }
   // 5. One chart: the delay of the last 5 minutes; red bands where there was no video.
   ColumnLayout {
    objectName: "connectionGraph"
    visible: !check.setup && root.watchKnown && root.longDelay.length > 0
    Layout.fillWidth: true
    spacing: 4
    RowLayout {
     Layout.fillWidth: true
     Text { text: "Останні 5 хвилин"; color: theme.textDim; font.pixelSize: 14; font.bold: true; Layout.fillWidth: true }
     Text { objectName: "latencyNow"; text: root.delayNow >= 0 ? "зараз " + root.delayNow + " мс" : "зараз —"; color: root.delayNow < 0 ? theme.textDim : root.levelTone(root.delayNow > 300 ? "bad" : (root.delayNow > 150 ? "warn" : "ok")); font.pixelSize: 16; font.bold: true }
    }
    Rectangle {
     Layout.fillWidth: true
     Layout.preferredHeight: 130
     radius: 6; color: theme.surface2; border.color: theme.line
     Canvas {
      id: longCanvas
      objectName: "latencyChart"
      anchors.fill: parent; anchors.margins: 1
      property var delays: root.longDelay
      property var lostMarks: root.longGraph.lost || []
      onDelaysChanged: requestPaint()
      onWidthChanged: requestPaint()
      onPaint: {
       var ctx = getContext("2d")
       ctx.reset()
       var n = 300, vals = delays || [], marks = lostMarks || []
       var top = 200
       for (var i = 0; i < vals.length; i++) if (vals[i] !== null && vals[i] !== undefined) top = Math.max(top, vals[i])
       var step = width / (n - 1), start = n - vals.length
       function y(v) { return height - 4 - (height - 22) * Math.min(v, top) / top }
       // The amber / red zones, faint.
       ctx.globalAlpha = 0.14; ctx.fillStyle = theme.warn
       if (150 < top) ctx.fillRect(0, y(Math.min(300, top)), width, y(150) - y(Math.min(300, top)))
       ctx.fillStyle = theme.bad
       if (300 < top) ctx.fillRect(0, y(top), width, y(300) - y(top))
       // Red bands: the seconds without video.
       ctx.globalAlpha = 0.5; ctx.fillStyle = theme.bad
       for (i = 0; i < marks.length; i++) if (marks[i]) ctx.fillRect((n - marks.length + i) * step - step / 2, 0, step + 1, height)
       ctx.globalAlpha = 1
       ctx.lineWidth = 2
       for (i = 1; i < vals.length; i++) {
        var a = vals[i - 1], b = vals[i]
        if (a === null || a === undefined || b === null || b === undefined) continue
        ctx.strokeStyle = b > 300 ? theme.bad : (b > 150 ? theme.warn : theme.ok)
        ctx.beginPath(); ctx.moveTo((start + i - 1) * step, y(a)); ctx.lineTo((start + i) * step, y(b)); ctx.stroke()
       }
      }
     }
     Text { objectName: "latencyMax"; text: Math.round(Math.max.apply(null, [200].concat(root.longDelay.filter(function(v) { return v !== null && v !== undefined })))) + " мс"; color: theme.textDim; font.pixelSize: 12; anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 4 }
     Text { text: "5 хв тому"; color: theme.textDim; font.pixelSize: 12; anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 4 }
     Text { text: "зараз"; color: theme.textDim; font.pixelSize: 12; anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 4 }
    }
    Text { text: "Червоні смуги — відео не було"; color: theme.textDim; font.pixelSize: 12 }
   }
   // 6. This flight's outages: time · how long · short cause · which side.
   Text {
    objectName: "connectionSummary"
    visible: root.outageCount > 0 && !check.setup
    text: root.outageList.length > 0 ? "Обриви" : root.outageLine
    color: theme.textDim; font.pixelSize: 14; font.bold: root.outageList.length > 0; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   ColumnLayout {
    objectName: "connectionOutages"
    visible: root.outageList.length > 0 && !check.setup
    Layout.fillWidth: true
    spacing: 4
    Repeater {
     model: Math.min(8, root.outageRows.length)
     RowLayout {
      objectName: "connectionOutageRow"
      readonly property var o: root.outageRows[index]
      Layout.fillWidth: true
      spacing: 8
      Text { text: String(o.time).slice(0, 8); color: theme.textDim; font.pixelSize: 14; font.features: { "tnum": 1 }; Layout.preferredWidth: 68 }
      Text { text: o.seconds + " с"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.preferredWidth: 44 }
      Text { text: o.cause ? String(o.cause).split(" · ")[0] : "причина невідома"; color: o.cause ? theme.text : theme.textDim; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
      Text { text: o.side || "—"; color: theme.textDim; font.pixelSize: 14; elide: Text.ElideRight; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 84 }
     }
    }
    Text {
     objectName: "connectionOutagesMore"
     visible: root.outageList.length > 8
     text: "і ще " + (root.outageList.length - 8) + " раніше"
     color: theme.textDim; font.pixelSize: 14
    }
   }
   // 7. Everything else, folded.
   Text {
    objectName: "connectionMoreCharts"
    text: (root.diagOpen ? "▾ " : "▸ ") + "Для діагностики"
    color: theme.text; font.pixelSize: 15; font.bold: true
    TapHandler { onTapped: root.diagOpen = !root.diagOpen }
   }
   ColumnLayout {
    objectName: "connectionCharts"
    visible: root.diagOpen
    Layout.fillWidth: true
    spacing: 10
    Text {
     objectName: "connectionActions"
     visible: check.actions.length > 0
     text: "Станція: " + check.actions.join(" · ")
     color: theme.textDim; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     objectName: "diagJitter"
     text: "Нерівність доставки: " + (root.hasStream ? Math.round(check.doctor.jitterMs || 0) + " мс" : "—")
     color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     objectName: "diagFec"
     text: "Захист від втрат (FEC): " + (check.fecStatus.text || "—")
     color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Repeater {
     model: root.advice.slice(1)
     Text { objectName: "connectionAdviceMore"; text: "Порада: " + modelData; color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
    }
    Chart {
     objectName: "chartPing"
     visible: root.hasHistory
     title: "Пінг: до дрона (зелений) і до сервера групи (синій), мс"
     current: "дрон " + root.num(root.last("drone")) + " · сервер " + root.num(root.last("server"))
     floor: 150
     series: [{values: root.history.drone || [], color: theme.ok}, {values: root.history.server || [], color: theme.accent}]
    }
    Chart {
     objectName: "chartFps"
     visible: root.hasHistory
     title: "Кадри/с: основний потік (зелений), інші (синій, жовтий)"
     current: root.num(root.last("fps")) + " к/с"
     floor: 30
     series: [{values: root.history.fps || [], color: theme.ok}, {values: root.history.fps2 || [], color: theme.accent}, {values: root.history.fps3 || [], color: theme.warn}]
    }
    Chart {
     objectName: "chartJitter"
     visible: root.hasHistory
     title: "Нерівність доставки, мс"
     current: root.num(root.last("jitter")) + " мс"
     floor: 30
     series: [{values: root.history.jitter || [], color: theme.warn}]
    }
    Chart {
     objectName: "chartStarlink"
     visible: root.hasHistory && root.starlink
     title: "Starlink: затримка антени, мс (синій) і втрати, % ×10 (червоний)"
     current: root.num(root.last("dishMs")) + " мс · " + root.num(root.last("dishDrop"), 1) + "%"
     floor: 60
     series: [{values: root.history.dishMs || [], color: theme.accent}, {values: (root.history.dishDrop || []).map(function(v) { return v === null ? null : v * 10 }), color: theme.bad}]
    }
   }
  }
 }
}
