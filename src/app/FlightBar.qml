import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Static strip above the flight video. Only what matters in the air lives here:
// the vehicle, one link block, one flight-controller block, recording, menu, hide, exit.
// Everything set once (preflight, OSD, presets, streams) is in the menu.
Rectangle {
 Theme { id: theme }
 id: root
 signal openVehicle()
 signal openHardware()
 signal openStarlink()
 signal openMenu()
 signal leaveFlight()
 signal hideRequested()
 property var telemetry: ({})
 property var video: ({})
 property string cameraName: ""
 property string presetName: ""
 // The selected connection of the camera in flight: "local", "static", "cloud" or "starlink".
 property string linkKind: ""
 property string linkKindLabel: ""
 property var linkStatus: ({})
 property var linkHistory: []
 property bool linkLost: false
 property int linkLostSeconds: 0
 property int linkFps: 0
 property bool linkWarning: false
 property string starlinkText: ""
 // Narrow screens keep the dots and values, without captions.
 readonly property bool compact: width < 1100
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 implicitHeight: 52
 color: theme.surface
 border.color: theme.line

 function fresh(field) {
  return telemetry.connected === true && (telemetry.freshness || {})[field] !== false &&
    telemetry[field] !== undefined && telemetry[field] !== null && telemetry[field] !== ""
 }
 function linkColor() {
  if (linkLost) return red
  if (linkWarning || video.state !== "playing") return amber
  return green
 }
 function linkValue() {
  if (linkLost) return "немає відео " + linkLostSeconds + " с"
  if (video.state !== "playing") return "підключення…"
  var parts = []
  if (linkStatus.state === "available" && linkStatus.latencyMs !== null && linkStatus.latencyMs !== undefined)
   parts.push(linkStatus.latencyMs + " мс")
  parts.push(linkFps + " к/с")
  return parts.join(" · ")
 }
 function linkLevel() {
  if (linkLost) return "problem"
  if (linkWarning || video.state !== "playing") return "attention"
  return "ready"
 }
 // A drone without a flight-controller link is not a fault until its data has been seen in this flight.
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 function fcLevel() {
  return telemetry.connected === true ? "ready" : (fcSeen ? "problem" : "unknown")
 }
 // What is missing, said in words (nothing when everything works).
 function sentence() {
  var videoOk = !linkLost && video.state === "playing"
  var fcOk = telemetry.connected === true
  if (!videoOk && fcOk) return "Відео немає, дані польотника є · чекаю відео"
  if (!videoOk && !fcOk) return fcSeen ? "Немає ні відео, ні даних польотника · відновлюю зв’язок" : "Відео немає · відновлюю зв’язок"
  if (videoOk && !fcOk && fcSeen) return "Відео є, даних польотника немає"
  return ""
 }
 readonly property real bitrateKbps: typeof linkDoctor !== "undefined" && linkDoctor && linkDoctor.details ? Number(linkDoctor.details.kbps || 0) : 0
 readonly property bool dishShown: linkKind === "starlink" && typeof starlinkDish !== "undefined" && starlinkDish !== null
 function fcColor() {
  return telemetry.connected === true ? green : (fcSeen ? red : theme.unknown)
 }
 function fcValue() {
  if (telemetry.connected !== true) return root.fcSeen ? "немає даних" : "не підключено"
  if (fresh("batteryVoltage")) return "АКБ " + Number(telemetry.batteryVoltage).toFixed(1).replace(".", ",") + " В"
  return "дані є"
 }

 component BarButton: Button {
  font.pixelSize: 14
  Layout.preferredHeight: theme.target
  Layout.minimumWidth: theme.target
  background: Rectangle { radius: 7; color: parent.down ? theme.pressed : (parent.hovered ? theme.hover : theme.surface2); border.color: parent.hovered ? theme.lineStrong : theme.line }
 }
 component Info: Button {
  id: info
  property string caption: ""
  property string value: ""
  property color dot: "transparent"
  property string level: ""
  default property alias extra: extraSlot.data
  Layout.preferredHeight: theme.target
  flat: true
  background: Rectangle { radius: 7; color: info.hovered ? theme.surface2 : "transparent"; border.color: info.hovered ? theme.line : "transparent" }
  contentItem: RowLayout {
   spacing: 7
   Text { visible: info.level !== ""; text: theme.stateIcon(info.level); color: theme.stateColor(info.level); font.pixelSize: 15; font.bold: true }
   ColumnLayout {
    spacing: 0
    Text { visible: !root.compact; text: info.caption; color: root.sub; font.pixelSize: 11 }
    Text { text: info.value; color: root.fg; font.pixelSize: 13; font.bold: true; font.features: { "tnum": 1 }; elide: Text.ElideRight; Layout.maximumWidth: 200 }
   }
   Item { id: extraSlot; implicitWidth: children.length > 0 ? children[0].width : 0; implicitHeight: children.length > 0 ? children[0].height : 0; visible: children.length > 0 }
  }
 }

 RowLayout {
  anchors.fill: parent
  anchors.leftMargin: 8
  anchors.rightMargin: 8
  spacing: 6

  Info {
   objectName: "flightBarVehicle"
   caption: root.cameraName || "Камера"
   value: root.compact ? (root.cameraName || "Камера") : (root.presetName || "Як у камері")
   onClicked: root.openVehicle()
   HoverHint { text: "Пресет відео камери. Клавіша 1 — «Авто», 2…0 — пресети, − і + змінюють бітрейт." }
  }
  BarButton {
   objectName: "flightBarBitrateDown"
   enabled: !videoPresets.busy
   text: "−"
   Layout.preferredWidth: theme.target
   onClicked: videoPresets.stepBitrateMain(-1)
   HoverHint { text: "Зменшити бітрейт камери на крок." }
  }
  Text {
   objectName: "flightBarBitrate"
   visible: root.bitrateKbps > 0
   text: (root.bitrateKbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с"
   color: root.fg
   font.family: theme.mono
   font.pixelSize: 13
   font.bold: true
  }
  BarButton {
   objectName: "flightBarBitrateUp"
   enabled: !videoPresets.busy
   text: "+"
   Layout.preferredWidth: theme.target
   onClicked: videoPresets.stepBitrateMain(1)
   HoverHint { text: "Збільшити бітрейт камери на крок." }
  }
  Rectangle { Layout.preferredWidth: 1; Layout.preferredHeight: 26; color: theme.hover }
  Info {
   objectName: "flightBarLink"
   caption: "Зв’язок" + (root.linkKindLabel ? " · " + root.linkKindLabel : "")
   value: root.linkValue()
   level: root.linkLevel()
   onClicked: root.openHardware()
   LinkGraph { width: root.compact ? 64 : 110; height: 20; values: root.linkHistory }
   HoverHint { text: "Відео за останню хвилину: стовпчик — кадри за секунду, червоний — секунда без відео. Натисніть, щоб побачити все обладнання." }
  }
  Info {
   objectName: "flightBarFc"
   caption: "Польотник"
   value: (root.compact ? "Польотник: " : "") + root.fcValue()
   level: root.fcLevel()
   onClicked: root.openHardware()
  }

  Info {
   objectName: "flightBarStarlinkStatus"
   readonly property bool known: typeof starlinkDish !== "undefined" && starlinkDish !== null
   readonly property var safety: known ? (starlinkDish.safety || ({})) : ({})
   visible: known && (root.dishShown || starlinkDish.available || safety.blocked === true)
   caption: "Starlink"
   value: safety.blocked === true ? safety.text
     : (root.starlinkText !== "" ? root.starlinkText : (known && starlinkDish.available ? (starlinkDish.status.stateText || "стан невідомий") : "антена не відповідає"))
   level: safety.blocked === true ? "problem"
     : (root.starlinkText !== "" ? (root.starlinkText === "на зв’язку" ? "ready" : "attention") : (known && starlinkDish.available ? (starlinkDish.status.stateText === "на зв’язку" ? "ready" : "attention") : "unknown"))
   onClicked: root.openStarlink()
   HoverHint { text: "Стан антени Starlink. Натисніть, щоб побачити подробиці." }
  }

  Text {
   objectName: "flightBarSentence"
   visible: text !== ""
   text: root.sentence()
   color: root.linkLost ? theme.bad : theme.warn
   font.pixelSize: 14
   font.bold: true
   elide: Text.ElideRight
   horizontalAlignment: Text.AlignHCenter
   Layout.fillWidth: true
   Layout.leftMargin: 10
  }
  Item { visible: root.sentence() === ""; Layout.fillWidth: true }

  Text {
   objectName: "flightBarLowSpace"
   visible: dvrRuntime.lowSpace
   text: dvrRuntime.freeSpaceText
   color: root.amber
   font.pixelSize: 12
   font.bold: true
  }
  BarButton {
   objectName: "dvrToggle"
   enabled: dvrRuntime.recording || dvrRuntime.canStart
   text: dvrRuntime.recording ? "■ " + dvrRuntime.elapsedText : "● REC"
   font.bold: true
   onClicked: dvrRuntime.toggle()
   contentItem: Text { text: parent.text; font: parent.font; color: dvrRuntime.recording ? "white" : (parent.enabled ? root.red : root.sub); horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: dvrRuntime.recording ? theme.bad : (parent.hovered ? theme.hover : theme.surface2); border.color: dvrRuntime.recording ? root.red : theme.line }
   HoverHint { text: "Почати або зупинити запис відео (F9). " + dvrRuntime.freeSpaceText }
  }
  BarButton {
   objectName: "broadcastToggle"
   // Shown once an address is set; LIVE is on air, "◉ …" means started and connecting, waiting or retrying.
   visible: broadcastRuntime.destinationSet || broadcastRuntime.active
   enabled: broadcastRuntime.active || broadcastRuntime.canStart
   text: broadcastRuntime.streaming ? "◉ LIVE " + broadcastRuntime.elapsedText : (broadcastRuntime.active ? "◉ …" : "◉ LIVE")
   font.bold: true
   onClicked: broadcastRuntime.toggle()
   contentItem: Text { text: parent.text; font: parent.font; color: broadcastRuntime.streaming ? "white" : (broadcastRuntime.active ? root.amber : (parent.enabled ? root.green : root.sub)); horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: broadcastRuntime.streaming ? theme.ok : (parent.hovered ? theme.hover : theme.surface2); border.color: broadcastRuntime.streaming ? root.green : (broadcastRuntime.active ? root.amber : theme.line) }
   HoverHint { text: (broadcastRuntime.status !== "" ? broadcastRuntime.status + " " : "") + (broadcastRuntime.active ? "Бітрейт " + broadcastRuntime.bitrateText + ". Натисніть, щоб зупинити трансляцію." : "Почати трансляцію (" + broadcastRuntime.contentLabel + ") на " + broadcastRuntime.destinationMasked + ". Налаштування — «Налаштування станції» → «Трансляція».") }
  }
  Text {
   objectName: "broadcastNotice"
   visible: broadcastRuntime.status !== "" && !broadcastRuntime.streaming && (broadcastRuntime.statusLevel === "error" || broadcastRuntime.active)
   text: broadcastRuntime.status
   color: broadcastRuntime.statusLevel === "error" ? root.red : root.sub
   font.pixelSize: 12
   elide: Text.ElideRight
   Layout.maximumWidth: root.compact ? 150 : 240
  }
  BarButton { objectName: "flightMenuToggle"; text: root.compact ? "☰" : "☰ Меню"; onClicked: root.openMenu() }
  BarButton {
   objectName: "flightBarHide"
   text: "▴"
   onClicked: root.hideRequested()
   HoverHint { text: "Сховати панель (F10). Відео займе весь екран." }
  }
  BarButton {
   objectName: "flightBarLeave"
   text: root.compact ? "⌂" : "⌂ Головна"
   onClicked: root.leaveFlight()
   HoverHint { text: "Вийти з екрана польоту. Якщо дрон озброєний, станція перепитає." }
  }
 }
}
