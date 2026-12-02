import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Static strip above the flight video. Only what matters in the air lives here:
// the vehicle, one link block, one flight-controller block, recording, menu, hide, exit.
// Everything set once (preflight, OSD, presets, streams) is in the menu.
Rectangle {
 Theme { id: theme }
 id: root
 signal openPresets(int channel, string name)
 signal openHardware()
 signal openConnection()
 signal openStarlink()
 signal openBroadcastSettings()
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
 // Which stream the keys 1…0 act on (the one on the big screen): its row is marked.
 property int keysChannel: 0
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
 implicitHeight: Math.max(44, streamRows.length * 17 + 8)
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
  var parts = []
  parts.push("дрон " + (root.droneMs >= 0 ? root.droneMs + " мс" : "—"))
  var server = typeof groupServer !== "undefined" && groupServer ? groupServer.serverPingMs : -1
  if (server === 0) parts.push("сервер тут")
  else if (server > 0) parts.push("сервер " + server + " мс")
  else if (server === -2) parts.push("сервер не відповідає")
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
 // The delay to the drone over the chosen link (ms), -1 unknown.
 readonly property int droneMs: linkStatus.state === "available" && linkStatus.latencyMs !== null && linkStatus.latencyMs !== undefined ? Number(linkStatus.latencyMs)
   : (linkStatus.label && /^(\d+) мс/.test(linkStatus.label) ? Number(/^(\d+)/.exec(linkStatus.label)[1]) : -1)
 // The main stream and every stream open in a window: one row each.
 readonly property var streamRows: {
  var rows = [{number: 1, channel: 0, name: "Кам 1", fps: linkFps, kbps: bitrateKbps, main: true}]
  var known = typeof extraWindows !== "undefined" && extraWindows
  var wins = known ? extraWindows.windows : []
  var sources = known ? extraWindows.sources : []
  for (var i = 0; i < wins.length; i++) {
   var win = wins[i]
   if (!win.open || win.kind !== "video") continue
   var channel = win.channel === undefined ? -1 : win.channel
   rows.push({number: win.number || (i + 2), channel: channel, name: win.name || "", fps: win.fps || 0, kbps: win.kbps || 0, main: false})
  }
  return rows
 }
 // The last minute of the link, once a second: the bar's ping graph and the «Зв’язок» charts.
 property var history: ({})
 property int outages: 0
 onLinkLostChanged: if (linkLost) outages++
 function push(list, value) { var out = (list || []).slice(Math.max(0, (list || []).length - 59)); out.push(value); return out }
 Timer {
  interval: 1000; repeat: true; running: true
  onTriggered: {
   var h = root.history, d = typeof linkDoctor !== "undefined" && linkDoctor && linkDoctor.details ? linkDoctor.details : {}
   var server = typeof groupServer !== "undefined" && groupServer ? groupServer.serverPingMs : -1
   var dish = typeof starlinkDish !== "undefined" && starlinkDish && starlinkDish.available ? (starlinkDish.status || {}) : null
   var set = typeof videoPresets !== "undefined" && videoPresets ? Number(videoPresets.bitrateKbps || 0) : 0
   var rows = root.streamRows
   root.history = {
    drone: root.push(h.drone, root.linkLost ? -1 : (root.droneMs >= 0 ? root.droneMs : null)),
    server: root.push(h.server, server > 0 ? server : (server === -2 ? -1 : null)),
    fps: root.push(h.fps, root.linkFps),
    fps2: root.push(h.fps2, rows.length > 1 ? rows[1].fps : null),
    fps3: root.push(h.fps3, rows.length > 2 ? rows[2].fps : null),
    loss: root.push(h.loss, d.hasStream ? Number(d.lossPct || 0) : null),
    jitter: root.push(h.jitter, d.hasStream ? Number(d.jitterMs || 0) : null),
    kbps: root.push(h.kbps, d.hasStream ? Number(d.kbps || 0) : null),
    setKbps: root.push(h.setKbps, set > 0 ? set : null),
    screen: root.push(h.screen, root.droneMs >= 0 ? Math.round(root.droneMs / 2 + 60 + Number(d.smoothingMs || 0)) : null),
    dishMs: root.push(h.dishMs, dish ? Number(dish.latencyMs || 0) : null),
    dishDrop: root.push(h.dishDrop, dish ? Number(dish.dropPct || 0) : null)
   }
  }
 }
 // The 🔧 dot: the worst of what the «Обладнання» panel checks.
 function hardwareLevel() {
  var bad = false, warn = false
  if (linkLost || video.state === "error") bad = true
  if (telemetry.connected !== true && fcSeen) bad = true
  if (typeof controllerRuntime !== "undefined" && controllerRuntime && controllerRuntime.health === "problem") bad = true
  var health = typeof cameraFeatures !== "undefined" && cameraFeatures ? ((cameraFeatures.features || {}).health || {}) : {}
  if (health.videoService === false) bad = true
  if ((health.tempC || 0) >= 90) warn = true
  var d = typeof linkDoctor !== "undefined" && linkDoctor && linkDoctor.details ? linkDoctor.details : {}
  if (linkKind !== "" && linkKind !== "local" && d.internet === false) bad = true
  if (linkKind === "cloud" && typeof connectionsRuntime !== "undefined" && connectionsRuntime && connectionsRuntime.zerotierState !== "ok") bad = true
  if (typeof starlinkDish !== "undefined" && starlinkDish && starlinkDish.available && (((starlinkDish.status || {}).alerts || []).length || (starlinkDish.status || {}).currentlyObstructed)) warn = true
  if (typeof dvrRuntime !== "undefined" && dvrRuntime && dvrRuntime.lowSpace) warn = true
  if (linkWarning) warn = true
  return bad ? "problem" : (warn ? "attention" : "ready")
 }
 // The group server's delay: looked at every 5 s while the bar is shown.
 Timer { interval: 5000; repeat: true; triggeredOnStart: true; running: root.visible && typeof groupServer !== "undefined" && groupServer !== null; onTriggered: groupServer.measurePing() }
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
  Layout.preferredHeight: 34
  Layout.minimumWidth: 34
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

  // One row per stream: number · preset · frames · delay to the drone · real bitrate; a click opens
  // that stream's presets, − / + beside a manual preset (owner decision).
  Column {
   objectName: "flightBarStreams"
   spacing: 1
   Layout.alignment: Qt.AlignVCenter
   Repeater {
    // By count, not by the list: the rows stay (and a menu stays open) while their numbers change.
    model: root.streamRows.length
    delegate: Button {
     id: row
     required property int index
     readonly property var modelData: root.streamRows[index] || ({number: 0, channel: -1, name: "", fps: 0, kbps: 0, main: false})
     objectName: "flightBarStream" + modelData.number
     flat: true
     padding: 0
     height: 16
     readonly property bool camera: modelData.channel >= 0
     readonly property bool auto: (videoPresets.label, videoPresets.autoFor(modelData.channel))
     readonly property bool keys: row.camera && modelData.channel === root.keysChannel
     background: Rectangle { radius: 4; color: row.hovered ? theme.surface2 : (row.keys ? theme.okTint : "transparent"); border.color: row.keys ? theme.ok : "transparent" }
     contentItem: RowLayout {
      spacing: 6
      Rectangle {
       Layout.preferredWidth: 15; Layout.preferredHeight: 14; radius: 4
       color: modelData.main ? theme.okTint : theme.hover
       Text { anchors.centerIn: parent; text: modelData.number; color: root.fg; font.pixelSize: 10; font.bold: true }
      }
      Text {
       Layout.preferredWidth: 92
       text: row.camera ? ((videoPresets.label, videoPresets.shortLabelFor(modelData.channel)) || "Як у камері") : "—"
       color: root.fg; font.pixelSize: 11; font.bold: true; elide: Text.ElideRight
      }
      Text { Layout.preferredWidth: 44; text: modelData.fps > 0 ? modelData.fps + " к/с" : "— к/с"; color: modelData.fps > 0 ? root.fg : root.sub; font.pixelSize: 11; font.family: theme.mono }
      Text { Layout.preferredWidth: 46; text: root.droneMs >= 0 ? root.droneMs + " мс" : "— мс"; color: root.sub; font.pixelSize: 11; font.family: theme.mono }
      Text { Layout.preferredWidth: 72; text: modelData.kbps > 0 ? (modelData.kbps / 1000).toFixed(1).replace(".", ",") + " Мбіт/с" : "— Мбіт/с"; color: modelData.kbps > 0 ? root.fg : root.sub; font.pixelSize: 11; font.family: theme.mono }
      Button {
       objectName: "flightBarBitrateDown" + modelData.number
       visible: row.camera && !row.auto && !setupSim.active  // in the simulation the presets only
       enabled: !videoPresets.busy
       Layout.preferredWidth: 18; Layout.preferredHeight: 14; padding: 0
       text: "−"; font.pixelSize: 11
       onClicked: videoPresets.stepBitrateFor(modelData.channel, -1)
       HoverHint { text: "Зменшити бітрейт цього потоку на крок" + (modelData.main ? " (клавіша −)." : ".") }
      }
      Button {
       objectName: "flightBarBitrateUp" + modelData.number
       visible: row.camera && !row.auto && !setupSim.active  // in the simulation the presets only
       enabled: !videoPresets.busy
       Layout.preferredWidth: 18; Layout.preferredHeight: 14; padding: 0
       text: "+"; font.pixelSize: 11
       onClicked: videoPresets.stepBitrateFor(modelData.channel, 1)
       HoverHint { text: "Збільшити бітрейт цього потоку на крок" + (modelData.main ? " (клавіша +)." : ".") }
      }
     }
     onClicked: { presetMenu.channel = row.camera ? modelData.channel : -1; presetMenu.streamName = modelData.name; presetMenu.popup(row, 0, row.height) }
     HoverHint { text: "Кам " + modelData.number + (row.camera ? ": натисніть, щоб вибрати пресет." + (row.keys ? " Клавіші 1…0 діють на цей потік (він на весь екран)." : "") : ": якість цього потоку станція змінювати не може (прошивка камери не дає).") }
    }
   }
  }
  Menu {
   id: presetMenu
   objectName: "flightBarPresetMenu"
   background: Rectangle { implicitWidth: 220; color: theme.glass; border.color: theme.lineStrong; radius: 8 }
   property int channel: 0
   property string streamName: ""
   property var items: []
   property bool auto: false
   // Only the preset in use is marked (one ✓): the marks come from the station, not from clicks.
   function refresh() {
    if (channel < 0) { items = []; auto = false; return }
    items = videoPresets.presetsFor(channel)
    auto = videoPresets.autoFor(channel)
   }
   onAboutToShow: refresh()
   Connections { target: videoPresets; function onChanged() { if (presetMenu.visible) presetMenu.refresh() } }
   MenuItem {
    objectName: "flightBarPresetAuto"
    text: presetMenu.channel >= 0 ? (presetMenu.auto ? "✓  1 · Авто" : "     1 · Авто") : "Прошивка камери не дає змінювати якість"
    enabled: presetMenu.channel >= 0
    onTriggered: videoPresets.chooseFor(presetMenu.channel, "1")
   }
   Instantiator {
    model: presetMenu.items
    delegate: MenuItem {
     required property var modelData
     text: (modelData.active ? "✓  " : "     ") + modelData.key + " · " + modelData.name
     onTriggered: videoPresets.chooseFor(presetMenu.channel, modelData.key)
    }
    onObjectAdded: function(index, object) { presetMenu.insertItem(index + 1, object) }
    onObjectRemoved: function(index, object) { presetMenu.removeItem(object) }
   }
   MenuSeparator { visible: presetMenu.channel >= 0 }
   MenuItem { visible: presetMenu.channel >= 0 && !setupSim.active; height: visible ? implicitHeight : 0; text: "Налаштувати пресети й межі «Авто»…"; onTriggered: root.openPresets(presetMenu.channel, presetMenu.streamName) }
  }
  Rectangle { Layout.preferredWidth: 1; Layout.preferredHeight: 26; color: theme.hover }
  Info {
   objectName: "flightBarLink"
   caption: "Зв’язок" + (root.linkKindLabel ? " · " + root.linkKindLabel : "")
   value: root.linkValue()
   level: root.linkLevel()
   onClicked: root.openConnection()
   PingGraph { objectName: "flightBarPingGraph"; width: root.compact ? 60 : 96; height: 18; values: root.history.drone || [] }
   HoverHint { text: "Тип зв’язку, пінг до дрона і до сервера групи. Графік — пінг за останню хвилину: зелений до 100 мс, жовтий до 200 мс, червоний — більше або немає відповіді. Натисніть — графіки зв’язку." }
  }
  // «Обладнання» between «Зв’язок» and Starlink (owner, 2026-12-02): a diagnostic panel; the dot says at a glance if anything does not work.
  BarButton {
   objectName: "flightBarHardware"
   readonly property string level: root.hardwareLevel()
   // A word instead of the wrench (owner, 2026-12-02); the dot before it says the state.
   text: "Обладнання"
   leftPadding: 24; rightPadding: 10
   onClicked: root.openHardware()
   Rectangle {
    objectName: "flightBarHardwareDot"
    width: 9; height: 9; radius: 4.5
    anchors.left: parent.left; anchors.leftMargin: 9; anchors.verticalCenter: parent.verticalCenter
    color: parent.level === "problem" ? theme.bad : (parent.level === "attention" ? theme.warn : theme.ok)
   }
   HoverHint { text: parent.level === "problem" ? "Обладнання: щось не працює. Натисніть, щоб побачити що." : (parent.level === "attention" ? "Обладнання: щось потребує уваги." : "Обладнання: усе працює.") }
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
   // In the simulation REC is shown only: nothing is written.
   onClicked: setupSim.active ? setupSim.toggleRecording() : dvrRuntime.toggle()
   contentItem: Text { text: parent.text; font: parent.font; color: dvrRuntime.recording ? "white" : (parent.enabled ? root.red : root.sub); horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: dvrRuntime.recording ? theme.bad : (parent.hovered ? theme.hover : theme.surface2); border.color: dvrRuntime.recording ? root.red : theme.line }
   HoverHint { text: "Почати або зупинити запис відео (F9). " + dvrRuntime.freeSpaceText }
  }
  BarButton {
   objectName: "broadcastToggle"
   // Always beside REC (owner, 2026-12-02). LIVE is on air, "◉ …" means started and connecting, waiting
   // or retrying; without an address it is grey and opens the broadcast settings.
   readonly property bool ready: broadcastRuntime.destinationSet || broadcastRuntime.active
   enabled: !ready || broadcastRuntime.active || broadcastRuntime.canStart
   text: broadcastRuntime.streaming ? "◉ LIVE " + broadcastRuntime.elapsedText : (broadcastRuntime.active ? "◉ …" : "◉ LIVE")
   font.bold: true
   onClicked: !ready ? root.openBroadcastSettings() : (setupSim.active ? setupSim.toggleBroadcast() : broadcastRuntime.toggle())
   contentItem: Text { text: parent.text; font: parent.font; color: broadcastRuntime.streaming ? "white" : (broadcastRuntime.active ? root.amber : (parent.enabled && parent.ready ? root.green : root.sub)); horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: broadcastRuntime.streaming ? theme.ok : (parent.hovered ? theme.hover : theme.surface2); border.color: broadcastRuntime.streaming ? root.green : (broadcastRuntime.active ? root.amber : theme.line) }
   HoverHint { text: !parent.ready ? "Трансляцію ще не налаштовано. Натисніть — відкриються «Налаштування станції» → «Трансляція»: вставте адресу сервера (наприклад, rtmp://… з YouTube або Facebook). Решту станція підбере сама." : (broadcastRuntime.status !== "" ? broadcastRuntime.status + " " : "") + (broadcastRuntime.active ? "Бітрейт " + broadcastRuntime.bitrateText + ". Натисніть, щоб зупинити трансляцію." : "Почати трансляцію (" + broadcastRuntime.contentLabel + ") на " + broadcastRuntime.destinationMasked + ". Налаштування — «Налаштування станції» → «Трансляція».") }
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
  BarButton { objectName: "flightMenuToggle"; text: "☰"; onClicked: root.openMenu(); HoverHint { text: "Меню" } }
  BarButton {
   objectName: "flightBarHide"
   text: "▴"
   onClicked: root.hideRequested()
   HoverHint { text: "Сховати панель (F10). Відео займе весь екран." }
  }

 }
}
