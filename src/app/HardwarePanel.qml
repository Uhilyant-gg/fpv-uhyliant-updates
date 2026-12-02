import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Everything the station is connected to, one line each, in plain words.
// Values come from live data only; what is not known is said so, never guessed.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property var video: ({})
 property var telemetry: ({})
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 property color grey: theme.textDim

 readonly property string deviceId: devicesModel.activeId
 readonly property string kind: connectionsRuntime.selected[deviceId] || ""
 readonly property var link: (connectionsRuntime.statuses[deviceId] || {})[kind] || ({})
 readonly property var facts: connectionsRuntime.cameraFacts[deviceId] || ({})

 function kindLabel(key) {
  var types = connectionsRuntime.types
  for (var i = 0; i < types.length; i++) if (types[i].key === key) return types[i].label
  return "не вибрано"
 }
 function stateColor(state) { return state === "available" ? green : (state === "unavailable" ? red : amber) }
 function videoValue() {
  if (!video.streamId) return "немає потоку"
  if (linkMonitor.lost) return "немає кадрів " + linkMonitor.lostSeconds + " с · відновлюю"
  if (video.state !== "playing") return "підключення…"
  var size = video.width && video.height ? video.width + "×" + video.height : ""
  return [size, linkMonitor.fps + " к/с"].filter(function(p) { return p !== "" }).join(" · ")
 }
 function fcValue() {
  if (telemetry.connected !== true) return "немає даних від польотника"
  return "дані надходять" + (telemetry.provider && telemetry.provider !== "setup" ? " · " + telemetry.provider : "")
 }
 function streamText() {
  var d = linkDoctor.details
  if (!d.hasStream) return ""
  return "втрачено " + String(d.lossPct).replace(".", ",") + "% пакетів · нерівність " + Math.round(d.jitterMs) + " мс · " + (d.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" + (d.smoothingMs ? " · згладжування " + d.smoothingMs + " мс" : "")
 }
 function videoValue2() {
  var d = linkDoctor.details
  var parts = []
  var codec = d.codec || ({h265: "H.265", h264: "H.264"})[(root.facts.video || {}).codec] || ""
  if (codec) parts.push(codec)
  if (video.width && video.height) parts.push(video.width + "×" + video.height)
  else if (linkMonitor.frameSize) parts.push(linkMonitor.frameSize)
  if (linkMonitor.fps) parts.push(linkMonitor.fps + " к/с")
  if (d.hasStream) parts.push((d.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с")
  return parts.length ? parts.join(" · ") : "немає даних"
 }
 function videoDetail() {
  var d = linkDoctor.details
  var parts = []
  if (d.keyframeS) parts.push("повний кадр кожні " + String(d.keyframeS).replace(".", ",") + " с")
  var v = root.facts.video || {}
  var set = []
  if (v.size) set.push(v.size.replace("x", "×"))
  if (v.fps) set.push(v.fps + " к/с")
  if (v.bitrateKbps) set.push((v.bitrateKbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с")
  if (v.gopS) set.push("повний кадр кожні " + String(v.gopS).replace(".", ",") + " с")
  if (set.length) parts.push("у камері задано: " + set.join(", "))
  return parts.join(" · ")
 }
 function known(v) { return v !== undefined && v !== null && v !== "" && isFinite(Number(v)) && Number(v) >= 0 }
 function powerValue() {
  var t = telemetry, parts = []
  if (known(t.batteryVoltage) && Number(t.batteryVoltage) > 0) parts.push(Number(t.batteryVoltage).toFixed(1).replace(".", ",") + " В")
  if (known(t.current)) parts.push(Number(t.current).toFixed(1).replace(".", ",") + " А")
  if (known(t.batteryRemaining)) parts.push("залишок " + Math.round(t.batteryRemaining) + "%")
  return parts.length ? parts.join(" · ") : "польотник не надсилає дані батареї"
 }
 function gpsValue() {
  var t = telemetry
  if (t.gpsFix === undefined || t.gpsFix === null) return "польотник не надсилає дані GPS"
  var fix = Number(t.gpsFix), parts = [fix <= 1 ? "немає фіксу" : (fix === 2 ? "2D" : "3D-фікс")]
  if (known(t.satellites)) parts.push("супутників " + t.satellites)
  if (known(t.hdop)) parts.push("точність HDOP " + Number(t.hdop).toFixed(1).replace(".", ","))
  return parts.join(" · ")
 }
 // The camera's other streams (not the main one, not the map), with their window's frames per second.
 function otherStreams() {
  if (typeof extraWindows === "undefined" || !extraWindows) return []
  var wins = extraWindows.windows || [], out = []
  var list = extraWindows.sources || []
  for (var i = 0; i < list.length; i++) {
   var s = list[i]
   if (s.kind === "map") continue
   var w = s.slot >= 0 ? (wins[s.slot] || {}) : {}
   out.push({name: s.name, kind: s.kind, number: s.number, slot: s.slot, fps: w.fps || 0})
  }
  return out
 }
 // The capture card in a few words: its name and largest mode.
 function usbShort() {
  var usb = cameraFeatures.features.usb || {}
  if (!usb.device) return ""
  var modes = usb.modes || [], best = null
  for (var i = 0; i < modes.length; i++) {
   var m = modes[i], px = String(m.size).split("x").reduce(function(a, b) { return a * Number(b) }, 1)
   if (!best || px > best.px) best = {px: px, text: String(m.size).replace("x", "×") + " " + m.fps + " к/с"}
  }
  return usb.device + (best ? " · до " + best.text : "")
 }
 function controllerColor(health) { return health === "ready" ? green : (health === "problem" ? red : (health === "attention" ? amber : grey)) }

 property bool showOk: false
 function problemCount() {
  var n = 0
  for (var i = 0; i < hwColumn.children.length; i++) {
   var c = hwColumn.children[i]
   if (c.relevant === true && c.ok === false) n++
  }
  return n
 }
 // How many lines are fine (folded under «Ще N справні»).
 function okCount() {
  var n = 0
  for (var i = 0; i < hwColumn.children.length; i++) {
   var c = hwColumn.children[i]
   if (c.relevant === true && c.ok === true) n++
  }
  return n
 }
 // A diagnostic panel (owner decision): what does not work comes first, in words; what works folds away.
 component Row_: HealthRow {
  property int order: 0
  property bool relevant: true
  readonly property bool ok: Qt.colorEqual(dot, root.green) || Qt.colorEqual(dot, root.grey)
  visible: relevant && (!ok || root.showOk)
  property int sub: 0
  Layout.row: (ok ? 1000 : 100) + order * 10 + sub
  dot: root.grey
 }

 // Scrolls when the rows (and the flight-controller settings) are taller than the window.
 Flickable {
  id: hwScroll
  anchors.fill: parent
  contentHeight: hwColumn.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: hwScroll.contentHeight > hwScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
 GridLayout {
  id: hwColumn
  width: hwScroll.width - 12
  columns: 1
  rowSpacing: 14

  RowLayout {
   Layout.row: 0
   Layout.fillWidth: true
   Text { text: "ОБЛАДНАННЯ"; color: root.fg; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "closeHardware"; text: "Закрити"; onClicked: root.closeRequested() }
  }
  Text {
   Layout.row: 1
   objectName: "hardwareSummary"
   text: hwColumn.children.length && root.okCount() >= 0 && root.problemCount() === 0
     ? "Усе працює. Станція перевіряє обладнання сама, постійно."
     : "Що не працює — зверху. Станція вже пробує відновити сама; кнопка є лише там, де потрібні ви."
   color: root.sub; wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  Row_ {
   order: 0
   objectName: "hardwareCamera"
   title: "Кам 1 · " + (root.facts.summary || devicesModel.activeName || (typeof setupSim !== "undefined" && setupSim && setupSim.active ? "симуляція" : "камера не вибрана"))
   value: linkMonitor.lost ? "немає кадрів " + linkMonitor.lostSeconds + " с · відновлюю" : root.videoValue2()
   detail: root.videoDetail()
   dot: root.video.streamId && !linkMonitor.lost && root.video.state === "playing" ? root.green : root.red
  }
  // Every other stream of the camera (Кам 2: the thermal camera on its USB capture card...).
  Repeater {
   model: root.otherStreams()
   Row_ {
    required property var modelData
    order: 1
    sub: index
    required property int index
    objectName: "hardwareStream" + modelData.number
    readonly property string usb: modelData.kind === "thermal" ? root.usbShort() : ""
    title: modelData.name + (modelData.kind === "thermal" && usb.indexOf("тепловіз") < 0 ? " · тепловізор" : "") + (usb ? " · " + usb : "")
    value: modelData.slot < 0 ? "на паузі · відкрийте у вікні з бічної панелі" : (modelData.fps > 0 ? modelData.fps + " к/с" : "підключення…")
    detail: modelData.kind === "thermal" ? cameraFeatures.usbText : ""
    dot: modelData.slot < 0 ? root.grey : (modelData.fps > 0 ? root.green : root.amber)
   }
  }
  Row_ {
   order: 2
   objectName: "hardwareCameraHealth"
   title: "Стан камери"
   value: cameraFeatures.healthText
   dot: (cameraFeatures.features.health || {}).videoService === false ? root.red : (((cameraFeatures.features.health || {}).tempC || 0) >= 90 ? root.amber : ((cameraFeatures.features.health || {}).videoService ? root.green : root.grey))
  }
  Row_ {
   order: 3
   objectName: "hardwareUsbVideo"
   // Only while the USB video is not working: once it is, it is the stream line above.
   relevant: !(cameraFeatures.features.usb || {}).enabled
   title: "USB-відео на камері"
   value: cameraFeatures.usbText
   dot: (cameraFeatures.features.usb || {}).device ? root.amber : root.grey
  }
  Row_ {
   order: 7
   objectName: "hardwareAudio"
   title: "Звук з камери"
   value: cameraAudio.text
   dot: cameraAudio.playing ? root.green : (cameraFeatures.micEnabled ? root.amber : root.grey)
  }
  Row_ {
   order: 8
   objectName: "hardwareFcLink"
   title: "Польотник через камеру"
   value: fcLink.text
   detail: "Станція сама знаходить порт, протокол і швидкість (лише коли дрон не заармлено). За потреби задайте вручну."
   dot: fcLink.streaming ? root.green : (fcLink.text.indexOf("не знайдено") >= 0 ? root.amber : root.grey)
   ColumnLayout {
    width: parent.width
    spacing: 6
    RowLayout {
     spacing: 8
     Button { objectName: "fcLinkSearch"; text: "Шукати знову"; onClicked: fcLink.search() }
     Button { objectName: "fcLinkManualToggle"; text: manualBox.visible ? "Сховати ручні" : "Вручну…"; onClicked: manualBox.visible = !manualBox.visible }
     Button { objectName: "fcUartAudit"; text: fcLink.auditBusy ? "Перевіряю…" : "Перевірити UART"; enabled: !fcLink.auditBusy; onClicked: fcLink.auditUarts() }
    }
    Text {
     objectName: "fcUartAuditResult"
     visible: fcLink.uartAuditText !== ""
     text: fcLink.uartAuditText
     color: root.sub
     font.pixelSize: 12
     wrapMode: Text.WordWrap
     Layout.fillWidth: true
    }
    RowLayout {
     id: manualBox
     visible: false
     spacing: 6
     ComboBox {
      id: fcPort
      objectName: "fcLinkPort"
      model: ["Авто"].concat(fcLink.ports.map(function(p) { return p.replace("/dev/", "") }))
      currentIndex: Math.max(0, model.indexOf((fcLink.manual.port || "").replace("/dev/", "")))
      Layout.preferredWidth: 120
     }
     ComboBox {
      id: fcBaud
      objectName: "fcLinkBaud"
      model: ["Авто"].concat(fcLink.bauds.map(function(b) { return String(b) }))
      currentIndex: Math.max(0, model.indexOf(String(fcLink.manual.baud || "")))
      Layout.preferredWidth: 110
     }
     ComboBox {
      id: fcProtocol
      objectName: "fcLinkProtocol"
      model: ["Авто", "MAVLink", "MSP", "CRSF"]
      currentIndex: Math.max(0, model.indexOf(fcLink.manual.protocol || ""))
      Layout.preferredWidth: 110
     }
     Button {
      objectName: "fcLinkApply"
      text: "Застосувати"
      onClicked: fcLink.setManual(fcPort.currentIndex > 0 ? "/dev/" + fcPort.currentText : "",
                                  fcBaud.currentIndex > 0 ? Number(fcBaud.currentText) : 0,
                                  fcProtocol.currentIndex > 0 ? fcProtocol.currentText : "")
     }
    }
   }
  }
  Row_ {
   order: 9
   objectName: "hardwareFlightController"
   title: "Польотний контролер"
   value: root.fcValue()
   dot: root.telemetry.connected === true ? root.green : root.red
  }
  Row_ {
   order: 10
   objectName: "hardwarePower"
   relevant: root.telemetry.connected === true
   title: "Живлення дрона"
   value: root.powerValue()
   dot: root.telemetry.batteryVoltage ? (root.telemetry.batteryRemaining !== undefined && root.telemetry.batteryRemaining !== null && root.telemetry.batteryRemaining >= 0 && root.telemetry.batteryRemaining < 20 ? root.amber : root.green) : root.grey
  }
  Row_ {
   order: 11
   objectName: "hardwareGps"
   relevant: root.telemetry.connected === true
   title: "GPS дрона"
   value: root.gpsValue()
   dot: root.telemetry.gpsFix === undefined || root.telemetry.gpsFix === null ? root.grey : (Number(root.telemetry.gpsFix) >= 3 ? root.green : root.amber)
  }
  Row_ {
   order: 12
   objectName: "hardwareController"
   title: "Пульт"
   value: controllerRuntime.summary || "немає даних"
   dot: root.controllerColor(controllerRuntime.health)
  }
  Row_ {
   order: 13
   objectName: "hardwareRecording"
   title: "Запис відео на цьому ПК"
   value: (dvrRuntime.recording ? "йде запис " + dvrRuntime.elapsedText : "запис вимкнено") + (dvrRuntime.freeSpaceText ? " · " + dvrRuntime.freeSpaceText : "")
   dot: dvrRuntime.lowSpace ? root.amber : (dvrRuntime.recording ? root.green : root.grey)
  }

  Button {
   objectName: "hardwareShowOk"
   Layout.row: 999
   flat: true
   visible: root.okCount() > 0
   text: root.showOk ? "Сховати справне ▾" : "Ще " + root.okCount() + " справні ▸"
   onClicked: root.showOk = !root.showOk
  }
  Item { Layout.row: 3000; Layout.fillHeight: true }
  RowLayout {
   Layout.row: 3001
   spacing: 8
   PrimaryButton { objectName: "hardwareCheckNow"; big: false; text: "Перевірити зараз"; onClicked: connectionsRuntime.refresh() }
  }
 }
 }
}
