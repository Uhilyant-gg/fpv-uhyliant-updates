import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Зв’язок»: the last minute of the link on one time scale — delay, frames, losses, unevenness,
// bitrate, the delay to the screen and, over Starlink, the dish. Above: the link in short words.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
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
   Text { text: "Остання хвилина, найновіше справа."; color: theme.textDim; font.pixelSize: 12 }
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
