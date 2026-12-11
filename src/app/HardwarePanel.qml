import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The hardware only (owner, 2026-12-02; the network and the link are in «Зв’язок»): the camera, the
// drone, the station, one line each, what does not work first in its group, in plain words.
// Values come from live data only; what is not known is said so, never guessed.
// Redesign (owner 2026-12-10, «так» to all 7 points): the main thing in one line on top; three folded groups (Камера /
// Дрон / ПК), a group with a problem unfolds by itself; technical lines under «Подробиці» unless they fail; the station's
// own fixes («✓ виправлено: …», hardware_autofix); «Готовність до зльоту» from arm_block (one truth); sparklines with an
// early warning by trend (hardware_trends); a plain-words hint on every line.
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
 // The flight controller's data arrive now (not only the old ones kept).
 readonly property bool fcLive: telemetry.connected === true && telemetry.health !== "stale"
 // Seen in this flight and then lost = a fault (red); never seen = a warning only (owner, 2026-12-05: a camera
 // without a flight controller flies, «якщо польотника не бачить то попередження»).
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 function fcValue() {
  if (telemetry.connected === true && telemetry.health === "stale") return "дані не оновлюються"
  // The camera's agent runs with no key the station knows (2.1.15: left from before a restart): it says why, not «не видно».
  var stuck = typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.stuckText : ""
  if (telemetry.connected !== true && stuck) return "немає даних: " + stuck
  if (telemetry.connected !== true) return root.fcSeen ? "немає даних від польотника" : "польотник не видно · політ без телеметрії"
  return "дані надходять" + (telemetry.provider && telemetry.provider !== "setup" ? " · " + telemetry.provider : "")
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
 readonly property bool gpsKnown: typeof gpsSource !== "undefined" && gpsSource !== null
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
 readonly property var trends: typeof hardwareTrends !== "undefined" ? hardwareTrends : null
 readonly property var autoFix: typeof hardwareAutoFix !== "undefined" ? hardwareAutoFix : null
 readonly property string armReason: typeof armBlock !== "undefined" && armBlock !== null && !check.setup ? (armBlock.reason || "") : ""
 readonly property var readiness: typeof armBlock !== "undefined" && armBlock !== null && !check.setup ? (armBlock.checklist || []) : []
 readonly property string trendWarning: trends !== null ? (trends.warning || "") : ""
 readonly property var topLine: check.top(root.armReason, root.trendWarning)
 function levelColor(lv) { return lv === "problem" || lv === "bad" ? red : (lv === "attention" || lv === "warn" ? amber : (lv === "ready" || lv === "ok" ? green : grey)) }
 function tintOf(lv) { return lv === "problem" ? theme.badTint : (lv === "attention" ? theme.warnTint : (lv === "ready" ? theme.okTint : theme.unknownTint)) }
 // An early warning by trend makes a fine group amber (and unfolds it): «батарея сідає», «камера гріється».
 function withTrend(sum, warning) {
  if (sum.problem || !warning || check.setup) return sum
  return {level: "warn", brief: warning.split(":")[0], problem: true}
 }
 function tick(lv) { return lv === "ok" ? "✓" : (lv === "bad" ? "✗" : (lv === "warn" ? "!" : "—")) }

 // One group (owner 2026-12-10, point 2): one line of state + a coloured dot; a group with a problem unfolds by itself,
 // a click unfolds any. Its technical lines stay under «Подробиці» unless they fail (point 3).
 component Group: ColumnLayout {
  id: group
  property string name: ""
  property var summary: ({level: "ok", brief: "", problem: false})
  property string hint: ""
  property bool hasDetails: false
  // undefined = by itself (open only with a problem); a click decides until the problem state changes.
  property var userOpen: undefined
  readonly property bool problem: summary.problem === true
  onProblemChanged: userOpen = undefined
  readonly property bool open: userOpen === undefined || userOpen === null ? problem : userOpen === true
  property alias details: grid.details
  default property alias lines: grid.data
  Layout.fillWidth: true
  spacing: 4
  Rectangle {
   objectName: "hardwareGroupHead_" + group.name
   Layout.fillWidth: true
   Layout.topMargin: 4
   implicitHeight: Math.max(theme.target - 8, headRow.implicitHeight + 12)
   radius: 6
   color: headHover.hovered ? theme.hover : theme.surface2
   RowLayout {
    id: headRow
    anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
    spacing: 8
    Rectangle { width: 12; height: 12; radius: 6; color: root.levelColor(group.summary.level) }
    Text { text: group.name; color: root.fg; font.pixelSize: 15; font.bold: true; Layout.preferredWidth: 90 }
    Text { objectName: "hardwareGroupBrief_" + group.name; text: group.summary.brief || ""; color: group.problem ? root.levelColor(group.summary.level) : root.sub; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true }
    Text { text: group.open ? "▾" : "▸"; color: root.sub; font.pixelSize: 14 }
   }
   HoverHandler { id: headHover }
   ToolTip { visible: headHover.hovered && group.hint !== ""; text: group.hint; delay: 700; timeout: 10000 }
   TapHandler { onTapped: group.userOpen = !group.open }
  }
  GridLayout {
   id: grid
   property bool details: false
   visible: group.open
   Layout.fillWidth: true; Layout.leftMargin: 8
   columns: 1; rowSpacing: 6
  }
  Text {
   objectName: "hardwareDetails_" + group.name
   visible: group.open && group.hasDetails
   text: grid.details ? "Подробиці ▾" : "Подробиці ▸"
   color: theme.accent; font.pixelSize: 12
   Layout.leftMargin: 8
   TapHandler { onTapped: grid.details = !grid.details }
   HoverHandler { id: detailsHover }
   ToolTip { visible: detailsHover.hovered; text: "Технічні рядки: прошивка, агент, підготовка, порт польотника. Якщо з ними щось не так, станція сама піднімає їх угору."; delay: 700; timeout: 10000 }
  }
 }
 // A line: problems first in their group; a technical line shows only under «Подробиці» or when it fails.
 component Line_: CompactLine {
  property int order: 0
  property bool technical: false
  property bool show: true
  visible: show && (!technical || root.bad(dot) || (parent !== null && parent.details === true))
  Layout.row: (root.bad(dot) ? 0 : (technical ? 200 : 100)) + order
  titleWidth: 120
 }

 // The title and «Закрити» stand still; only the lines under them scroll (owner 2.1.14: scrolled down, the window
 // could not be closed).
 RowLayout {
  id: hwHeader
  objectName: "hardwareHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  Text { text: "ОБЛАДНАННЯ"; color: root.fg; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
  Button { objectName: "closeHardware"; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
 }
 Flickable {
  id: hwScroll
  objectName: "hardwareScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: hwHeader.bottom; anchors.topMargin: 6
  contentHeight: hwColumn.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: hwScroll.contentHeight > hwScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
 ColumnLayout {
  id: hwColumn
  width: hwScroll.width - theme.scrollGutter
  spacing: 6

  // The main thing in one line (point 1): «✓ Готово до польоту» or «ARM заборонено: … → що робити».
  Rectangle {
   id: topBox
   objectName: "hardwareTop"
   Layout.fillWidth: true
   implicitHeight: topCol.implicitHeight + 16
   radius: 8
   color: root.tintOf(root.topLine.level)
   border.color: root.levelColor(root.topLine.level)
   ColumnLayout {
    id: topCol
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
    spacing: 3
    Text { objectName: "hardwareTopText"; text: root.topLine.text; color: root.levelColor(root.topLine.level); font.pixelSize: 16; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
    // «ARM заборонено» (arm_block.py): who holds the switch (owner 2026-12-09: the bar was red and nothing said why).
    Text {
     id: armBox
     objectName: "hardwareArmBlock"
     readonly property bool held: typeof cameraAgent !== "undefined" && cameraAgent !== null && cameraAgent.enabled === true
     visible: root.armReason !== ""
     text: held ? "Станція тримає тумблер ARM (канал 5) вимкненим, поки проблема не зникне; заармлений дрон станція не вимикає."
       : "Пульт підключено до польотника напряму: станція не може заборонити — не армте."
     color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     objectName: "hardwareSummary"
     text: check.setup ? "Камера й польотник не перевіряються."
       : (check.level === "ready" ? "Станція перевіряє обладнання сама, постійно."
       : (check.level === "unknown" ? "Ще не все перевірено (сірі рядки)."
       : "Що не так — зверху своєї групи. Станція вже пробує виправити сама."))
     color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
   HoverHandler { id: topHover }
   ToolTip { visible: topHover.hovered; text: "Головне про обладнання одним рядком: чи можна летіти, а якщо ні — чому і що зробити."; delay: 700; timeout: 10000 }
  }
  // The station's own fixes (point 4): what it fixed in the last minute, or what it is fixing now.
  Text {
   objectName: "hardwareAutoFix"
   readonly property string done: root.autoFix !== null ? (root.autoFix.note || "") : ""
   readonly property string busy: root.autoFix !== null ? (root.autoFix.working || "") : ""
   visible: !check.setup && (done !== "" || busy !== "")
   text: done !== "" ? done : "Виправляю сама: " + busy
   color: done !== "" ? root.green : root.amber
   font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
   HoverHandler { id: fixHover }
   ToolTip { visible: fixHover.hovered; text: "Станція сама перезапускає агента камери, повторює підготовку й перечитує, який польотник знайшла камера. Ніколи — коли дрон заармлено, і ніколи не перезавантажує камеру."; delay: 700; timeout: 10000 }
  }
  // «Готовність до зльоту» (point 5): the same facts as «ARM заборонено» (arm_block.checklist): one line, a click unfolds.
  ColumnLayout {
   id: ready
   objectName: "hardwareReadiness"
   property bool open: false
   // The ticks in one text (also what a test reads): «✓ Відео  ✗ Батарея …».
   readonly property string ticks: root.readiness.map(function(i) { return root.tick(i.level) + " " + i.label }).join("  ")
   visible: root.readiness.length > 0
   Layout.fillWidth: true
   spacing: 2
   RowLayout {
    Layout.fillWidth: true
    spacing: 6
    Text { text: "Готовність до зльоту"; color: root.sub; font.pixelSize: 13; Layout.preferredWidth: 150 }
    Repeater {
     model: root.readiness
     Text {
      required property var modelData
      text: root.tick(modelData.level) + " " + modelData.label
      color: root.levelColor(modelData.level); font.pixelSize: 13; font.bold: modelData.level === "bad"
     }
    }
    Item { Layout.fillWidth: true }
    Text { text: ready.open ? "▾" : "▸"; color: root.sub; font.pixelSize: 13 }
   }
   Repeater {
    model: ready.open ? root.readiness : []
    RowLayout {
     required property var modelData
     objectName: "hardwareReadinessItem_" + modelData.key
     Layout.fillWidth: true; Layout.leftMargin: 18
     spacing: 8
     Text { text: root.tick(modelData.level); color: root.levelColor(modelData.level); font.pixelSize: 13; font.bold: true; Layout.preferredWidth: 14 }
     Text { text: modelData.label; color: root.sub; font.pixelSize: 13; Layout.preferredWidth: 90 }
     Text { text: modelData.text; color: root.fg; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
    }
   }
   HoverHandler { id: readyHover }
   ToolTip { visible: readyHover.hovered; text: "Короткий список перед зльотом. Червоне тут — те саме, через що станція забороняє ARM; жовте лише попереджає."; delay: 700; timeout: 10000 }
   TapHandler { onTapped: ready.open = !ready.open }
  }

  Group {
   name: "Камера"
   summary: root.withTrend(check.group(check.cameraLines), root.trends !== null ? root.trends.tempWarning : "")
   hasDetails: true
   hint: "Камера на дроні: відео, температура, звук і наші програми на ній."
   Line_ {
    id: camLine
    order: 0
    objectName: "hardwareCamera"
    title: "Кам 1"
    hint: "Головне відео з камери: розмір, кадри за секунду, бітрейт і хто його розкодовує на ПК."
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
     hint: "Ще один потік камери (наприклад, тепловізор) і скільки кадрів за секунду доходить у його вікно."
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
    hint: "Чи працює відеосервіс камери, температура її чипа й завантаження процесора. Лінія праворуч — як змінювалась температура за 2 хвилини."
    value: cameraFeatures.healthText
    detail: root.health.tempC !== undefined && root.health.tempC !== null ? "Чип до 80 °C — добре, 80–90 °C — гарячий, від 90 °C — перегрів: камера може пригальмовувати або перезапуститися." : ""
    dot: root.dotOf(check.cameraHealth)
    beforeArrow: Sparkline {
     objectName: "hardwareTempSpark"
     visible: root.trends !== null && (root.trends.tempPoints || []).length > 1
     points: root.trends !== null ? root.trends.tempPoints : []
     color: root.trends !== null && root.trends.tempWarning ? root.amber : healthLine.dot
    }
    below: Text {
     objectName: "hardwareTempTrend"
     visible: text !== ""
     text: root.trends !== null ? (root.trends.tempWarning || "") : ""
     color: root.amber; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
   Line_ {
    id: usbLine
    order: 21
    objectName: "hardwareUsbVideo"
    // Only while the USB video is not working: once it is, it is the stream line above.
    show: !(cameraFeatures.features.usb || {}).enabled && !!(cameraFeatures.features.usb || {}).device
    title: "USB-відео"
    hint: "Камера, підключена до основної через USB (тепловізор чи плата захоплення)."
    value: cameraFeatures.usbText
    dot: root.dotOf(check.usb)
   }
   // Sound from the camera's microphone (owner, 2026-12-09): what the station hears; nothing to set up.
   Line_ {
    id: audioLine
    order: 22
    objectName: "hardwareAudio"
    show: typeof cameraAudio !== "undefined" && cameraAudio !== null && cameraAudio.state !== "off"
    title: "Звук"
    hint: "Звук з мікрофона камери, який чути на цьому ПК."
    value: cameraAudio.text
    detail: "Звук з мікрофона камери: станція приймає його разом з відео й грає на цьому ПК. Вимкнути/увімкнути — клавіша M або значок звуку зліва; гучність — ⚙ біля значка. У запис і трансляцію звук іде завжди."
    dot: root.dotOf(check.audio)
   }
   // R2 idea 6 (owner, 2026-12-04): the camera's software follows the station. Our add-ons on the camera are
   // brought up to the station's version by the station itself on the ground; the OpenIPC firmware by one press.
   Line_ {
    id: softwareLine
    order: 23
    technical: true
    objectName: "hardwareCameraSoftware"
    readonly property string firmware: [root.facts.firmware, root.facts.variant === "uhyliant" ? "" : root.facts.variant, root.facts.version].filter(function(p) { return p }).join(" ")
    title: "ПЗ камери"
    hint: "Яка прошивка стоїть на камері і чи є новіша."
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
    technical: true
    objectName: "hardwareCameraAgent"
    readonly property string state: typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.agentText : ""
    show: state !== ""
    title: "Агент камери"
    hint: "Наша маленька програма на камері, яка двічі на секунду розповідає станції, як справи в камери. Перестала відповідати — станція сама запускає її знову."
    value: state
    detail: "Наша маленька програма на камері: двічі на секунду шле станції температуру, завантаження процесора й бітрейт. Станція ставить і запускає її сама. Дроном вона керує, коли пульт підключено через наш скрипт: це вмикається само, лише коли дрон на землі."
    dot: root.dotOf(check.agent)
   }
   // «Підготовка камери» (camera_prepare): what the station put on this camera after flashing.
   Line_ {
    objectName: "hardwareCameraPrepare"
    order: 25
    technical: true
    readonly property bool known: typeof cameraPrepare !== "undefined" && cameraPrepare !== null && root.deviceId !== ""
    readonly property var p: known ? (cameraPrepare.states, cameraPrepare.preparedFor(root.deviceId)) : ({})
    readonly property string busyText: known ? (cameraPrepare.states, cameraPrepare.stateText(root.deviceId)) : ""
    function mark(ok) { return ok ? "✓" : "✗" }
    show: known
    title: "Підготовка"
    hint: "Що станція сама налаштувала на камері після прошивки. Не вдалося — станція пробує ще раз."
    // Uhiles: SSH by the station's key only (no password) and WireGuard (owner 10Б).
    function parts() {
     var wg = (p.wireguard || {}).state
     return ["вхід ключем ✓", "агент " + mark(p.agent), "сторож " + mark(p.guard), "забування " + mark(p.guard), "WireGuard " + (wg === "ok" ? "✓" : wg === "failed" ? "✗" : "— (лише локальна мережа)"), "відео " + mark(p.video)]
    }
    value: busyText !== "" ? busyText : (p.v ? parts().join(" · ") : "ще не підготовлено")
    detail: "Після прошивки Uhiles станція сама перевіряє вхід ключем станції, агента, сторожа, «забування після вимкнення» і WireGuard, перевіряє відео й додає камеру на головний екран. Якщо щось не вдалося — станція сама пробує ще раз."
    dot: root.dotOf(check.prepare)
   }
  }

  Group {
   name: "Дрон"
   summary: root.withTrend(check.group(check.droneLines), root.trends !== null ? root.trends.cellWarning : "")
   hasDetails: true
   hint: "Польотник дрона: його дані, батарея й GPS."
   Line_ {
    id: fcLinkLine
    order: 0
    technical: true
    objectName: "hardwareFcLink"
    title: "Порт польотника"
    hint: "Через який порт камери станція чує польотник. Камера шукає його сама під час увімкнення."
    value: fcLink.text
    detail: "Станція сама знаходить порт, протокол і швидкість і шукає знову, поки не знайде (лише коли дрон не заармлено). Після перезапуску камери станція сама перечитує, який польотник знайшла камера. Без польотника камера теж летить."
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
   // The controls over IP (owner 2026-12-10): no switch, they come on by themselves — here their state or why not.
   Line_ {
    order: 4
    objectName: "hardwareIpControl"
    readonly property var st: typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.state : ({})
    show: typeof cameraAgent !== "undefined" && cameraAgent !== null && !check.setup
    title: "Керування пультом"
    hint: "Канали пульта через станцію й камеру в польотник. Вмикається само, коли пульт (наш скрипт), камера й польотник на місці, а дрон точно на землі."
    value: st.text || "—"
    dot: root.levelColor(st.level === "unknown" ? "" : (st.level || ""))
   }
   Line_ {
    id: fcLine
    order: 1
    objectName: "hardwareFlightController"
    title: "Польотник"
    hint: "Чи приходять дані від польотника (батарея, GPS, висота). Без них камера летить, але без телеметрії."
    value: check.setup ? "дрона немає · налаштування екрана" : root.fcValue()
    detail: root.fcLive || root.fcSeen ? "" : "Камера летить і без польотника, але без телеметрії: немає батареї, GPS, висоти й «додому». Якщо польотник підключений — перезапустіть камеру: під час увімкнення вона сама шукає його на своїх портах."
    dot: root.dotOf(check.fc)
   }
   Line_ {
    id: powerLine
    order: 2
    objectName: "hardwarePower"
    show: root.fcLive
    title: "Живлення"
    hint: "Батарея дрона: напруга, напруга на банку, струм, залишок. Лінія праворуч — як змінювалась напруга банки за 2 хвилини."
    value: root.powerValue()
    detail: "Банка: до 3,5 В — добре, 3,3–3,5 В — жовтий, нижче 3,3 В — червоний. Що польотник не надсилає, не показується."
    dot: root.dotOf(check.power)
    beforeArrow: Sparkline {
     objectName: "hardwareCellSpark"
     visible: root.trends !== null && (root.trends.cellPoints || []).length > 1
     points: root.trends !== null ? root.trends.cellPoints : []
     minSpan: 0.1
     color: root.trends !== null && root.trends.cellWarning ? root.amber : powerLine.dot
    }
    below: Text {
     objectName: "hardwareCellTrend"
     visible: text !== ""
     text: root.trends !== null ? (root.trends.cellWarning || "") : ""
     color: root.amber; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
   Line_ {
    id: gpsLine
    order: 3
    objectName: "hardwareGps"
    show: root.fcLive
    title: "GPS дрона"
    hint: "Чи знає дрон, де він: без 3D-фіксу «додому» не повернеться. Дрон без GPS станція бачить сама — тоді це не проблема; координати тоді можуть бути від антени Starlink на дроні."
    value: root.gpsKnown ? gpsSource.value : root.gpsValue()
    dot: root.dotOf(check.gps)
    // Б (owner 2026-12-10): beside the GPS warning, for this drone only and for good; given back in the camera's ⚙.
    beforeArrow: Button {
     objectName: "hardwareGpsIgnore"
     visible: root.gpsKnown && !gpsSource.quiet && root.bad(gpsLine.dot)
     height: 28; font.pixelSize: 12; text: "Не вважати за проблему"
     onClicked: gpsSource.setIgnored(true)
     HoverHint { text: "Для цього дрона попередження про GPS більше не показується (назавжди). Повернути — у ⚙ камери на головному екрані."; delay: 600 }
    }
   }
   // The dish's health and power (owner 2026-12-11, proposal 10): its self-test, watts, heat, a speed limit.
   Line_ {
    order: 4
    objectName: "hardwareStarlinkHealth"
    readonly property var dish: typeof starlinkDish !== "undefined" && starlinkDish !== null ? (starlinkDish.details || ({})) : ({})
    readonly property var st: dish.side === "ground" ? ((starlinkDish.ground || {}).status || ({})) : (dish.side === "drone" ? (starlinkDish.status || ({})) : ({}))
    readonly property var problems: (st.alerts || []).concat(dish.selfTest === "failed" ? ["самоперевірка: " + dish.selfTestText] : []).concat(dish.speedLimited ? ["швидкість: " + dish.speedLimited] : [])
    show: dish.side !== undefined
    title: "Starlink"
    hint: "Здоров’я антени Starlink: її самоперевірка, скільки ватів вона бере, перегрів і обмеження швидкості. Подробиці — у вікні Starlink."
    value: show ? [dish.sideText === "Starlink" ? "" : (dish.side === "drone" ? "на дроні" : "біля ПК"),
                   dish.selfTest === "passed" ? "самоперевірка ✓" : (dish.selfTest === "failed" ? "самоперевірка ✗" : ""),
                   (dish.power || {}).nowW !== undefined ? dish.power.nowW + " Вт (до " + dish.power.maxW + ")" : "",
                   (st.alertsShort || []).join(", "),
                   dish.speedLimited ? "швидкість обмежена" : ""].filter(function (x) { return x !== "" }).join(" · ") : ""
    detail: problems.length ? "Антена каже: " + problems.join("; ") + "." : ""
    dot: !show ? root.sub : (problems.length ? root.amber : root.green)
   }
  }

  Group {
   name: "ПК"
   summary: check.group(check.pcLines)
   hint: "Цей комп’ютер: пульт, запис польоту і чи не засне Windows."
   Line_ {
    id: controllerLine
    order: 0
    objectName: "hardwareController"
    title: "Пульт"
    hint: "Пульт, підключений до цього ПК: як станція його бачить і які перемикачі призначено."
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
    hint: "Чи пишеться відео польоту на цей ПК і скільки місця лишилось."
    value: (dvrRuntime.recording ? "йде запис " + dvrRuntime.elapsedText : "запис вимкнено") + (dvrRuntime.freeSpaceText ? " · " + dvrRuntime.freeSpaceText : "")
    dot: root.dotOf(check.recording)
   }
   Line_ {
    order: 2
    objectName: "hardwarePc"
    show: typeof pcPower !== "undefined" && pcPower !== null
    title: "ПК"
    hint: "Чи не засне й не перезавантажиться Windows посеред польоту."
    value: show ? pcPower.text : ""
    detail: "Поки йде політ, Windows не засинає, не вимикає й не пригашує екран і не перезавантажується на оновлення. Примусове перезавантаження (адміністратора) жодна програма не зупинить — тому перезавантажуйте ПК до польоту, коли Windows цього чекає."
    dot: root.dotOf(check.pc)
   }
  }

 }
 }
}
