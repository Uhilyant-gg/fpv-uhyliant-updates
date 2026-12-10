import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The hardware only (owner, 2026-12-02; the network and the link are in «Зв’язок»): the camera, the
// drone, the station, one line each, what does not work first in its group, in plain words.
// Values come from live data only; what is not known is said so, never guessed.
// State only, no action buttons (owner, 2026-12-05 «менше кнопок»): checking, preparing, restarting the camera
// and the flight controller's port are in the camera's ⚙ on the home screen («Обслуговування»).
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openController()  // «Пульт» is a line here; its «Налаштувати» opens the sticks and switches
 property var video: ({})
 property string decoder: ""  // who decodes the main video: "gpu" / "cpu" (LowLatencyPlayer.decoder)
 property var telemetry: ({})
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 property color grey: theme.textDim
 // The same verdicts as the flight bar's «Обладнання» (owner, 2026-12-05: the bar said «усе працює» over a red line).
 HardwareCheck { id: check; video: root.video; telemetry: root.telemetry }
 function dotOf(l) { return check.color(l.level, theme) }

 readonly property string deviceId: devicesModel.activeId
 readonly property string kind: connectionsRuntime.selected[deviceId] || ""
 readonly property var link: (connectionsRuntime.statuses[deviceId] || {})[kind] || ({})
 readonly property var facts: connectionsRuntime.cameraFacts[deviceId] || ({})

 // «Пульт» unfolded: the radio's channels are read only while it is open (as in the «Пульт» window).
 readonly property bool hasActions: typeof controllerActions !== "undefined" && controllerActions !== null
 property bool controllerWatched: false
 function watchController(on) {
  if (!hasActions || on === controllerWatched) return
  controllerWatched = on
  controllerActions.setWatching(on)
 }
 Component.onDestruction: watchController(false)
 function controllerInfo() {
  if (!hasActions) return ["немає даних"]
  var via = controllerActions.via || ""
  var count = (controllerActions.channels || []).length
  var lines = [via === "script" ? "Підключення: наш скрипт uhpult (USB Serial), станція бачить усі канали"
                : via === "joystick" ? "Підключення: як джойстик (видно лише частину каналів)"
                : "Підключення: пульт не видно"]
  lines.push("Каналів: " + (via === "" ? "—" : count))
  var acts = controllerActions.actions || []
  var set = []
  for (var i = 0; i < acts.length; i++)
   if (acts[i].assigned) set.push(acts[i].name + " — канал " + (acts[i].channel + 1))
  lines.push(set.length ? "Перемикачі: " + set.join("; ") : "Перемикачі: жоден не призначено")
  return lines
 }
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
 // The flight controller's data arrive now (not only the old ones kept).
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale"
 // Seen in this flight and then lost = a fault (red); never seen = a warning only (owner, 2026-12-05: a camera
 // without a flight controller flies, «якщо польотника не бачить то попередження»).
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 function fcValue() {
  if (telemetry.connected === true && telemetry.health === "stale") return "дані не оновлюються"
  if (telemetry.connected !== true) return root.fcSeen ? "немає даних від польотника" : "польотник не видно · політ без телеметрії"
  return "дані надходять" + (telemetry.provider && telemetry.provider !== "setup" ? " · " + telemetry.provider : "")
 }
 function streamText() {
  var d = linkDoctor.details
  if (!d.hasStream) return ""
  return "втрачено " + String(d.lossPct).replace(".", ",") + "% пакетів · нерівність " + Math.round(d.jitterMs) + " мс · " + (d.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" + (d.smoothingMs ? " · згладжування " + d.smoothingMs + " мс" : "") + (d.hiddenFrames ? " · сховано битих кадрів " + d.hiddenFrames + " (пауза " + Math.round(d.frozenMs) + " мс)" : "")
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
  var how = root.decodeText()
  if (how && parts.length) parts.push(how)
  return parts.length ? parts.join(" · ") : "немає даних"
 }
 // Who decodes the video and whether «Чіткість відео» enlarges/sharpens it (owner, 2026-12-06).
 function decodeText() {
  if (!root.decoder) return ""
  var sharp = typeof station !== "undefined" && station && station.videoSharpen === true
  return (root.decoder === "gpu" ? "відеокарта" : "процесор") + (sharp ? " · чіткість ↑" : "")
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
 // A dot is a problem when it is red or amber; green and grey are fine or simply not used.
 function bad(c) { return Qt.colorEqual(c, root.red) || Qt.colorEqual(c, root.amber) }
 readonly property var health: cameraFeatures.features.health || ({})

 // One group: its name, then its lines, what does not work first.
 component Group: ColumnLayout {
  property string name: ""
  default property alias lines: grid.data
  Layout.fillWidth: true
  spacing: 4
  Text { text: parent.name; color: root.sub; font.pixelSize: 12; font.bold: true; font.capitalization: Font.AllUppercase; Layout.topMargin: 6 }
  GridLayout { id: grid; Layout.fillWidth: true; columns: 1; rowSpacing: 6 }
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
   Button { objectName: "closeHardware"; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
  }
  Text {
   objectName: "hardwareSummary"
   text: check.setup ? "Налаштування екрана: дрона немає, тому камера й польотник не перевіряються."
     : (check.level === "ready" ? "Усе працює. Станція перевіряє обладнання сама, постійно."
     : (check.level === "unknown" ? "Проблем не видно, але ще не все перевірено (сірі рядки)."
     : "Що не працює — зверху в своїй групі. Станція вже пробує відновити сама."))
   color: root.sub; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  // «ARM заборонено» (arm_block.py): the whole reason first, red (owner 2026-12-09: the bar was red and nothing here
  // said why). The reason may be on «Зв’язок» (link test, Starlink), the battery, «Підготовка» or the video.
  Rectangle {
   id: armBox
   objectName: "hardwareArmBlock"
   readonly property string reason: typeof armBlock !== "undefined" && armBlock !== null ? armBlock.reason : ""
   readonly property bool held: typeof cameraAgent !== "undefined" && cameraAgent !== null && cameraAgent.enabled === true
   visible: reason !== "" && !check.setup
   Layout.fillWidth: true
   implicitHeight: armCol.implicitHeight + 16
   radius: 8; color: theme.badTint; border.color: root.red
   ColumnLayout {
    id: armCol
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
    spacing: 3
    Text { objectName: "hardwareArmBlockText"; text: "ARM заборонено: " + armBox.reason; color: root.red; font.pixelSize: 14; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
    Text {
     text: (armBox.held ? "Станція тримає тумблер ARM (канал 5) вимкненим, поки проблема не зникне; заармлений дрон станція не вимикає."
       : "Пульт підключено до польотника напряму: станція не може заборонити — не армте.")
       + (armBox.reason.indexOf("Зв’язок") === 0 || armBox.reason.indexOf("Starlink") === 0 ? " Подробиці — у «Зв’язок»." : "")
     color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }

  Group {
   name: "Камера"
   Line_ {
    id: camLine
    order: 0
    objectName: "hardwareCamera"
    title: "Кам 1"
    // Fewer frames than set (real SSC30KQ 2026-12-10: 5 instead of 30): the reason in place of the figures, which unfold.
    readonly property string fpsNote: typeof videoPresets !== "undefined" && videoPresets !== null && videoPresets.fpsNote ? videoPresets.fpsNote : ""
    value: check.setup ? "дрона немає · налаштування екрана" : (linkMonitor.lost ? "немає кадрів " + linkMonitor.lostSeconds + " с · відновлюю" : (fpsNote || root.videoValue2()))
    detail: [fpsNote ? root.videoValue2() : "", root.facts.summary || devicesModel.activeName || "", root.videoDetail()].filter(function(p) { return p }).join(" · ")
    dot: root.dotOf(check.camera)
   }
   // Every other stream of the camera (Кам 2: the thermal camera on its USB capture card...).
   Repeater {
    id: streamRepeater
    model: root.otherStreams()
    Line_ {
     required property var modelData
     required property int index
     order: 1 + index
     objectName: "hardwareStream" + modelData.number
     readonly property string usb: modelData.kind === "thermal" ? root.usbShort() : ""
     title: modelData.name + (modelData.kind === "thermal" ? " · тепловізор" : "")
     value: (modelData.slot < 0 ? "на паузі" : (modelData.fps > 0 ? modelData.fps + " к/с" : "підключення…")) + (usb ? " · " + usb : "")
     detail: modelData.kind === "thermal" ? cameraFeatures.usbText : ""
     dot: root.dotOf(check.streams[index] || {level: "off"})
    }
   }
   Line_ {
    id: healthLine
    order: 20
    objectName: "hardwareCameraHealth"
    title: "Стан камери"
    value: cameraFeatures.healthText
    detail: root.health.tempC !== undefined && root.health.tempC !== null ? "Чип до 80 °C — добре, 80–90 °C — гарячий, від 90 °C — перегрів: камера може пригальмовувати або перезапуститися." : ""
    dot: root.dotOf(check.cameraHealth)
   }
   Line_ {
    id: usbLine
    order: 21
    objectName: "hardwareUsbVideo"
    // Only while the USB video is not working: once it is, it is the stream line above.
    visible: !(cameraFeatures.features.usb || {}).enabled && !!(cameraFeatures.features.usb || {}).device
    title: "USB-відео"
    value: cameraFeatures.usbText
    dot: root.dotOf(check.usb)
   }
   // Sound from the camera's microphone (owner, 2026-12-09): what the station hears; nothing to set up.
   Line_ {
    id: audioLine
    order: 22
    objectName: "hardwareAudio"
    visible: typeof cameraAudio !== "undefined" && cameraAudio !== null && cameraAudio.state !== "off"
    title: "Звук"
    value: cameraAudio.text
    detail: "Звук з мікрофона камери: станція приймає його разом з відео й грає на цьому ПК. Вимкнути/увімкнути — клавіша M або значок звуку зліва; гучність — ⚙ біля значка. У запис і трансляцію звук іде завжди."
    dot: root.dotOf(check.audio)
   }
   // R2 idea 6 (owner, 2026-12-04): the camera's software follows the station. Our add-ons on the camera are
   // brought up to the station's version by the station itself on the ground; the OpenIPC firmware by one press.
   Line_ {
    id: softwareLine
    order: 23
    objectName: "hardwareCameraSoftware"
    readonly property string firmware: [root.facts.firmware, root.facts.variant === "uhyliant" ? "" : root.facts.variant, root.facts.version].filter(function(p) { return p }).join(" ")
    title: "ПЗ камери"
    // Our firmware: its own version from /etc/os-release (camera_features), «Uhiles 0.2.1 · перевірена».
    readonly property string ours: typeof cameraFeatures !== "undefined" && cameraFeatures !== null ? cameraFeatures.softwareText : ""
    value: ours || firmware || "версію ще не прочитано"
    detail: "Наші доповнення на камері (сторож, агент) станція оновлює сама до своєї версії — лише на землі. Застарілу прошивку OpenIPC станція не пускає в політ; новішу ставить кнопка «Оновити» на картці камери на головному екрані."
    dot: root.dotOf(check.software)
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
    detail: "Наша маленька програма на камері: двічі на секунду шле станції температуру, завантаження процесора й бітрейт. Станція ставить і запускає її сама. Дроном вона керує лише тоді, коли ви ввімкнули «Керування дроном через станцію» в «Пульті»."
    dot: root.dotOf(check.agent)
   }
   // «Підготовка камери» (camera_prepare): what the station put on this camera after flashing.
   Line_ {
    objectName: "hardwareCameraPrepare"
    order: 25
    readonly property bool known: typeof cameraPrepare !== "undefined" && cameraPrepare !== null && root.deviceId !== ""
    readonly property var p: known ? (cameraPrepare.states, cameraPrepare.preparedFor(root.deviceId)) : ({})
    readonly property string busyText: known ? (cameraPrepare.states, cameraPrepare.stateText(root.deviceId)) : ""
    function mark(ok) { return ok ? "✓" : "✗" }
    visible: known
    title: "Підготовка"
    // Uhiles: SSH by the station's key only (no password) and WireGuard (owner 10Б).
    function parts() {
     var wg = (p.wireguard || {}).state
     return ["вхід ключем ✓", "агент " + mark(p.agent), "сторож " + mark(p.guard), "забування " + mark(p.guard), "WireGuard " + (wg === "ok" ? "✓" : wg === "failed" ? "✗" : "— (лише локальна мережа)"), "відео " + mark(p.video)]
    }
    value: busyText !== "" ? busyText : (p.v ? parts().join(" · ") : "ще не підготовлено")
    detail: "Після прошивки Uhiles станція сама перевіряє вхід ключем станції, агента, сторожа, «забування після вимкнення» і WireGuard, перевіряє відео й додає камеру на головний екран. Якщо щось не вдалося — «Підготувати ще раз» у ⚙ камери на головному екрані."
    dot: root.dotOf(check.prepare)
   }

  }

  Group {
   name: "Дрон"
   Line_ {
    id: fcLinkLine
    order: 0
    objectName: "hardwareFcLink"
    title: "Порт польотника"
    value: fcLink.text
    detail: "Станція сама знаходить порт, протокол і швидкість і шукає знову, поки не знайде (лише коли дрон не заармлено). Не знайшла — у ⚙ камери на головному екрані є «Перевірити UART» і «Задати порт вручну…». Без польотника камера теж летить."
    dot: root.dotOf(check.fcLinkState)
    below: [
     // The flight controller as a port on this PC (owner, 2026-12-03): configurators connect here.
     Text {
      objectName: "fcPortBridge"
      visible: fcLink.streaming && typeof fcPortBridge !== "undefined" && fcPortBridge !== null
      text: visible ? "На цьому ПК: " + fcPortBridge.text + " (налаштовуйте лише на землі)" : ""
      color: root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap
      Layout.fillWidth: true
     }
    ]
   }
   Line_ {
    id: fcLine
    order: 1
    objectName: "hardwareFlightController"
    title: "Польотник"
    value: check.setup ? "дрона немає · налаштування екрана" : root.fcValue()
    detail: root.fcLive || root.fcSeen ? "" : "Камера летить і без польотника, але без телеметрії: немає батареї, GPS, висоти й «додому». Якщо польотник підключений — у ⚙ камери на головному екрані є «Перевірити UART»."
    dot: root.dotOf(check.fc)
   }
   Line_ {
    id: powerLine
    order: 2
    objectName: "hardwarePower"
    visible: root.fcLive
    title: "Живлення"
    value: root.powerValue()
    detail: "Банка: до 3,5 В — добре, 3,3–3,5 В — жовтий, нижче 3,3 В — червоний. Що польотник не надсилає, не показується."
    dot: root.dotOf(check.power)
   }
   Line_ {
    id: gpsLine
    order: 3
    objectName: "hardwareGps"
    visible: root.fcLive
    title: "GPS дрона"
    value: root.gpsValue()
    dot: root.dotOf(check.gps)
   }

  }

  Group {
   name: "Станція"
   Line_ {
    id: controllerLine
    order: 0
    objectName: "hardwareController"
    title: "Пульт"
    // «Тести 2.0.50» test 1 (owner chose «А»): the ▸ and «Налаштувати» did the same; now «Налаштувати» opens the
    // window and the ▸ (or a click on the line) unfolds how the radio is connected, its channels and switches.
    foldable: true
    onExpandedChanged: root.watchController(expanded)
    value: controllerRuntime.summary || "немає даних"
    dot: root.dotOf(check.controller)
    // The ▸ alone was not noticed (owner, «Тести 2.0.49» test 2): a visible button, only in this line.
    beforeArrow: Button {
     objectName: "hardwareControllerSetup"
     height: 28; font.pixelSize: 12; text: "Налаштувати"
     onClicked: root.openController()
     HoverHint { text: "Стіки, перемикачі й керування дроном через станцію."; delay: 600 }
    }
    below: Text {
     objectName: "hardwareControllerInfo"
     visible: controllerLine.expanded
     text: root.controllerInfo().join("\n")
     color: root.sub; font.pixelSize: 12; lineHeight: 1.2; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
   Line_ {
    id: recLine
    order: 1
    objectName: "hardwareRecording"
    title: "Запис на ПК"
    value: (dvrRuntime.recording ? "йде запис " + dvrRuntime.elapsedText : "запис вимкнено") + (dvrRuntime.freeSpaceText ? " · " + dvrRuntime.freeSpaceText : "")
    dot: root.dotOf(check.recording)
   }
   Line_ {
    order: 2
    objectName: "hardwarePc"
    visible: typeof pcPower !== "undefined" && pcPower !== null
    title: "ПК"
    value: visible ? pcPower.text : ""
    detail: "Поки йде політ, Windows не засинає, не вимикає й не пригашує екран і не перезавантажується на оновлення. Примусове перезавантаження (адміністратора) жодна програма не зупинить — тому перезавантажуйте ПК до польоту, коли Windows цього чекає."
    dot: root.dotOf(check.pc)
   }
  }

 }
 }
}
