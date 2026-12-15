import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Settings of one camera from the home screen: name, the connection type, moving to the archive, «Чіткість відео» and
// the camera's restart (owner, 2026-12-05 «менше кнопок»; was in «Обладнання» on the flight screen).
// Uhiles, the only camera firmware (owner «Б», 2026-12-08): nothing typed — one status line, the connection type
// (the same choice as on the home card), a read-only «Зв’язок» block, «Польотник».
// Fewer buttons (owner 2026-12-10): no «Зберегти»/«Скасувати» (the name is kept when the window closes), no «Перевірити
// камеру», «Підготувати ще раз», «Перевірити UART», «Задати порт вручну», «Оновити прошивку» (the home card has it):
// the station checks, prepares and finds the flight controller by itself and shows only problems.
// A camera that is not online (owner, 2026-12-05): only when and where it was seen last, its name, «В архів» and
// «Видалити»; the rest comes back by itself as soon as it answers again (also while the window is open).
Popup {
 Theme { id: theme }
 id: root
 objectName: "cameraSettingsDialog"
 onClosed: { save(); if (agentKnown) cameraAgent.watchFor("") }
 property string deviceId: ""
 property var camera: ({})
 property string error: ""
 property bool confirmReboot: false
 property bool confirmDelete: false
 // Online = the home screen's rule: any of its connections answers or is being checked.
 readonly property bool online: {
  var st = connectionsRuntime.statuses[deviceId] || {}
  for (var k in st) if (st[k].state === "available" || st[k].state === "checking") return true
  return false
 }
 readonly property string seenText: !online && deviceId !== "" ? (connectionsRuntime.statuses, devicesModel.lastSeenText(deviceId)) : ""
 // Someone in the group flies this camera now: nothing is done to it from here.
 readonly property string flyingBy: typeof groupServer !== "undefined" && groupServer ? (groupServer.flights[deviceId] || "") : ""
 readonly property bool guardKnown: typeof cameraGuard !== "undefined" && cameraGuard !== null
 readonly property bool fcKnown: typeof fcLink !== "undefined" && fcLink !== null
 // Uhiles: everything shown, nothing typed.
 readonly property bool ours: deviceId !== ""
 readonly property var links: ours ? (connectionsRuntime.statuses, connectionsRuntime.selected, connectionsRuntime.linksFor(deviceId)) : ({})
 readonly property bool agentKnown: typeof cameraAgent !== "undefined" && cameraAgent !== null
 readonly property string healthText: ours && agentKnown ? (cameraAgent.report, cameraAgent.healthFor(deviceId, online, (connectionsRuntime.cameraFacts[deviceId] || {}).video || {})) : ""
 readonly property var fcLine: ours && fcKnown ? (fcLink.text, fcLink.lineFor(deviceId)) : ({})
 readonly property var numbers: ours && agentKnown ? (cameraAgent.report, cameraAgent.numbersFor(deviceId, (connectionsRuntime.cameraFacts[deviceId] || {}).video || {})) : ({})
 readonly property bool numbersKnown: numbers.tempC !== null && numbers.tempC !== undefined || numbers.cpu !== null && numbers.cpu !== undefined || !!numbers.uptimeText
 readonly property bool prepareKnown: typeof cameraPrepare !== "undefined" && cameraPrepare !== null
 readonly property bool addKnown: typeof cameraAdd !== "undefined" && cameraAdd !== null
 // The network the video goes through now: the chosen one that answers.
 readonly property string videoKind: links.chosen && (links[links.chosen] || {}).ok ? links.chosen : ""
 readonly property string verdictText: {
  var parts = ["На зв’язку"]
  if (videoKind) parts.push("відео через " + kindName(videoKind))
  else if (links.chosen) parts.push("вибрана мережа не працює")
  if (numbers.fps) parts.push(numbers.fps + " к/с")
  return parts.join(" · ")
 }
 readonly property color verdictColor: !videoKind ? theme.warn : ((numbers.heatLevel || 0) >= 2 ? theme.caution : ((numbers.heatLevel || 0) === 1 ? theme.warn : theme.ok))
 readonly property bool anyOk: { for (var k in links) if (links[k] && links[k].ok) return true; return false }
 function kindName(kind) { return ({local: "Локальна мережа", cloud: "WireGuard", starlink: "IPv6", static: "Адреса станції"})[kind] || kind }
 readonly property bool hubKnown: typeof wireguardHub !== "undefined" && wireguardHub !== null
 // The pilot's choice, as on the home card's chips (never automatic).
 function choose(kind) {
  if (kind === "cloud" && hubKnown && wireguardHub.state === "absent" && wireguardHub.canInstall) wireguardHub.install()
  // «Адреса станції» not known yet: the station finds the PC's public address and opens the router's port itself.
  if (kind === "static" && (links.static || {}).state === "unconfigured") connectionsRuntime.bindThisNetwork(deviceId)
  connectionsRuntime.select(deviceId, kind)
 }
 // What a connection-kind button shows by itself (owner 2026-12-10): "ok" ✓ green, "bad" ✗ red, "off" grey (not
 // possible here), "checking". Only shown: the station never switches the video to another way by itself.
 function linkMark(kind) {
  var link = links[kind] || {}
  if (link.ok) return "ok"
  if (link.state === "checking") return "checking"
  if (link.state === "unsupported" || link.blocked === true || (kind === "starlink" && !link.address)) return "off"
  if (link.state === "unconfigured") return canChoose(kind) ? "unknown" : "off"
  return "bad"
 }
 function canChoose(kind) {
  var link = links[kind] || {}
  if (link.state === "unsupported" || link.blocked === true) return false
  if (kind === "cloud" && link.state === "unconfigured") return hubKnown && wireguardHub.state === "absent" && wireguardHub.canInstall
  if (kind === "static") return true  // not known yet: the station determines it on the press
  return link.state !== "unconfigured"
 }
 // The short word of a network's row; the reason and the advice are in the hint (linkTip).
 function linkWord(kind) {
  var link = links[kind] || {}
  var chosen = links.chosen === kind
  if (link.ok) return chosen ? "відео йде тут" : "працює"
  if (link.state === "checking") return "перевіряю…"
  if (kind === "starlink" && !link.address) return "немає"
  if (link.blocked) return link.short || "не підходить"
  if (link.state === "unconfigured") return kind === "static" ? "станція визначить сама" : (canChoose(kind) ? "можна ввімкнути" : "не налаштовано")
  return chosen ? "вибрано, не працює" : "не працює"
 }
 // Green = works; amber = the chosen one does not work; grey = not working but not needed; red only when none works.
 function linkTone(kind) {
  var link = links[kind] || {}
  if (link.ok) return theme.ok
  if (link.state === "checking") return theme.unknown
  if (!anyOk && link.state !== "unconfigured" && link.state !== "unsupported" && !link.blocked && !(kind === "starlink" && !link.address)) return theme.bad
  if (links.chosen === kind && anyOk) return theme.warn
  return theme.unknown
 }
 function linkTip(kind) {
  var link = links[kind] || {}
  var lines = []
  var why = link.text || link.reason
  if (why) lines.push(link.ok ? "" : (kind === "starlink" && !link.address ? "" : "Зараз не працює: ") + why)
  if (kind === "static" && link.detail) lines.push(link.detail)
  if (!why) lines.push(kind === "static" ? "Камера шле відео на білу адресу цього ПК; порт на роутері станція відкриває сама." : "Відео піде цим шляхом. Станція сама не перемикає тип.")
  var a = link.address || ""
  if (a) lines.push((kind === "static" ? "Біла адреса ПК і порт: " : "Адреса камери: ") + a)
  return lines.filter(function(x) { return x !== "" }).join("\n")
 }
 property color fg: theme.text
 property color sub: theme.textDim
 property color red: theme.bad
 modal: true
 // A click outside or Esc closes it (owner 2.1.14; the name is saved on close), not while «Перезавантажити / Видалити?»
 // waits: only its buttons then.
 focus: true
 closePolicy: confirmReboot || confirmDelete ? Popup.NoAutoClose : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
 padding: 20
 width: Math.min(520, parent ? parent.width - 40 : 520)
 height: Math.min(implicitHeight, parent ? parent.height - 40 : implicitHeight)
 anchors.centerIn: parent
 background: Rectangle { color: theme.glass; border.color: theme.accent; radius: 12 }

 function show(device, focusKind) {
  deviceId = device.id
  camera = device
  nameField.text = device.name || ""
  error = ""
  confirmReboot = false
  confirmDelete = false
  open()
  nameField.forceActiveFocus()
  // On the home screen no camera is flown: the agent is started for this one, so the status line has numbers.
  if (agentKnown) cameraAgent.watchFor(deviceId)
 }

 function forget() {
  confirmDelete = false
  if (devicesModel.forgetDevice(deviceId)) close()
  else error = "Не вдалося видалити камеру."
 }

 // The name is kept when the window closes (owner 2026-12-10: no «Зберегти»); the station keeps every address itself.
 function save() {
  if (deviceId === "" || nameField.text.trim() === (camera.name || "")) return
  if (devicesModel.updateDevice(deviceId, nameField.text, camera.host, camera.port || 80, camera.notes || "")) camera.name = nameField.text.trim()
 }

 // The title and ✕ stand still; only the rest scrolls under them (owner 2.1.14).
 contentItem: Item {
  implicitHeight: settingsHeader.implicitHeight + 8 + settingsColumn.implicitHeight
 RowLayout {
  id: settingsHeader
  objectName: "cameraSettingsHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  Text { text: "Налаштування камери"; color: root.fg; font.pixelSize: 18; font.bold: true; Layout.fillWidth: true }
  Button { text: "✕"; flat: true; onClicked: root.close() }
 }
 Flickable {
  id: settingsScroll
  objectName: "cameraSettingsScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: settingsHeader.bottom; anchors.topMargin: 8
  contentHeight: settingsColumn.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: settingsScroll.contentHeight > settingsScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
 ColumnLayout {
  id: settingsColumn
  width: settingsScroll.width - theme.scrollGutter // fixed: a width that follows the bar loops with a height that fits the content
  spacing: 8


  Text {
   objectName: "cameraOfflineState"
   visible: !root.online
   text: root.seenText
   color: theme.warn
   font.pixelSize: 13
   font.bold: true
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }

  // Verdict (2.1.26): «На зв’язку · відео через <мережа> · 10 к/с», coloured by level; the numbers are the row below.
  Text {
   objectName: "cameraHealth"
   visible: root.ours && root.online
   text: root.verdictText
   color: root.verdictColor
   font.pixelSize: 16
   font.bold: true
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
   HoverHint { text: root.links.videoWhere ? "Камера шле відео на " + root.links.videoWhere : ""; delay: 600 }
  }
  readonly property var facts: connectionsRuntime.cameraFacts[root.deviceId] || ({})
  // Chip °C (amber when the camera eases the video for heat), CPU %, free flash, uptime; «—» when unknown.
  RowLayout {
   objectName: "cameraNumbers"
   visible: root.ours && root.online
   Layout.fillWidth: true
   spacing: 8
   Repeater {
    model: [
     {key: "temp", label: "Чип", value: root.numbers.tempC !== null && root.numbers.tempC !== undefined ? Math.round(root.numbers.tempC) + " °C" : "—", level: root.numbers.heatLevel || 0},
     {key: "cpu", label: "Процесор", value: root.numbers.cpu !== null && root.numbers.cpu !== undefined ? root.numbers.cpu + " %" : "—", level: 0},
     {key: "flash", label: "Флеш вільно", value: settingsColumn.facts.freeMb ? String(settingsColumn.facts.freeMb).replace(".", ",") + " МБ" : "—", level: 0},
     {key: "uptime", label: "Працює", value: root.numbers.uptimeText || "—", level: 0}
    ]
    Rectangle {
     id: tile
     required property var modelData
     objectName: "cameraNumber-" + modelData.key
     Layout.fillWidth: true
     Layout.preferredWidth: 1
     implicitHeight: 52
     radius: 8
     color: modelData.level >= 2 ? theme.badTint : (modelData.level === 1 ? theme.warnTint : theme.surface2)
     border.width: 1
     border.color: modelData.level >= 2 ? theme.caution : (modelData.level === 1 ? theme.warn : theme.line)
     ColumnLayout {
      anchors.centerIn: parent
      spacing: 0
      Text { text: tile.modelData.label; color: root.sub; font.pixelSize: 12; Layout.alignment: Qt.AlignHCenter }
      Text {
       text: tile.modelData.value
       color: tile.modelData.level >= 2 ? theme.caution : (tile.modelData.level === 1 ? theme.warn : root.fg)
       font.pixelSize: 16; font.bold: true
       Layout.alignment: Qt.AlignHCenter
      }
     }
     HoverHint { text: tile.modelData.level > 0 ? "Чип гарячий: камера сама знижує бітрейт, відео не зупиняється." : ""; delay: 400 }
    }
   }
  }
  Text {
   objectName: "cameraNumbersReason"
   visible: root.ours && root.online && !root.numbersKnown && text !== ""
   text: root.numbers.reason || ""
   color: root.sub
   font.pixelSize: 13
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // Name and the ID in one row: the ID is given when the camera is added and never changes.
  RowLayout {
   Layout.fillWidth: true
   spacing: 10
   Text { text: "Назва"; color: root.sub; font.pixelSize: 14 }
   TextField { id: nameField; objectName: "cameraNameField"; Layout.fillWidth: true; maximumLength: 80; font.pixelSize: 14; placeholderText: "Без назви" }
   Text {
    objectName: "cameraCode"
    visible: (root.camera.code || "") !== ""
    text: "ID " + (root.camera.code || "") + " · не змінюється"
    color: root.sub
    font.pixelSize: 13
    HoverHint { text: "ID дається, коли камеру додають, і не змінюється. На головному екрані без назви показується ID." }
   }
  }
  // A camera named first by another station keeps its ID (one drone = one ID); its short code may match another here.
  Text {
   objectName: "cameraCodeClash"
   visible: root.online && text !== ""
   text: root.camera.codeClash ? "⚠ Такий самий ID має камера «" + root.camera.codeClash + "». Розрізняйте їх за назвою." : ""
   color: theme.caution
   font.pixelSize: 12
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // The firmware: «Uhiles 2.1.25» and, when a newer one is pinned, the card's compact «↑ 2.1.26» (HomePanel, #638).
  RowLayout {
   objectName: "cameraFirmwareRow"
   visible: root.ours && root.online && settingsColumn.facts.firmware
   Layout.fillWidth: true
   spacing: 10
   Text { text: "Прошивка"; color: root.sub; font.pixelSize: 14 }
   Text { objectName: "cameraFirmwareName"; text: settingsColumn.facts.firmware || ""; color: root.fg; font.pixelSize: 14; font.bold: true }
   Button {
    id: updateButton
    objectName: "cameraUpdate"
    readonly property var block: root.prepareKnown ? (cameraPrepare.states, devicesModel.items, cameraPrepare.blockFor(root.deviceId)) : ({})
    readonly property bool pinned: block.state === "update"
    readonly property bool updating: root.addKnown && cameraAdd.updating && cameraAdd.deviceId === root.deviceId
    readonly property string version: { var m = /\d+(\.\d+)+/.exec(String((block.update || {}).label || "")); return m ? m[0] : "" }
    visible: pinned && !updating
    enabled: root.flyingBy === ""
    text: version ? "↑ " + version : "↑"
    Layout.preferredHeight: 30
    onClicked: { var id = root.deviceId; root.close(); cameraAdd.update(id) }
    background: Rectangle { radius: 8; color: updateButton.hovered ? theme.accentHover : theme.accent }
    leftPadding: 9; rightPadding: 9; topPadding: 0; bottomPadding: 0
    contentItem: Text { text: updateButton.text; color: theme.onAccent; font.bold: true; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    HoverHint { text: "Оновити до " + updateButton.version + ". Станція спитає один раз і сама оновить камеру по мережі (≈5 хв, лише на землі, без пропелерів)." }
   }
   Item { Layout.fillWidth: true }
  }
  Text { objectName: "cameraOfflineError"; visible: !root.online && text !== ""; text: root.error; color: root.red; wrapMode: Text.WordWrap; Layout.fillWidth: true }

  // Without the camera: to the archive or forgotten completely (owner, 2026-12-05).
  RowLayout {
   objectName: "cameraOfflineActions"
   visible: !root.online && !root.confirmDelete
   Layout.fillWidth: true
   Layout.topMargin: 6
   spacing: 8
   Button {
    objectName: "cameraOfflineArchive"
    text: "В архів"
    onClicked: { if (devicesModel.archiveDevice(root.deviceId)) root.close() }
    HoverHint { text: "Камера зникне з головного екрана. Повернути або остаточно видалити її можна в архіві." }
   }
   Button {
    objectName: "cameraDelete"
    text: "Видалити"
    onClicked: root.confirmDelete = true
    HoverHint { text: "Станція повністю забуде камеру: назву, пароль, пресети, адреси. Знайдена знову, вона буде новою." }
   }
   Item { Layout.fillWidth: true }
  }
  RowLayout {
   objectName: "cameraDeleteRow"
   visible: !root.online && root.confirmDelete
   Layout.fillWidth: true
   Layout.topMargin: 6
   spacing: 8
   Text { text: "Станція повністю забуде цю камеру: назву, пароль, пресети, адреси. Видалити?"; color: theme.warn; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
   Button { objectName: "cameraDeleteYes"; text: "Так, видалити"; highlighted: true; onClicked: root.forget() }
   Button { text: "Скасувати"; flat: true; onClicked: root.confirmDelete = false }
  }

  // Everything below needs the camera: shown only while it is online.
  ColumnLayout {
   id: onlineBox
   objectName: "cameraOnlineSettings"
   visible: root.online
   Layout.fillWidth: true
   spacing: 8
   readonly property var facts: settingsColumn.facts

  // Uhiles: the type the pilot chose + what the station knows, read-only (owner «Б», 2026-12-08).
  ColumnLayout {
   objectName: "cameraOursLinks"
   visible: root.ours
   Layout.fillWidth: true
   spacing: 6
   Text { text: "Мережі камери"; color: root.sub; font.pixelSize: 13; Layout.topMargin: 4 }
   // The networks ONCE: a row per network, the active one says «відео йде тут»; a click chooses it. A network that does
   // not work while another one does is grey (the reason is in the hint); red only when none works.
   Repeater {
    model: [{key: "local", label: "Локальна мережа"}, {key: "starlink", label: "IPv6"}, {key: "static", label: "Адреса станції"}, {key: "cloud", label: "WireGuard"}]
    Button {
     id: kindButton
     required property var modelData
     objectName: "cameraLinkChoice-" + modelData.key
     readonly property bool chosen: root.links.chosen === modelData.key
     readonly property string mark: root.linkMark(modelData.key)
     readonly property bool choosable: chosen || root.canChoose(modelData.key)
     readonly property string word: root.linkWord(modelData.key)
     readonly property color tone: root.linkTone(modelData.key)
     flat: true
     highlighted: chosen
     Layout.fillWidth: true
     implicitHeight: 38
     onClicked: if (choosable) root.choose(modelData.key)
     background: Rectangle {
      radius: 8
      color: kindButton.chosen ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, kindButton.hovered ? 0.34 : 0.24) : (kindButton.hovered && kindButton.choosable ? theme.hover : theme.surface2)
      border.width: kindButton.chosen ? 2 : 1
      border.color: kindButton.chosen ? theme.accent : theme.line
     }
     contentItem: RowLayout {
      spacing: 8
      Text { text: "●"; color: kindButton.tone; font.pixelSize: 14; Layout.leftMargin: 4 }
      Text {
       objectName: "cameraLink-" + kindButton.modelData.key
       text: kindButton.modelData.label + " — " + kindButton.word
       color: kindButton.mark === "off" || (kindButton.mark === "bad" && kindButton.tone === theme.unknown) ? theme.textFaint : (kindButton.chosen ? root.fg : kindButton.tone === theme.ok ? root.fg : root.sub)
       font.pixelSize: 14
       font.bold: kindButton.chosen
       elide: Text.ElideRight
       Layout.fillWidth: true
      }
     }
     HoverHint { text: root.linkTip(modelData.key) }
    }
   }
   Text {
    objectName: "cameraFcLine"
    visible: root.fcKnown
    text: "Польотник: " + (root.fcLine.text || "—")
    color: root.fcLine.ok === true ? theme.ok : (root.fcLine.ok === false ? theme.warn : root.sub)
    font.pixelSize: 13
    wrapMode: Text.WordWrap
    Layout.fillWidth: true
    Layout.topMargin: 4
   }
   // «Не вважати за проблему» of the GPS warning (owner 2026-12-10, Б) is given back here, for this drone.
   RowLayout {
    objectName: "cameraGpsIgnored"
    readonly property bool known: typeof gpsSource !== "undefined" && gpsSource !== null
    visible: known && root.deviceId !== "" && (gpsSource.ignored, gpsSource.ignoredFor(root.deviceId))
    Layout.fillWidth: true
    Text { text: "GPS: попередження вимкнено для цього дрона"; color: root.sub; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Button { objectName: "cameraGpsIgnoredBack"; text: "Повернути"; onClicked: gpsSource.setIgnoredFor(root.deviceId, false) }
   }
   Text { objectName: "cameraOursError"; visible: text !== ""; text: root.error; color: root.red; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  }

  // Bottom: only the restart (never in flight) and «В архів» (owner 2026-12-10).
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 4; color: theme.line }
  Text { visible: root.flyingBy !== ""; text: "Зараз на цій камері летить " + root.flyingBy + ": обслуговування — лише на землі."; color: theme.warn; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  RowLayout {
   visible: !root.confirmReboot
   Layout.fillWidth: true
   spacing: 8
  Button {
   objectName: "cameraReboot"
   visible: root.guardKnown
   enabled: root.guardKnown && !cameraGuard.busy && root.flyingBy === ""
   text: "⟳ Перезавантажити камеру"
   onClicked: root.confirmReboot = true
   HoverHint { text: "Камера перезапуститься; відео зникне приблизно на хвилину. Лише на землі." }
  }
  Button {
   objectName: "cameraArchive"
   text: "В архів"
   onClicked: { if (devicesModel.archiveDevice(root.deviceId)) root.close() }
   HoverHint { text: "Камера зникне з головного екрана. Повернути або остаточно видалити її можна в архіві." }
  }
   Item { Layout.fillWidth: true }
  }
  RowLayout {
   objectName: "cameraRebootRow"
   visible: root.confirmReboot
   Layout.fillWidth: true
   spacing: 8
   Text { text: "Відео зникне приблизно на хвилину. Перезавантажити?"; color: theme.warn; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
   Button { objectName: "cameraRebootYes"; text: "Так"; highlighted: true; onClicked: { root.confirmReboot = false; cameraGuard.rebootFor(root.deviceId) } }
   Button { text: "Скасувати"; flat: true; onClicked: root.confirmReboot = false }
  }
  // What the restart said, for this camera only.
  Text {
   objectName: "cameraRebootResult"
   readonly property bool mine: root.guardKnown && cameraGuard.reportFor === root.deviceId
   visible: mine && text !== ""
   text: mine ? cameraGuard.message : ""
   color: root.sub
   font.pixelSize: 12; wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }

  }

 }
 }
 }
}
