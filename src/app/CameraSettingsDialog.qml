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
 readonly property bool nightKnown: typeof cameraNight !== "undefined" && cameraNight !== null
 readonly property bool agentKnown: typeof cameraAgent !== "undefined" && cameraAgent !== null
 readonly property string healthText: ours && agentKnown ? (cameraAgent.report, cameraAgent.healthFor(deviceId, online, (connectionsRuntime.cameraFacts[deviceId] || {}).video || {})) : ""
 readonly property var fcLine: ours && fcKnown ? (fcLink.text, fcLink.lineFor(deviceId)) : ({})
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
  if (link.ok || (kind === "static" && link.level === "ok")) return "ok"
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
  nameField.text = device.name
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
  width: settingsScroll.width - (settingsScroll.contentHeight > settingsScroll.height ? theme.scrollGutter : 0)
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
      id: kindButton
      required property var modelData
      objectName: "cameraLinkChoice-" + modelData.key
      readonly property bool chosen: root.links.chosen === modelData.key
      readonly property string mark: root.linkMark(modelData.key)
      readonly property color markColor: mark === "ok" ? theme.ok : (mark === "bad" ? theme.bad : theme.unknown)
      text: modelData.label + (mark === "ok" ? " ✓" : (mark === "bad" ? " ✗" : (mark === "checking" ? " …" : "")))
      highlighted: chosen
      enabled: chosen || root.canChoose(modelData.key)
      onClicked: root.choose(modelData.key)
      Layout.fillWidth: true
      implicitHeight: 40
      // The chosen way: filled with the accent and a thick frame; the state's colour on the mark and the frame.
      background: Rectangle {
       radius: 8
       color: kindButton.chosen ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, kindButton.hovered ? 0.42 : 0.32)
            : (kindButton.mark === "ok" ? theme.okTint : (kindButton.mark === "bad" ? theme.badTint : (kindButton.hovered && kindButton.enabled ? theme.hover : theme.surface2)))
       border.width: kindButton.chosen ? 2 : 1
       border.color: kindButton.chosen ? theme.accent : (kindButton.mark === "off" || kindButton.mark === "unknown" ? theme.line : kindButton.markColor)
      }
      contentItem: Text {
       text: kindButton.text
       color: kindButton.mark === "off" && !kindButton.chosen ? theme.textFaint : (kindButton.mark === "ok" || kindButton.mark === "bad" ? kindButton.markColor : root.fg)
       font.pixelSize: 13
       font.bold: kindButton.chosen
       horizontalAlignment: Text.AlignHCenter
       verticalAlignment: Text.AlignVCenter
       elide: Text.ElideRight
      }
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

  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 6; color: theme.line }

  // «Чіткість відео» (owner 2026-12-10: moved here from the OSD settings): this PC's graphics card, all cameras.
  Switch {
   objectName: "videoSharpen"
   visible: typeof station !== "undefined" && station !== null
   text: "Чіткість відео (на відеокарті ПК)"
   Layout.fillWidth: true
   // Basic style: on = palette.dark, off = palette.midlight — both grey in our theme (Тести 2.1.3). On = the accent.
   palette.dark: theme.accent
   checked: typeof station !== "undefined" && station !== null && station.videoSharpen === true
   palette.windowText: root.fg
   onToggled: station.setVideoSharpen(checked)
   HoverHint { text: "Станція підкреслює дрібні деталі відео на відеокарті цього ПК, для всіх камер: затримки не додає, камеру не змінює. На запису «усе як на екрані» теж. У темряві, коли камера сильно підсилює сигнал, слабшає сама: інакше підкреслювала б шум." }
  }
  Text {
   objectName: "videoSharpenHint"
   visible: typeof station !== "undefined" && station !== null
   text: "Підкреслює дрібні деталі й збільшує мале відео на відеокарті цього ПК. Затримки не додає, камеру не навантажує; на слабкому ноутбуці трохи більше навантажує відеокарту."
   color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   Layout.leftMargin: 4
  }
  Text {
   objectName: "videoSharpenNote"
   visible: text !== "" && typeof station !== "undefined" && station !== null && station.videoSharpen === true
   text: typeof cameraGain !== "undefined" && cameraGain ? cameraGain.note : ""
   color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }


  // The IR-cut filter by hand (owner 2026-12-10: moved here from «Пульт», which keeps only assigning a switch to it).
  Rectangle { visible: root.nightKnown; Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 6; color: theme.line }
  RowLayout {
   objectName: "cameraNightRow"
   visible: root.nightKnown
   Layout.fillWidth: true
   spacing: 6
   Text {
    text: "Шторка (ІЧ-фільтр)"; color: root.fg; font.pixelSize: 13; Layout.fillWidth: true
    HoverHint { text: "День — кольорова картинка; Ніч — шторку прибрано, картинка чорно-біла (бачить у темряві з підсвіткою). Тумблером пульта — «Пульт» → «Шторка: день / ніч»." }
   }
   Button { objectName: "nightDay"; text: "День"; flat: true; enabled: root.nightKnown && !cameraNight.busy && root.flyingBy === ""; highlighted: root.nightKnown && cameraNight.mode === "day"; onClicked: cameraNight.setNightFor(root.deviceId, false) }
   Button { objectName: "nightNight"; text: "Ніч"; flat: true; enabled: root.nightKnown && !cameraNight.busy && root.flyingBy === ""; highlighted: root.nightKnown && cameraNight.mode === "night"; onClicked: cameraNight.setNightFor(root.deviceId, true) }
   Button {
    objectName: "nightUnstick"; text: "Клацнути"; flat: true; enabled: root.nightKnown && !cameraNight.busy && root.flyingBy === ""; onClicked: cameraNight.unstickFor(root.deviceId)
    HoverHint { text: "Якщо вдень картинка чорно-біла — шторка запала: станція клацне нею кілька разів." }
   }
  }
  Text { objectName: "nightMessage"; visible: root.nightKnown && text !== ""; text: root.nightKnown ? cameraNight.message : ""; color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }

  // «Обслуговування» (owner, 2026-12-05 «менше кнопок»): the restart (never in flight) and «В архів» (owner 2026-12-10).
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 6; color: theme.line }
  Text { text: "Обслуговування"; color: root.fg; font.pixelSize: 15; font.bold: true }
  Text {
   text: root.flyingBy !== "" ? "Зараз на цій камері летить " + root.flyingBy + ": обслуговування — лише на землі." : "Станція сама перевіряє, готує й налаштовує камеру й шукає польотник."
   color: root.flyingBy !== "" ? theme.warn : root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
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
