import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Everything the station is connected to, one line each, in plain words.
// Values come from live data only; what is not known is said so, never guessed.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openNetworkDetails()
 signal openStarlink()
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
  var parts = ["дані надходять"]
  if (telemetry.batteryVoltage) parts.push("АКБ " + Number(telemetry.batteryVoltage).toFixed(1) + " В")
  if (telemetry.satellites !== undefined && telemetry.satellites !== null) parts.push("супутників " + telemetry.satellites)
  return parts.join(" · ")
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
 component Row_: RowLayout {
  id: row
  property int order: 0
  property bool relevant: true
  readonly property bool ok: Qt.colorEqual(dot, root.green) || Qt.colorEqual(dot, root.grey)
  visible: relevant && (!ok || root.showOk)
  Layout.row: (ok ? 200 : 10) + order
  property string title: ""
  property string value: ""
  property string detail: ""
  property color dot: root.grey
  default property alias extra: slot.data
  Layout.fillWidth: true
  spacing: 12
  Rectangle { width: 12; height: 12; radius: 6; color: row.dot; Layout.alignment: Qt.AlignTop; Layout.topMargin: 5 }
  ColumnLayout {
   Layout.fillWidth: true
   spacing: 2
   Text { text: row.title; color: root.sub; font.pixelSize: 12 }
   Text { text: row.value; color: root.fg; font.pixelSize: 16; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
   Text { visible: row.detail !== ""; text: row.detail; color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
   Item { id: slot; Layout.fillWidth: true; implicitHeight: childrenRect.height; visible: children.length > 0 }
  }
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
   title: "Камера · " + (devicesModel.activeName || (typeof setupSim !== "undefined" && setupSim && setupSim.active ? "симуляція" : "не вибрана"))
   value: root.facts.summary || (linkMonitor.lost ? "немає кадрів " + linkMonitor.lostSeconds + " с · відновлюю" : "на зв’язку")
   detail: ""
   dot: root.video.streamId && !linkMonitor.lost && root.video.state === "playing" ? root.green : root.red
  }
  Row_ {
   order: 1
   objectName: "hardwareVideo"
   title: "Відео"
   value: root.videoValue2()
   detail: root.videoDetail()
   dot: root.video.streamId && !linkMonitor.lost && root.video.state === "playing" ? root.green : root.red
  }
  Row_ {
   order: 2
   objectName: "hardwareLink"
   title: "Канал зв’язку · " + root.kindLabel(root.kind)
   // A camera pushing to a static IP is not pinged: the video arriving is its answer.
   readonly property bool pushing: root.kind === "static" && linkDoctor.details.hasStream === true && !linkMonitor.lost
   value: pushing ? "камера надсилає відео" : (root.link.state === "available" && root.link.latencyMs !== null && root.link.latencyMs !== undefined ? "затримка " + root.link.label : (root.link.label || "немає даних"))
   dot: pushing ? root.green : root.stateColor(root.link.state)
   detail: root.streamText()
   LinkGraph { width: Math.min(parent.width, 480); height: 36; values: linkMonitor.history }
  }
  Row_ {
   order: 3
   objectName: "hardwareStarlinkDish"
   relevant: root.kind === "starlink" || starlinkDish.available
   title: "Антена Starlink на дроні"
   value: starlinkDish.available ? starlinkDish.status.stateText + " · " + starlinkDish.status.latencyMs + " мс · небо закрите на " + String(starlinkDish.status.obstructedPct).replace(".", ",") + "%" : (starlinkDish.reason || "дані ще не отримано")
   detail: starlinkDish.available && (starlinkDish.status.alerts || []).length ? "Увага: " + starlinkDish.status.alerts.join(", ") : (starlinkDish.lastOutageCause ? "Останній обрив: " + starlinkDish.lastOutageCause : "")
   dot: !starlinkDish.available ? root.grey : ((starlinkDish.status.alerts || []).length || starlinkDish.status.currentlyObstructed ? root.amber : root.green)
  }
  Row_ {
   order: 4
   objectName: "hardwareInternet"
   relevant: root.kind !== "" && root.kind !== "local"
   title: "Інтернет на цьому ПК"
   value: linkDoctor.details.internet === true ? "є" : (linkDoctor.details.internet === false ? "немає · перевірте роутер або провайдера" : "перевіряю…")
   dot: linkDoctor.details.internet === true ? root.green : (linkDoctor.details.internet === false ? root.red : root.amber)
  }
  Row_ {
   order: 5
   objectName: "hardwareCameraHealth"
   title: "Стан камери"
   value: cameraFeatures.healthText
   dot: (cameraFeatures.features.health || {}).videoService === false ? root.red : (((cameraFeatures.features.health || {}).tempC || 0) >= 90 ? root.amber : ((cameraFeatures.features.health || {}).videoService ? root.green : root.grey))
  }
  Row_ {
   order: 6
   objectName: "hardwareUsbVideo"
   title: "USB-відео на камері"
   value: cameraFeatures.usbText
   dot: (cameraFeatures.features.usb || {}).enabled ? root.green : ((cameraFeatures.features.usb || {}).device ? root.amber : root.grey)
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
   objectName: "hardwareController"
   title: "Пульт"
   value: controllerRuntime.summary || "немає даних"
   dot: root.controllerColor(controllerRuntime.health)
  }
  Row_ {
   order: 11
   objectName: "hardwareZeroTier"
   relevant: root.kind === "cloud"
   title: "ZeroTier на цьому ПК"
   value: connectionsRuntime.zerotierText || "немає даних"
   dot: connectionsRuntime.zerotierState === "ok" ? root.green : root.red
  }
  Row_ {
   order: 12
   objectName: "hardwareRecording"
   title: "Запис відео на цьому ПК"
   value: (dvrRuntime.recording ? "йде запис " + dvrRuntime.elapsedText : "запис вимкнено") + (dvrRuntime.freeSpaceText ? " · " + dvrRuntime.freeSpaceText : "")
   dot: dvrRuntime.lowSpace ? root.amber : (dvrRuntime.recording ? root.green : root.grey)
  }

  Button {
   objectName: "hardwareShowOk"
   Layout.row: 199
   flat: true
   visible: root.okCount() > 0
   text: root.showOk ? "Сховати справне ▾" : "Ще " + root.okCount() + " справні ▸"
   onClicked: root.showOk = !root.showOk
  }
  Item { Layout.row: 300; Layout.fillHeight: true }
  RowLayout {
   Layout.row: 301
   spacing: 8
   PrimaryButton { objectName: "hardwareCheckNow"; big: false; text: "Перевірити зараз"; onClicked: { connectionsRuntime.refresh(); if (typeof starlinkDish !== "undefined" && starlinkDish) starlinkDish.poll() } }
   Button { objectName: "hardwareStarlink"; visible: root.kind === "starlink"; text: "Starlink"; onClicked: root.openStarlink() }
   Button { objectName: "hardwareNetworkDetails"; text: "Мережа ПК детально"; onClicked: root.openNetworkDetails() }
  }
 }
 }
}
