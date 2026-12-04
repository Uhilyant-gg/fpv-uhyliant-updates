import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Прошивка без мережі» (owner, 2026-12-04): a USB-UART adapter or a CH341A programmer with a clip, for someone who
// never did it — one step on the screen at a time, with a picture, the station checking each step by itself.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 readonly property bool known: typeof cameraFlash !== "undefined" && cameraFlash !== null
 readonly property var steps: known ? cameraFlash.steps : []
 readonly property var cur: known && cameraFlash.step < steps.length ? steps[cameraFlash.step] : ({})
 property bool logOpen: false

 // After flashing the station looks for the camera by itself (owner, 2.0.45): the search runs again every
 // 20 s for 4 minutes; the camera it finds is saved by the search itself and is named here.
 readonly property bool devicesKnown: typeof devicesModel !== "undefined" && devicesModel !== null
 property var idsBefore: ({})  // id → what the station knew of it before the search
 property int tries: 0
 readonly property int maxTries: 12
 property string foundName: ""
 readonly property bool searching: cur.key === "done" && foundName === "" && tries < maxTries
 function startSearch() {
  if (!devicesKnown) return
  var before = ({}); var items = devicesModel.items || []
  for (var i = 0; i < items.length; i++) before[items[i].id] = deviceKey(items[i])
  idsBefore = before; tries = 0; foundName = ""; searchTimer.restart()
 }
 // A re-flashed camera the station knew keeps its id (same address): it counts as found when what the
 // station read from it changed.
 function deviceKey(d) {
  var identity = d.openipcIdentity || {}
  return [d.host || "", d.onboardingState || "", identity.verified === true, identity.firmware || "", identity.version || ""].join("|")
 }
 function lookForNew() {
  var items = devicesModel.items || []
  for (var i = 0; i < items.length; i++) {
   var d = items[i]
   if (d.archived || idsBefore[d.id] === deviceKey(d)) continue
   foundName = d.displayName || d.name || d.host; searchTimer.stop(); return true
  }
  return false
 }
 onCurChanged: if (cur.key === "done" && tries === 0 && foundName === "" && !searchTimer.running) startSearch()
 Timer {
  id: searchTimer
  interval: 20000; repeat: true
  onTriggered: {
   if (root.lookForNew()) return
   root.tries += 1
   if (root.tries >= root.maxTries) { stop(); return }
   if (!devicesModel.scanning) devicesModel.discoverOpenIPC()
  }
 }
 Connections { target: root.devicesKnown ? devicesModel : null; function onChanged() { if (root.searching) root.lookForNew() } }
 Component.onCompleted: if (known) cameraFlash.open()
 Component.onDestruction: if (known) cameraFlash.close()

 function actionText(key) {
  if (known && !cameraFlash.messageOk && cameraFlash.message !== "") return "Спробувати ще раз"
  var t = {wires: "Готово, далі", boot: "Почати", network: "Перевірити зв’язок", backup: "Зберегти копію",
           flash: "Прошити", driver: "Перевірити", clip: "Перевірити прищепку", done: "Знайти камеру"}
  return t[key] || "Далі"
 }

 // The pictures: drawn here (no photos), one per step that needs hands.
 component WiringPicture: Canvas {
  property string kind: ""
  implicitHeight: 210
  onKindChanged: requestPaint()
  onWidthChanged: requestPaint()
  onPaint: {
   var c = getContext("2d"); c.reset()
   c.font = "13px sans-serif"; c.lineWidth = 3
   function box(x, y, w, h, title) {
    c.fillStyle = "#1c2733"; c.strokeStyle = "#5b6b7b"; c.lineWidth = 2
    c.beginPath(); c.rect(x, y, w, h); c.fill(); c.stroke()
    c.fillStyle = "#e6edf3"; c.fillText(title, x + 10, y + 20)
   }
   function pin(x, y, label, color, left) {
    c.fillStyle = color; c.beginPath(); c.arc(x, y, 6, 0, Math.PI * 2); c.fill()
    c.fillStyle = "#e6edf3"
    c.fillText(label, left ? x - 12 - c.measureText(label).width : x + 12, y + 5)
   }
   function wire(x1, y1, x2, y2, color) {
    c.strokeStyle = color; c.lineWidth = 3; c.beginPath(); c.moveTo(x1, y1)
    c.bezierCurveTo((x1 + x2) / 2, y1, (x1 + x2) / 2, y2, x2, y2); c.stroke()
   }
   function label(t, x, y, color, size) { c.fillStyle = color || "#e6edf3"; c.font = (size || 13) + "px sans-serif"; c.fillText(t, x, y); c.font = "13px sans-serif" }
   function board(x, y, w, h, fill) { c.fillStyle = fill; c.strokeStyle = "#0d1117"; c.lineWidth = 2; c.beginPath(); c.roundedRect(x, y, w, h, 6, 6); c.fill(); c.stroke() }
   // The common red CP2102 «USB TO TTL» adapter: USB plug on the left, 6 pins on the right.
   function cp2102(x, y, pins) {
    c.fillStyle = "#c9d1d9"; c.fillRect(x, y + 25, 34, 50)                 // USB plug
    board(x + 34, y, 150, 100, "#b62324")
    label("USB TO TTL", x + 58, y + 30, "#ffffff", 13); label("CP2102", x + 74, y + 50, "#ffd7d5", 12)
    var names = ["3V3", "TXD", "RXD", "GND", "+5V"]
    for (var i = 0; i < names.length; i++) {
     var py = y + 10 + i * 20
     c.fillStyle = "#e3b341"; c.fillRect(x + 176, py, 12, 10)
     if (pins) label(names[i], x + 136, py + 10, "#ffffff", 11)
    }
    return {txd: [x + 188, y + 35], rxd: [x + 188, y + 55], gnd: [x + 188, y + 75], vcc: [x + 188, y + 15]}
   }
   if (kind === "adapter") {
    var p = cp2102(20, 40, true)
    c.strokeStyle = "#9aa6b2"; c.lineWidth = 2; c.beginPath(); c.moveTo(20, 90); c.lineTo(0, 90); c.stroke()
    label("у USB комп’ютера", 4, 160, "#9aa6b2")
    // A 3.3 V / 5 V jumper, when the adapter has one.
    var jx = 280
    board(jx, 50, 150, 80, "#1c2733")
    label("Перемикач (якщо є)", jx + 8, 70, "#e6edf3", 12)
    c.fillStyle = "#3fb950"; c.fillRect(jx + 20, 85, 50, 24); label("3,3 В", jx + 26, 102, "#0d1117", 13)
    c.fillStyle = "#30363d"; c.fillRect(jx + 80, 85, 50, 24); label("5 В", jx + 92, 102, "#9aa6b2", 13)
    label("ставте 3,3 В", jx + 20, 150, "#3fb950", 13)
   } else if (kind === "uart") {
    var a = cp2102(10, 40, true)
    // The back of the SSC30KQ module: the SPEAKER / MIC connector, the RX1 / TX1 pads beside it.
    var mx = Math.max(330, width - 230)
    board(mx, 15, 210, 170, "#1f6feb")
    label("Камера SSC30KQ (тильна сторона)", mx + 6, 34, "#ffffff", 12)
    // The SPEAKER / MIC connector below the pads; its first pin is GND.
    c.fillStyle = "#f0f6fc"; c.fillRect(mx + 30, 125, 80, 30); label("SPEAKER/MIC", mx + 120, 145, "#ffffff", 10)
    for (var k = 0; k < 4; k++) { c.fillStyle = "#6e7681"; c.fillRect(mx + 38 + k * 18, 133, 8, 14) }
    var rx1 = [mx + 40, 65], tx1 = [mx + 40, 95], gnd = [mx + 42, 140]
    c.fillStyle = "#e3b341"; c.beginPath(); c.arc(rx1[0], rx1[1], 7, 0, Math.PI * 2); c.arc(tx1[0], tx1[1], 7, 0, Math.PI * 2); c.fill()
    label("RX1", rx1[0] + 12, rx1[1] + 5, "#ffffff"); label("TX1", tx1[0] + 12, tx1[1] + 5, "#ffffff"); label("GND", mx + 30, 172, "#ffffff", 11)
    label("площадки:", mx + 100, 70, "#ffd33d", 11); label("припаяти дроти", mx + 100, 86, "#ffd33d", 11)
    wire(a.txd[0], a.txd[1], rx1[0] - 7, rx1[1], "#3fb950")
    wire(a.rxd[0], a.rxd[1], tx1[0] - 7, tx1[1], "#e3b341")
    wire(a.gnd[0], a.gnd[1], gnd[0], gnd[1], "#9aa6b2")
    label("TXD → RX1", 215, 178, "#3fb950"); label("RXD → TX1", 300, 178, "#e3b341"); label("GND → GND", 215, 196, "#9aa6b2")
    c.strokeStyle = "#f85149"; c.lineWidth = 3
    c.beginPath(); c.moveTo(a.vcc[0] + 6, a.vcc[1] - 7); c.lineTo(a.vcc[0] + 20, a.vcc[1] + 7); c.moveTo(a.vcc[0] + 20, a.vcc[1] - 7); c.lineTo(a.vcc[0] + 6, a.vcc[1] + 7); c.stroke()
    label("3V3 / +5V не під’єднувати", 10, 22, "#f85149")
   } else if (kind === "network") {
    board(20, 70, 150, 70, "#1f6feb"); label("Камера", 66, 110, "#ffffff", 14)
    board(width / 2 - 70, 60, 140, 90, "#30363d"); label("Роутер", width / 2 - 26, 110, "#e6edf3", 14)
    board(width - 170, 50, 150, 100, "#1c2733"); label("Цей комп’ютер", width - 150, 105, "#e6edf3", 13)
    wire(170, 105, width / 2 - 70, 105, "#58a6ff"); wire(width / 2 + 70, 105, width - 170, 100, "#58a6ff")
    label("мережевий кабель", 180, 92, "#58a6ff", 12)
    label("або кабелем одразу в комп’ютер", width / 2 - 100, 180, "#9aa6b2", 12)
   } else if (kind === "ch341a") {
    // The CH341A programmer: USB plug, the ZIF socket with the «25xx» slot, the 1-2 jumper.
    c.fillStyle = "#c9d1d9"; c.fillRect(10, 70, 40, 50)
    board(50, 30, 260, 130, "#1a7f37")
    label("CH341A", 70, 52, "#ffffff", 14)
    c.fillStyle = "#30363d"; c.fillRect(150, 60, 120, 80)
    for (var r = 0; r < 4; r++) { c.fillStyle = "#e3b341"; c.fillRect(160 + r * 26, 70, 12, 10); c.fillRect(160 + r * 26, 120, 12, 10) }
    label("25xx", 196, 104, "#ffd33d", 14)
    label("сюди: 8 гнізд ліворуч", 150, 156, "#ffffff", 11)
    c.fillStyle = "#0d1117"; c.fillRect(70, 110, 50, 16)
    c.fillStyle = "#58a6ff"; c.fillRect(70, 108, 26, 20)
    label("1", 74, 142, "#ffffff", 12); label("2", 90, 142, "#ffffff", 12); label("3", 108, 142, "#ffffff", 12)
    label("перемичка на 1-2", 330, 120, "#58a6ff", 13)
    label("прищепка — у слот «25xx», червоний провід до ніжки 1", 330, 70, "#e6edf3", 12)
   } else if (kind === "clip") {
    var cx = width / 2 - 90
    c.fillStyle = "#1c2733"; c.strokeStyle = "#5b6b7b"; c.lineWidth = 2
    c.beginPath(); c.rect(cx, 50, 180, 90); c.fill(); c.stroke()
    c.fillStyle = "#e6edf3"; c.fillText("25Q128", cx + 60, 100)
    for (var i = 0; i < 4; i++) {
     c.fillStyle = "#c9d1d9"
     c.fillRect(cx + 20 + i * 42, 30, 14, 20)   // pins 1…4 on top (pin 1 left)
     c.fillRect(cx + 20 + i * 42, 140, 14, 20)  // pins 8…5 below
    }
    c.fillStyle = "#e6edf3"; c.beginPath(); c.arc(cx + 18, 66, 6, 0, Math.PI * 2); c.fill()  // the dot / notch = pin 1
    c.fillStyle = "#9aa6b2"; c.fillText("виїмка / точка", cx + 30, 70)
    c.strokeStyle = "#f85149"; c.lineWidth = 4
    c.beginPath(); c.moveTo(cx + 27, 30); c.lineTo(cx + 27, 8); c.lineTo(cx - 40, 8); c.stroke()
    c.fillStyle = "#f85149"; c.fillText("червоний провід → ніжка 1 (біля точки)", Math.max(4, cx - 40), 185)
   }
  }
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   Text { text: "ПРОШИВКА БЕЗ МЕРЕЖІ"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { text: "Закрити"; flat: true; enabled: !(root.known && cameraFlash.busy); onClicked: root.closeRequested() }
  }
  Text {
   visible: root.known && cameraFlash.way === ""
   text: "Для камери SigmaStar SSC30KQ, яка ще не в мережі, має заводську прошивку або не запускається. Станція веде крок за кроком і перед записом зберігає рідну прошивку."
   color: theme.textDim; wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  // Choosing the way: what is plugged in is marked by itself.
  Repeater {
   model: root.known && cameraFlash.way === "" ? [
    {way: "uart", title: "Через USB-UART адаптер", text: "Для більшості випадків: заводська прошивка, зламана система, забутий пароль. Адаптер коштує близько 100 грн.",
     seen: root.known && cameraFlash.adapters.length ? "Бачу адаптер: " + cameraFlash.adapters[0].label : "Адаптер ще не вставлено"},
    {way: "clip", title: "Програматором CH341A з прищепкою", text: "Останній спосіб — для камери, яка зовсім не запускається.",
     seen: root.known && cameraFlash.programmerSeen ? "Бачу програматор CH341A" : "Програматор ще не вставлено"}
   ] : []
   Rectangle {
    required property var modelData
    objectName: "flashWay_" + modelData.way
    Layout.fillWidth: true
    implicitHeight: wayCol.implicitHeight + 24
    radius: 10; color: theme.surface2
    border.color: root.known && cameraFlash.suggestion === modelData.way ? theme.ok : theme.line
    border.width: root.known && cameraFlash.suggestion === modelData.way ? 2 : 1
    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: cameraFlash.begin(modelData.way) }
    ColumnLayout {
     id: wayCol
     anchors.fill: parent; anchors.margins: 12; spacing: 4
     Text { text: modelData.title + " ›"; color: theme.text; font.pixelSize: 16; font.bold: true }
     Text { text: modelData.text; color: theme.textDim; wrapMode: Text.Wrap; Layout.fillWidth: true }
     Text { text: modelData.seen; color: modelData.seen.indexOf("Бачу") === 0 ? theme.ok : theme.textDim; font.pixelSize: 12 }
    }
   }
  }

  // The steps: numbers on top, the current one below.
  Flow {
   visible: root.known && cameraFlash.way !== ""
   Layout.fillWidth: true
   spacing: 6
   Repeater {
    model: root.steps
    Rectangle {
     required property var modelData
     width: stepLabel.implicitWidth + 16; height: 24; radius: 12
     color: modelData.state === "active" ? theme.accent : (modelData.state === "done" ? theme.okTint : theme.surface2)
     Text { id: stepLabel; anchors.centerIn: parent; text: (modelData.state === "done" ? "✓ " : (modelData.index + 1) + " ") + (modelData.state === "active" ? modelData.title : ""); color: modelData.state === "active" ? theme.onAccent : theme.text; font.pixelSize: 12 }
    }
   }
  }

  Rectangle {
   objectName: "flashStep"
   visible: root.known && cameraFlash.way !== ""
   Layout.fillWidth: true
   implicitHeight: stepCol.implicitHeight + 28
   radius: 12; color: theme.surface2; border.color: theme.line
   ColumnLayout {
    id: stepCol
    anchors.fill: parent; anchors.margins: 14; spacing: 10
    Text { objectName: "flashStepTitle"; text: (cameraFlash.step + 1) + ". " + (root.cur.title || ""); color: theme.text; font.pixelSize: 18; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
    Text { text: root.cur.body || ""; color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true; lineHeight: 1.15 }
    WiringPicture {
     Layout.fillWidth: true
     visible: kind !== ""
     // One drawing for each step that needs hands (owner, 2.0.45 tests: the connections must be seen).
     kind: ({uart: {adapter: "adapter", wires: "uart", network: "network"}, clip: {need: "ch341a", driver: "ch341a", clip: "clip"}}[cameraFlash.way] || {})[root.cur.key] || ""
    }
    CheckBox {
     objectName: "flashVoltage"
     visible: root.cur.key === "voltage"
     text: "Зрозуміло, продовжити"
     checked: cameraFlash.voltageConfirmed
     onToggled: cameraFlash.confirmVoltage(checked)
    }
    Button { objectName: "flashDriver"; visible: root.cur.key === "driver"; text: "Поставити драйвер (CH341 від WCH)"; flat: true; onClicked: cameraFlash.openDriverTool() }
    ProgressBar {
     visible: cameraFlash.busy
     Layout.fillWidth: true
     indeterminate: cameraFlash.progress < 0
     value: Math.max(0, cameraFlash.progress)
    }
    Text {
     objectName: "flashMessage"
     visible: text !== ""
     text: cameraFlash.message
     color: cameraFlash.messageOk ? theme.ok : theme.bad
     font.pixelSize: 14; font.bold: !cameraFlash.messageOk; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     objectName: "flashSearch"
     visible: root.cur.key === "done"
     text: root.foundName !== "" ? "✓ Камеру знайдено й додано: " + root.foundName
          : (root.searching ? "Шукаю камеру в мережі… (спроба " + (root.tries + 1) + " з " + root.maxTries + ")"
          : "Камеру не знайдено. Перевірте, що вона ввімкнена й у тій самій мережі, що й комп’ютер, і натисніть «Шукати ще раз».")
     color: root.foundName !== "" ? theme.ok : (root.searching ? theme.textDim : theme.warn)
     font.pixelSize: 14; font.bold: root.foundName !== ""; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     visible: cameraFlash.backupPath !== ""
     text: "Рідна прошивка збережена на комп’ютері."
     color: theme.textDim; font.pixelSize: 12
     MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: cameraFlash.openBackupFolder() }
    }
    RowLayout {
     Layout.fillWidth: true
     Button { text: "‹ Назад"; flat: true; enabled: !cameraFlash.busy; onClicked: cameraFlash.back() }
     Item { Layout.fillWidth: true }
     Button {
      objectName: "flashNext"
      highlighted: true
      enabled: !cameraFlash.busy && !root.searching
      text: root.cur.key === "done" ? (root.foundName !== "" ? "Готово" : (root.searching ? "Шукаю…" : "Шукати ще раз")) : root.actionText(root.cur.key)
      onClicked: root.cur.key === "done" ? (root.foundName !== "" ? root.closeRequested() : root.startSearch()) : cameraFlash.next()
     }
    }
   }
  }

  // What the camera printed: for support, folded.
  Button {
   visible: root.known && cameraFlash.way === "uart" && cameraFlash.log !== ""
   flat: true; font.pixelSize: 12
   text: root.logOpen ? "Журнал камери ▾" : "Журнал камери ▸"
   onClicked: root.logOpen = !root.logOpen
  }
  ScrollView {
   visible: root.logOpen && root.known && cameraFlash.way === "uart"
   Layout.fillWidth: true
   Layout.preferredHeight: 160
   TextArea { readOnly: true; text: cameraFlash.log; font.family: theme.mono; font.pixelSize: 11; wrapMode: TextEdit.WrapAnywhere }
  }
  Item { Layout.fillHeight: true }
 }
}
