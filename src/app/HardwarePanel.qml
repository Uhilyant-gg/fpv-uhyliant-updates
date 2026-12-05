import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The hardware only (owner, 2026-12-02; the network and the link are in «Зв’язок»): the camera, the
// drone, the station, one line each, what does not work first in its group, in plain words.
// Values come from live data only; what is not known is said so, never guessed.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openPreflight()
 signal openFirmwareFor(string deviceId)
 // The camera check report before / after a firmware update (was under «Діагностика», owner 2.0.46 tests).
 signal openCameraReport()
 property var video: ({})
 property var telemetry: ({})
 property bool confirmReboot: false
 // Owner, 2.0.43 tests: in the simulation the buttons answer with a plain line instead of staying dead.
 readonly property bool sim: typeof setupSim !== "undefined" && setupSim !== null && setupSim.active
 property string simNote: ""
 onSimChanged: simNote = ""
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 property color grey: theme.textDim

 readonly property string deviceId: sim ? "" : devicesModel.activeId  // the simulated camera's id is ""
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
 // The flight controller's data arrive now (not only the old ones kept: «Обрив телеметрії» in the simulation).
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale"
 function fcValue() {
  if (telemetry.connected === true && telemetry.health === "stale") return "дані не оновлюються"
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
  if (known(t.cellVoltage) && Number(t.cellVoltage) > 0) parts.push(Number(t.cellVoltage).toFixed(2).replace(".", ",") + " В/банку" + (known(t.cellCount) && t.cellCount > 0 ? " (" + t.cellCount + "S)" : ""))
  if (known(t.current)) parts.push(Number(t.current).toFixed(1).replace(".", ",") + " А")
  if (known(t.consumedMah)) parts.push("спожито " + Math.round(t.consumedMah) + " мА·год")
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
  // In the simulation the frames follow the stream's preset and the scenarios, as on the flight bar.
  var sim = root.sim ? setupSim.streams : null
  for (var i = 0; i < list.length; i++) {
   var s = list[i]
   if (s.kind === "map") continue
   var w = s.slot >= 0 ? (wins[s.slot] || {}) : {}
   var simmed = sim && s.slot >= 0 ? sim[String(s.channel)] : null
   out.push({name: s.name, kind: s.kind, number: s.number, slot: s.slot, fps: simmed ? simmed.fps : (w.fps || 0)})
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

 // A dot is a problem when it is red or amber; green and grey are fine or simply not used.
 function bad(c) { return Qt.colorEqual(c, root.red) || Qt.colorEqual(c, root.amber) }
 readonly property var health: cameraFeatures.features.health || ({})
 readonly property bool guardKnown: typeof cameraGuard !== "undefined" && cameraGuard !== null
 function tempColor() {
  if (root.health.videoService === false) return root.red
  var t = root.health.tempC
  if (t === undefined || t === null) return root.health.videoService ? root.green : root.grey
  return t >= 90 ? root.red : (t >= 75 ? root.amber : root.green)
 }
 function powerColor() {
  var t = root.telemetry
  if (!known(t.batteryVoltage) || Number(t.batteryVoltage) <= 0) return root.grey
  var cell = known(t.cellVoltage) ? Number(t.cellVoltage) : -1, left = known(t.batteryRemaining) ? Number(t.batteryRemaining) : -1
  if ((cell > 0 && cell < 3.3) || (left >= 0 && left < 10)) return root.red
  if ((cell > 0 && cell < 3.5) || (left >= 0 && left < 20)) return root.amber
  return root.green
 }
 readonly property int problems: [camLine.dot, healthLine.dot, usbLine.visible ? usbLine.dot : root.grey, audioLine.dot, fcLinkLine.dot, fcLine.dot,
   powerLine.visible ? powerLine.dot : root.grey, gpsLine.visible ? gpsLine.dot : root.grey, controllerLine.dot, recLine.dot].filter(bad).length
   + streamRepeater.badCount

 // One group: its name, then its lines, what does not work first.
 component Group: ColumnLayout {
  property string name: ""
  default property alias lines: grid.data
  // The group's actions as plain buttons under its lines (owner, 2.0.45 tests: no hidden «⋯»).
  property alias actions: actionRow.data
  property alias afterActions: afterRow.data
  Layout.fillWidth: true
  spacing: 4
  Text { text: parent.name; color: root.sub; font.pixelSize: 12; font.bold: true; font.capitalization: Font.AllUppercase; Layout.topMargin: 6 }
  GridLayout { id: grid; Layout.fillWidth: true; columns: 1; rowSpacing: 6 }
  Flow { id: actionRow; Layout.fillWidth: true; Layout.topMargin: 4; Layout.leftMargin: 18; spacing: 8; visible: children.length > 0 }
  ColumnLayout { id: afterRow; Layout.fillWidth: true; Layout.leftMargin: 18; spacing: 4; visible: children.length > 0 }
 }
 component Line_: CompactLine {
  property int order: 0
  Layout.row: (root.bad(dot) ? 0 : 100) + order
  titleWidth: 120
 }

 Flickable {
  id: hwScroll
  anchors.fill: parent
  contentHeight: hwColumn.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: hwScroll.contentHeight > hwScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
 ColumnLayout {
  id: hwColumn
  width: hwScroll.width - theme.scrollGutter
  spacing: 6

  RowLayout {
   Layout.fillWidth: true
   Text { text: "ОБЛАДНАННЯ"; color: root.fg; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   // «Підготовка до польоту» lives here since the flight-screen menu is gone (owner, 2026-12-02).
   Button { objectName: "hardwarePreflight"; text: "✓ Підготовка до польоту"; onClicked: root.openPreflight() }
   Button { objectName: "closeHardware"; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
  }
  Text {
   objectName: "hardwareSummary"
   text: root.problems === 0 ? "Усе працює. Станція перевіряє обладнання сама, постійно."
     : "Що не працює — зверху в своїй групі. Станція вже пробує відновити сама."
   color: root.sub; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  Group {
   name: "Камера"
   Line_ {
    id: camLine
    order: 0
    objectName: "hardwareCamera"
    title: "Кам 1"
    value: linkMonitor.lost ? "немає кадрів " + linkMonitor.lostSeconds + " с · відновлюю" : root.videoValue2()
    detail: [root.facts.summary || devicesModel.activeName || (typeof setupSim !== "undefined" && setupSim && setupSim.active ? "симуляція" : ""), root.videoDetail()].filter(function(p) { return p }).join(" · ")
    dot: root.video.streamId && !linkMonitor.lost && root.video.state === "playing" ? root.green : root.red
   }
   // Every other stream of the camera (Кам 2: the thermal camera on its USB capture card...).
   Repeater {
    id: streamRepeater
    model: root.otherStreams()
    readonly property int badCount: { var n = 0; for (var i = 0; i < count; i++) { var it = itemAt(i); if (it && root.bad(it.dot)) n++ } return n }
    Line_ {
     required property var modelData
     required property int index
     order: 1 + index
     objectName: "hardwareStream" + modelData.number
     readonly property string usb: modelData.kind === "thermal" ? root.usbShort() : ""
     title: modelData.name + (modelData.kind === "thermal" ? " · тепловізор" : "")
     value: (modelData.slot < 0 ? "на паузі" : (modelData.fps > 0 ? modelData.fps + " к/с" : "підключення…")) + (usb ? " · " + usb : "")
     detail: modelData.kind === "thermal" ? cameraFeatures.usbText : ""
     dot: modelData.slot < 0 ? root.grey : (modelData.fps > 0 ? root.green : root.amber)
    }
   }
   Line_ {
    id: healthLine
    order: 20
    objectName: "hardwareCameraHealth"
    title: "Стан камери"
    value: cameraFeatures.healthText
    detail: root.health.tempC !== undefined && root.health.tempC !== null ? "Чип до 75 °C — добре, 75–90 °C — гарячий, від 90 °C — перегрів: камера може пригальмовувати або перезапуститися." : ""
    dot: root.tempColor()
    below: [
     Text {
      objectName: "cameraCheckResult"
      visible: root.guardKnown && (cameraGuard.reportText !== "" || cameraGuard.message !== "")
      text: !root.guardKnown ? "" : [cameraGuard.reportText, cameraGuard.message].filter(function (t) { return t !== "" }).join(" · ")
      color: root.guardKnown && cameraGuard.reportText.indexOf("⚠") === 0 ? root.amber : root.sub
      font.pixelSize: 12; wrapMode: Text.WordWrap
      Layout.fillWidth: true
     },
     Repeater {
      model: root.guardKnown ? cameraGuard.report : []
      Text {
       objectName: "cameraCheckLine"
       text: (modelData.ok === false ? "⚠ " : (modelData.ok ? "✓ " : "? ")) + modelData.name + ": " + modelData.text
       color: modelData.ok === false ? root.amber : root.sub
       font.pixelSize: 12
      }
     }
    ]
   }
   Line_ {
    id: usbLine
    order: 21
    objectName: "hardwareUsbVideo"
    // Only while the USB video is not working: once it is, it is the stream line above.
    visible: !(cameraFeatures.features.usb || {}).enabled && !!(cameraFeatures.features.usb || {}).device
    title: "USB-відео"
    value: cameraFeatures.usbText
    dot: root.amber
   }
   // R2 idea 6 (owner, 2026-12-04): the camera's software follows the station. Our add-ons on the camera are
   // brought up to the station's version by the station itself on the ground; the OpenIPC firmware by one press.
   Line_ {
    id: softwareLine
    order: 23
    objectName: "hardwareCameraSoftware"
    readonly property string firmware: [root.facts.firmware, root.facts.variant, root.facts.version].filter(function(p) { return p }).join(" ")
    title: "ПЗ камери"
    value: firmware || "версію ще не прочитано"
    detail: "Наші доповнення на камері (сторож, агент) станція оновлює сама до своєї версії — лише на землі. Застарілу прошивку OpenIPC станція не пускає в політ і пропонує оновити в «Підготовці до польоту»; новішу — кнопкою «Оновити» на картці камери на головному екрані."
    dot: firmware ? root.green : root.grey
   }
   // Our agent on the camera (P0.12 step 1): it sends the camera's status 2×/s; the station starts it by itself.
   Line_ {
    id: agentLine
    order: 24
    objectName: "hardwareCameraAgent"
    readonly property string state: typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.agentText : ""
    visible: state !== ""
    title: "Агент камери"
    value: state
    detail: "Наша маленька програма на камері: двічі на секунду шле станції температуру, навантаження й бітрейт. Станція ставить і запускає її сама. Дроном вона керує лише тоді, коли ви ввімкнули «Керування дроном через станцію» в «Пульті»."
    dot: state.indexOf("працює") === 0 ? root.green : (state === "не відповідає" ? root.amber : root.grey)
   }
   // «Підготовка камери» (camera_prepare): what the station put on this camera after flashing.
   Line_ {
    objectName: "hardwareCameraPrepare"
    order: 25
    readonly property bool known: !root.sim && typeof cameraPrepare !== "undefined" && cameraPrepare !== null && root.deviceId !== ""
    readonly property var p: known ? (cameraPrepare.states, cameraPrepare.preparedFor(root.deviceId)) : ({})
    readonly property string busyText: known ? (cameraPrepare.states, cameraPrepare.stateText(root.deviceId)) : ""
    function mark(ok) { return ok ? "✓" : "✗" }
    visible: known
    title: "Підготовка"
    value: busyText !== "" ? busyText : (p.v ? ["пароль " + (p.password === "group" ? "групи" : mark(p.password === "own")), "агент " + mark(p.agent), "сторож " + mark(p.guard), "забування " + mark(p.guard), "відео " + mark(p.video)].join(" · ") : "ще не підготовлено")
    detail: "Після прошивки станція сама ставить на камеру власний пароль, агента, сторожа й «забування після вимкнення», перевіряє відео й додає камеру на головний екран. «Підготувати ще раз» робить це знову."
    dot: busyText !== "" ? root.amber : (p.v ? root.green : root.grey)
   }
   Line_ {
    id: audioLine
    order: 22
    objectName: "hardwareAudio"
    title: "Звук"
    // In the simulation: the sound panel's simulated controls (nothing plays).
    value: root.sim ? setupSim.audioText : cameraAudio.text
    dot: root.sim ? (setupSim.audioPlaying ? root.green : (setupSim.audio.mic === true ? root.amber : root.grey)) : (cameraAudio.playing ? root.green : (cameraFeatures.micEnabled ? root.amber : root.grey))
   }

   actions: [
    Button {
     objectName: "cameraCheck"
     visible: root.guardKnown
     text: root.guardKnown && cameraGuard.busy ? "Перевіряю…" : "Перевірити камеру"
     enabled: root.guardKnown && !cameraGuard.busy
     onClicked: cameraGuard.check()
     HoverHint { text: "Прочитати з камери прошивку, вільне місце, відеосервіс, сторожа, пам’ять і температуру. Нічого не змінює." }
    },
    Button {
     objectName: "hardwareCameraReport"
     visible: !root.sim
     text: "Звіт до й після прошивки"
     onClicked: root.openCameraReport()
     HoverHint { text: "Зберегти звіт про камеру до прошивки й після неї (для перевірки оновлення на справжньому обладнанні)." }
    },
    Button {
     objectName: "hardwarePrepareAgain"
     visible: !root.sim && typeof cameraPrepare !== "undefined" && cameraPrepare !== null && root.deviceId !== ""
     enabled: root.telemetry.armed !== true
     text: "Підготувати ще раз"
     onClicked: cameraPrepare.again(root.deviceId)
     HoverHint { text: "Знову поставити на камеру пароль, агента й сторожа та перевірити відео. Лише на землі." }
    },
    // Restart the device (owner, 2026-12-03): now the camera, later the Raspberry Pi too. Asks first;
    // never while the drone is armed or its state is unknown.
    Button {
     objectName: "hardwareReboot"
     readonly property bool armed: root.telemetry.armed !== false  // unknown = maybe in the air
     visible: !root.confirmReboot
     text: "⟳ Перезавантажити камеру"
     enabled: root.sim || (root.guardKnown && !cameraGuard.busy && !armed)
     onClicked: { root.simNote = ""; root.confirmReboot = true }
     HoverHint { text: root.sim ? "У симуляції камера не перезавантажується: кнопка лише показує, як це буде." : parent.armed ? (root.telemetry.armed === true ? "Дрон заармлено: перезавантаження лише на землі." : "Станція не знає, чи дрон заармлено (немає телеметрії польотника): перезавантаження лише на землі.") : "Камера перезапуститься; відео й телеметрія зникнуть приблизно на хвилину." }
    }
   ]
   afterActions: [
    RowLayout {
     objectName: "hardwareRebootRow"
     visible: root.confirmReboot
     Layout.fillWidth: true
     spacing: 8
     Text { text: "Відео зникне приблизно на хвилину. Перезавантажити?"; color: root.amber; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
     Button { objectName: "hardwareRebootYes"; text: "Так"; highlighted: true; onClicked: { root.confirmReboot = false; if (root.sim) root.simNote = "У симуляції камера не перезавантажується: це лише показ."; else cameraGuard.reboot() } }
     Button { text: "Скасувати"; flat: true; onClicked: root.confirmReboot = false }
    },
    Text { objectName: "hardwareSimNote"; visible: root.simNote !== ""; text: root.simNote; color: root.amber; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
   ]
  }

  Group {
   name: "Дрон"
   Line_ {
    id: fcLinkLine
    order: 0
    objectName: "hardwareFcLink"
    title: "Порт польотника"
    value: fcLink.text
    detail: "Станція сама знаходить порт, протокол і швидкість і шукає знову, поки не знайде (лише коли дрон не заармлено)."
    dot: fcLink.streaming ? root.green : (fcLink.text.indexOf("не знайдено") >= 0 ? root.amber : root.grey)
    below: [
     // The flight controller as a port on this PC (owner, 2026-12-03): configurators connect here.
     Text {
      objectName: "fcPortBridge"
      visible: fcLink.streaming && typeof fcPortBridge !== "undefined" && fcPortBridge !== null
      text: visible ? "На цьому ПК: " + fcPortBridge.text + " (налаштовуйте лише на землі)" : ""
      color: root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap
      Layout.fillWidth: true
     },
     Text {
      objectName: "fcUartAuditResult"
      visible: fcLink.uartAuditText !== ""
      text: fcLink.uartAuditText
      color: root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap
      Layout.fillWidth: true
     },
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
    ]
   }
   Line_ {
    id: fcLine
    order: 1
    objectName: "hardwareFlightController"
    title: "Польотник"
    value: root.fcValue()
    dot: root.fcLive ? root.green : root.red
   }
   Line_ {
    id: powerLine
    order: 2
    objectName: "hardwarePower"
    visible: root.fcLive
    title: "Живлення"
    value: root.powerValue()
    detail: "Банка: до 3,5 В — добре, 3,3–3,5 В — жовтий, нижче 3,3 В — червоний. Що польотник не надсилає, не показується."
    dot: root.powerColor()
   }
   Line_ {
    id: gpsLine
    order: 3
    objectName: "hardwareGps"
    visible: root.fcLive
    title: "GPS дрона"
    value: root.gpsValue()
    dot: root.telemetry.gpsFix === undefined || root.telemetry.gpsFix === null ? root.grey : (Number(root.telemetry.gpsFix) >= 3 ? root.green : root.amber)
   }

   actions: [
    Button {
     objectName: "fcUartAudit"
     text: fcLink.auditBusy ? "Перевіряю UART…" : "Перевірити UART"
     enabled: !fcLink.auditBusy
     onClicked: fcLink.auditUarts()
     HoverHint { text: "Подивитися, що підключено до кожного порту камери (лише читає, лише на землі)." }
    },
    Button {
     objectName: "fcLinkManualToggle"
     text: manualBox.visible ? "Сховати ручне налаштування" : "Задати порт вручну…"
     onClicked: manualBox.visible = !manualBox.visible
     HoverHint { text: "Потрібно рідко: станція знаходить порт сама. Тут можна задати порт, швидкість і протокол самому." }
    }
   ]
  }

  Group {
   name: "Станція"
   Line_ {
    id: controllerLine
    order: 0
    objectName: "hardwareController"
    title: "Пульт"
    value: controllerRuntime.summary || "немає даних"
    dot: root.controllerColor(controllerRuntime.health)
   }
   Line_ {
    id: recLine
    order: 1
    objectName: "hardwareRecording"
    title: "Запис на ПК"
    value: (dvrRuntime.recording ? "йде запис " + dvrRuntime.elapsedText : "запис вимкнено") + (dvrRuntime.freeSpaceText ? " · " + dvrRuntime.freeSpaceText : "")
    dot: dvrRuntime.lowSpace ? root.amber : (dvrRuntime.recording ? root.green : root.grey)
   }
  }

 }
 }
}
