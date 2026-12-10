import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Settings of one camera from the home screen: name, addresses for every
// connection type, firmware and moving to the archive, and «Обслуговування»: what is rarely needed and never in
// flight (owner, 2026-12-05 «менше кнопок»; was in «Обладнання» on the flight screen).
// Uhiles, the only camera firmware (owner «Б», 2026-12-08): nothing typed — one status line, the connection type
// (the same choice as on the home card), a read-only «Зв’язок» block, «Польотник», and «Оновити прошивку» only when
// an update exists.
// A camera that is not online (owner, 2026-12-05): only when and where it was seen last, its name, «В архів» and
// «Видалити»; the rest comes back by itself as soon as it answers again (also while the window is open).
Popup {
 Theme { id: theme }
 id: root
 objectName: "cameraSettingsDialog"
 property string deviceId: ""
 property var camera: ({})
 property string error: ""
 property bool confirmReboot: false
 property bool manualOpen: false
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
 readonly property bool prepareKnown: typeof cameraPrepare !== "undefined" && cameraPrepare !== null
 // The station found this camera's flight controller (or its port was set by hand): then no UART buttons.
 readonly property bool hasFc: fcKnown && deviceId !== "" ? (fcLink.text, fcLink.manual, fcLink.hasFcFor(deviceId)) : false
 // «Підготувати ще раз» only when the «Підготовка» line has ✗ (owner).
 readonly property bool prepareFailed: {
  if (!prepareKnown || deviceId === "") return false
  var states = cameraPrepare.states
  if ((cameraPrepare.blockFor(deviceId) || {}).problem === true) return true
  var p = cameraPrepare.preparedFor(deviceId)
  return !!p.v && (!p.agent || !p.guard || !p.video || (p.password !== "own" && p.password !== "group" && p.password !== "key"))
 }
 // Uhiles: everything shown, nothing typed.
 readonly property bool ours: deviceId !== ""
 readonly property var links: ours ? (connectionsRuntime.statuses, connectionsRuntime.selected, connectionsRuntime.linksFor(deviceId)) : ({})
 readonly property bool agentKnown: typeof cameraAgent !== "undefined" && cameraAgent !== null
 readonly property string healthText: ours && agentKnown ? (cameraAgent.report, cameraAgent.healthFor(deviceId, online, (connectionsRuntime.cameraFacts[deviceId] || {}).video || {})) : ""
 readonly property var fcLine: ours && fcKnown ? (fcLink.text, fcLink.lineFor(deviceId)) : ({})
 readonly property bool addKnown: typeof cameraAdd !== "undefined" && cameraAdd !== null
 // «Є нова прошивка» (camera_prepare «update», firmware_pin.update_for): the only time Uhiles shows «Прошивка камери».
 readonly property var updateBlock: ours && prepareKnown ? (cameraPrepare.states, cameraPrepare.blockFor(deviceId)) : ({})
 readonly property bool hasUpdate: updateBlock.state === "update"
 readonly property bool hubKnown: typeof wireguardHub !== "undefined" && wireguardHub !== null
 // The pilot's choice, as on the home card's chips (never automatic).
 function choose(kind) {
  if (kind === "cloud" && hubKnown && wireguardHub.state === "absent" && wireguardHub.canInstall) wireguardHub.install()
  // «Адреса станції» not known yet: the station finds the PC's public address and opens the router's port itself.
  if (kind === "static" && (links.static || {}).state === "unconfigured") connectionsRuntime.bindThisNetwork(deviceId)
  connectionsRuntime.select(deviceId, kind)
 }
 function canChoose(kind) {
  var link = links[kind] || {}
  if (link.state === "unsupported" || link.blocked === true) return false
  if (kind === "cloud" && link.state === "unconfigured") return hubKnown && wireguardHub.state === "absent" && wireguardHub.canInstall
  if (kind === "static") return true  // not known yet: the station determines it on the press
  return link.state !== "unconfigured"
 }
 function linkLine(kind) {
  var link = links[kind] || {}
  var name = ({local: "Локальна мережа", cloud: "WireGuard", starlink: "IPv6", static: "Адреса станції"})[kind]
  if (kind === "static") {
   // station_reach: the router's port, the camera's test packet, or why it cannot work on this network.
   if (link.ok) return name + ": " + link.address + " ✓" + (link.detail ? " · " + link.detail : "")
   if (link.blocked) return name + ": ✗ " + (link.text || link.reason)
   if (link.state === "unconfigured" && !link.text) return name + ": станція визначить адресу ПК, коли виберете"
   return name + ": " + (link.address ? link.address + " · " : "") + (link.text || link.reason || "чекає камеру") + (link.detail ? " (" + link.detail + ")" : "")
  }
  if (link.ok) return name + ": " + link.address + " ✓"
  if (link.state === "checking") return name + ": " + (link.address || "—") + " · перевіряю…"
  if (kind === "starlink" && !link.address) return name + ": немає (" + (link.reason || "у камери немає IPv6") + ")"
  return name + ": " + (link.address ? link.address + " " : "") + "✗ " + (link.reason || "не відповідає")
 }
 property color fg: theme.text
 property color sub: theme.textDim
 property color red: theme.bad
 modal: true
 padding: 20
 width: Math.min(520, parent ? parent.width - 40 : 520)
 height: Math.min(implicitHeight, parent ? parent.height - 40 : implicitHeight)
 anchors.centerIn: parent
 background: Rectangle { color: theme.glass; border.color: theme.accent; radius: 12 }

 function show(device, focusKind) {
  deviceId = device.id
  camera = device
  nameField.text = device.name
  error = ""
  confirmReboot = false
  confirmDelete = false
  manualOpen = false
  open()
  nameField.forceActiveFocus()
 }

 function forget() {
  confirmDelete = false
  if (devicesModel.forgetDevice(deviceId)) close()
  else error = "Не вдалося видалити камеру."
 }

 function save() {
  // Only the name is typed; the station keeps every address itself.
  if (nameField.text.trim() !== camera.name && !devicesModel.updateDevice(deviceId, nameField.text, camera.host, camera.port || 80, camera.notes || "")) {
   error = "Не вдалося зберегти назву."
   return
  }
  close()
 }

 contentItem: Flickable {
  id: settingsScroll
  implicitHeight: settingsColumn.implicitHeight
  contentHeight: settingsColumn.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: settingsScroll.contentHeight > settingsScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
 ColumnLayout {
  id: settingsColumn
  width: settingsScroll.width - (settingsScroll.contentHeight > settingsScroll.height ? theme.scrollGutter : 0)
  spacing: 8

  RowLayout {
   Layout.fillWidth: true
   Text { text: "Налаштування камери"; color: root.fg; font.pixelSize: 18; font.bold: true; Layout.fillWidth: true }
   Button { text: "✕"; flat: true; onClicked: root.close() }
  }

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

  // One line: on link, chip temperature, CPU, uptime, bitrate + frames (the agent's status; «—» when unknown).
  Text {
   objectName: "cameraHealth"
   visible: root.ours && root.online && text !== ""
   text: root.healthText
   color: root.fg
   font.pixelSize: 13
   font.bold: true
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  readonly property var facts: connectionsRuntime.cameraFacts[root.deviceId] || ({})
  Text {
   objectName: "cameraFactsSummary"
   visible: root.online && text !== ""
   text: parent.facts.summary ? "Камера: " + parent.facts.summary : ""
   color: root.sub
   font.pixelSize: 12
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // The camera's ID is given when it is added and never changes; the name is the pilot's choice.
  RowLayout {
   visible: root.online
   Layout.fillWidth: true
   spacing: 8
   Text { text: "ID камери"; color: root.sub; font.pixelSize: 12 }
   Text { objectName: "cameraCode"; text: root.camera.code || ""; color: root.fg; font.bold: true; font.pixelSize: 15; font.family: "Consolas"; font.letterSpacing: 1 }
   Text { text: "не змінюється"; color: theme.textFaint; font.pixelSize: 11; Layout.fillWidth: true }
  }
  // A camera named first by another station keeps its ID (one drone = one ID); its short code may match another here.
  Text {
   objectName: "cameraCodeClash"
   visible: root.online && text !== ""
   text: root.camera.codeClash ? "⚠ Такий самий ID має камера «" + root.camera.codeClash + "». Розрізняйте їх за назвою." : ""
   color: theme.caution
   font.pixelSize: 11
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  Text { text: "Назва (необов’язково)"; color: root.sub; font.pixelSize: 12 }
  TextField { id: nameField; objectName: "cameraNameField"; Layout.fillWidth: true; maximumLength: 80; placeholderText: "Без назви — на головному екрані буде ID " + (root.camera.code || "") }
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
   Text { text: "Тип підключення"; color: root.sub; font.pixelSize: 12; Layout.topMargin: 4 }
   RowLayout {
    Layout.fillWidth: true
    spacing: 6
    Repeater {
     model: [{key: "local", label: "Локальна мережа"}, {key: "cloud", label: "WireGuard"}, {key: "starlink", label: "IPv6"}, {key: "static", label: "Адреса станції"}]
     Button {
      required property var modelData
      objectName: "cameraLinkChoice-" + modelData.key
      readonly property bool chosen: root.links.chosen === modelData.key
      text: (chosen ? "● " : "") + modelData.label
      highlighted: chosen
      enabled: chosen || root.canChoose(modelData.key)
      onClicked: root.choose(modelData.key)
      Layout.fillWidth: true
      HoverHint { text: (root.links[modelData.key] || {}).reason ? "Зараз не працює: " + root.links[modelData.key].reason : (modelData.key === "static" ? "Камера шле відео на білу адресу цього ПК; порт на роутері станція відкриває сама. Станція сама не перемикає тип." : "Відео піде цим шляхом. Станція сама не перемикає тип.") }
     }
    }
   }
   Text { text: "Зв’язок"; color: root.sub; font.pixelSize: 12; Layout.topMargin: 4 }
   Repeater {
    model: ["local", "cloud", "starlink", "static"]
    Text {
     required property string modelData
     objectName: "cameraLink-" + modelData
     readonly property var link: root.links[modelData] || ({})
     text: root.linkLine(modelData)
     color: link.ok || (modelData === "static" && link.level === "ok") ? theme.ok : (link.state === "checking" || (modelData === "static" && link.state === "unconfigured" && !link.blocked) ? root.sub : (modelData === "starlink" && !link.address ? root.sub : (link.blocked ? theme.bad : theme.warn)))
     font.pixelSize: 13
     wrapMode: Text.WordWrap
     Layout.fillWidth: true
    }
   }
   Text {
    objectName: "cameraVideoNow"
    text: "Відео зараз іде: " + (root.links.video || "—")
    color: root.fg
    font.pixelSize: 13
    wrapMode: Text.WordWrap
    Layout.fillWidth: true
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
   Text { objectName: "cameraOursError"; visible: text !== ""; text: root.error; color: root.red; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  }

  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 6; color: theme.line }

  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   Button {
    objectName: "cameraFirmware"
    visible: root.hasUpdate
    text: "Оновити прошивку" + ((root.updateBlock.update || {}).label ? " до " + root.updateBlock.update.label : "")
    enabled: root.addKnown && root.flyingBy === ""
    onClicked: {
     var id = root.deviceId
     root.close()
     // Uhiles: the same one-press update as the home card's «Оновити» (one question, then by itself).
     cameraAdd.update(id)
    }
   }
   Button {
    objectName: "cameraArchive"
    text: "В архів"
    onClicked: { if (devicesModel.archiveDevice(root.deviceId)) root.close() }
    HoverHint { text: "Камера зникне з головного екрана. Повернути або остаточно видалити її можна в архіві." }
   }
   Item { Layout.fillWidth: true }
  }

  // «Обслуговування» (owner, 2026-12-05 «менше кнопок»): rarely needed, never in flight.
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 6; color: theme.line }
  Text { text: "Обслуговування"; color: root.fg; font.pixelSize: 15; font.bold: true }
  Text {
   text: root.flyingBy !== "" ? "Зараз на цій камері летить " + root.flyingBy + ": обслуговування — лише на землі." : "Потрібне рідко: станція сама перевіряє, готує й налаштовує камеру."
   color: root.flyingBy !== "" ? theme.warn : root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Flow {
   objectName: "cameraMaintenance"
   Layout.fillWidth: true
   spacing: 8
   Button {
    objectName: "cameraCheck"
    visible: root.guardKnown
    text: root.guardKnown && cameraGuard.busy && cameraGuard.reportFor === root.deviceId ? "Перевіряю…" : "Перевірити камеру"
    enabled: root.guardKnown && !cameraGuard.busy && root.flyingBy === ""
    onClicked: cameraGuard.checkFor(root.deviceId)
    HoverHint { text: "Прочитати з камери прошивку, вільне місце, відеосервіс, сторожа, пам’ять і температуру. Нічого не змінює." }
   }
   Button {
    objectName: "cameraPrepareAgain"
    visible: root.prepareFailed
    enabled: root.flyingBy === ""
    text: "Підготувати ще раз"
    onClicked: cameraPrepare.again(root.deviceId)
    HoverHint { text: "Знову поставити на камеру пароль, агента й сторожа та перевірити відео. Лише на землі." }
   }
   Button {
    objectName: "cameraReboot"
    visible: root.guardKnown && !root.confirmReboot
    enabled: root.guardKnown && !cameraGuard.busy && root.flyingBy === ""
    text: "⟳ Перезавантажити камеру"
    onClicked: root.confirmReboot = true
    HoverHint { text: "Камера перезапуститься; відео зникне приблизно на хвилину. Лише на землі." }
   }
   Button {
    objectName: "fcUartAudit"
    visible: root.fcKnown && !root.hasFc
    text: root.fcKnown && fcLink.auditBusy ? "Перевіряю UART…" : "Перевірити UART"
    enabled: root.fcKnown && !fcLink.auditBusy && root.flyingBy === ""
    onClicked: fcLink.auditUartsFor(root.deviceId)
    HoverHint { text: "Станція ще не знайшла польотник цієї камери. Подивитися, що підключено до кожного порту камери (лише читає, лише на землі). Без польотника камера теж летить." }
   }
   Button {
    objectName: "fcLinkManualToggle"
    visible: root.fcKnown && (!root.hasFc || root.manualOpen)
    text: root.manualOpen ? "Сховати ручне налаштування" : "Задати порт вручну…"
    onClicked: root.manualOpen = !root.manualOpen
    HoverHint { text: "Потрібно рідко: станція знаходить порт сама. Тут можна задати порт, швидкість і протокол польотника самому." }
   }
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
  // What the camera check or the restart said, for this camera only.
  Text {
   objectName: "cameraCheckResult"
   readonly property bool mine: root.guardKnown && cameraGuard.reportFor === root.deviceId
   visible: mine && text !== ""
   text: !mine ? "" : [cameraGuard.reportText, cameraGuard.message].filter(function (t) { return t !== "" }).join(" · ")
   color: mine && cameraGuard.reportText.indexOf("⚠") === 0 ? theme.warn : root.sub
   font.pixelSize: 12; wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  Repeater {
   model: root.guardKnown && cameraGuard.reportFor === root.deviceId ? cameraGuard.report : []
   Text {
    objectName: "cameraCheckLine"
    text: (modelData.ok === false ? "⚠ " : (modelData.ok ? "✓ " : "? ")) + modelData.name + ": " + modelData.text
    color: modelData.ok === false ? theme.warn : root.sub
    font.pixelSize: 12
   }
  }
  Text {
   objectName: "fcUartAuditResult"
   visible: root.fcKnown && fcLink.uartAuditFor === root.deviceId && fcLink.uartAuditText !== ""
   text: visible ? fcLink.uartAuditText : ""
   color: root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  RowLayout {
   id: manualBox
   objectName: "fcLinkManualBox"
   visible: root.manualOpen && root.fcKnown
   readonly property var manual: root.fcKnown && root.deviceId !== "" ? (fcLink.text, fcLink.manualFor(root.deviceId)) : ({})
   readonly property var ports: root.fcKnown && root.deviceId !== "" ? (fcLink.text, fcLink.portsFor(root.deviceId)) : []
   spacing: 6
   ComboBox {
    id: fcPort
    objectName: "fcLinkPort"
    model: ["Авто"].concat(manualBox.ports.map(function(p) { return p.replace("/dev/", "") }))
    currentIndex: Math.max(0, model.indexOf((manualBox.manual.port || "").replace("/dev/", "")))
    Layout.preferredWidth: 110
   }
   ComboBox {
    id: fcBaud
    objectName: "fcLinkBaud"
    model: ["Авто"].concat(root.fcKnown ? fcLink.bauds.map(function(b) { return String(b) }) : [])
    currentIndex: Math.max(0, model.indexOf(String(manualBox.manual.baud || "")))
    Layout.preferredWidth: 100
   }
   ComboBox {
    id: fcProtocol
    objectName: "fcLinkProtocol"
    model: ["Авто", "MAVLink", "MSP", "CRSF"]
    currentIndex: Math.max(0, model.indexOf(manualBox.manual.protocol || ""))
    Layout.preferredWidth: 100
   }
   Button {
    objectName: "fcLinkApply"
    text: "Застосувати"
    onClicked: fcLink.setManualFor(root.deviceId, fcPort.currentIndex > 0 ? "/dev/" + fcPort.currentText : "",
                                   fcBaud.currentIndex > 0 ? Number(fcBaud.currentText) : 0,
                                   fcProtocol.currentIndex > 0 ? fcProtocol.currentText : "")
   }
  }

  }

  RowLayout {
   Layout.fillWidth: true
   Layout.topMargin: 6
   Item { Layout.fillWidth: true }
   Button { text: "Скасувати"; onClicked: root.close() }
   Button { objectName: "cameraSettingsSave"; text: "Зберегти"; font.bold: true; onClicked: root.save() }
  }
 }
 }
}
