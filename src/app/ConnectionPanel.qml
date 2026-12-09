import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Зв’язок» as a chain (owner, 2026-12-05, option «В»): Дрон → Камера → канал → Інтернет → ПК, each link
// green / amber / red / grey with its reason; under it what the station is doing about it; a click on a link
// unfolds its numbers. No buttons for what the station does by itself (the delay estimate, the DNS ping every
// 30 s, refreshing the network): only what needs the pilot stays («Дозволити UDP», «Виміряти точно»).
// Below: the last minute of the link on one time scale.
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
       HoverHint { text: "Натисніть — цифри цієї ланки." }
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
   // Every outage of this flight (newest first); only when there was one.
   Text {
    objectName: "connectionSummary"
    visible: root.outageCount > 0 && !check.setup
    text: "Обривів за політ: " + root.outageCount + (root.outageList.length === 0 && root.lastCause ? " · останній: " + root.lastCause : "")
    color: theme.text; font.pixelSize: 14; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   ColumnLayout {
    objectName: "connectionOutages"
    visible: root.outageList.length > 0 && !check.setup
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
   ColumnLayout {
   objectName: "connectionCharts"
   visible: root.hasHistory
   Layout.fillWidth: true
   spacing: 10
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
}
