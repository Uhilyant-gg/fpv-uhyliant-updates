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
 property bool confirmArchive: false
 property bool confirmStock: false
 // What the cloud does with this camera then (camera_release.note_for): freed, kept its owner's, or nothing to say.
 property string stockCloudNote: confirmStock && cameraReflash && typeof cameraReflash.cloudNote === "function" ? cameraReflash.cloudNote(deviceId) : ""
 readonly property bool reflashKnown: typeof cameraReflash !== "undefined" && cameraReflash !== null
 // «Повернути стандартну прошивку» (owner 2026-12-21): what the network flash says for this camera.
 readonly property var stockState: reflashKnown && deviceId !== "" ? (cameraReflash.states, cameraReflash.stateFor(deviceId)) : ({})
 // Online = the home screen's rule: it answers, or the station has only just started and not heard it yet.
 readonly property bool online: ((connectionsRuntime.presence || {})[deviceId] || "offline") !== "offline" && !restarting
 // The station itself restarts or updates it: due back, so neither «Не в мережі» nor the buttons to remove it (bench 2.1.44).
 readonly property bool restarting: (connectionsRuntime.presence || {})[deviceId] === "restarting"
 readonly property string seenText: !online && !restarting && deviceId !== "" ? (connectionsRuntime.statuses, devicesModel.lastSeenText(deviceId)) : ""
 // Someone in the group flies this camera now: nothing is done to it from here.
 readonly property string flyingBy: typeof groupServer !== "undefined" && groupServer ? (groupServer.flights[deviceId] || "") : ""
 readonly property bool guardKnown: typeof cameraGuard !== "undefined" && cameraGuard !== null
 readonly property bool fcKnown: typeof fcLink !== "undefined" && fcLink !== null
 // Uhiles: everything shown, nothing typed.
 readonly property bool ours: deviceId !== ""
 readonly property var links: ours ? (connectionsRuntime.statuses, connectionsRuntime.selected, connectionsRuntime.linksFor(deviceId)) : ({})
 readonly property bool agentKnown: typeof cameraAgent !== "undefined" && cameraAgent !== null
 // ... or one outside the group, as the camera itself says: no restart from here either.
 readonly property string rebootHeld: agentKnown && flyingBy === "" && typeof cameraAgent.restartWhy === "function" ? (cameraAgent.report, connectionsRuntime.statuses, cameraAgent.restartWhy(deviceId)) : ""
 readonly property string healthText: ours && agentKnown ? (cameraAgent.report, cameraAgent.healthFor(deviceId, online, (connectionsRuntime.cameraFacts[deviceId] || {}).video || {})) : ""
 readonly property var fcLine: ours && fcKnown ? (fcLink.text, fcLink.lineFor(deviceId)) : ({})
 // The same line in plain words; ports and speeds are in «Для діагностики» (owner 2026-12-20).
 readonly property var fcPlain: ours && fcKnown && typeof fcLink.plainFor === "function" ? (fcLink.text, fcLink.plainFor(deviceId)) : ({})
 readonly property var numbers: ours && agentKnown ? (cameraAgent.report, cameraAgent.numbersFor(deviceId, (connectionsRuntime.cameraFacts[deviceId] || {}).video || {})) : ({})
 readonly property bool numbersKnown: numbers.tempC !== null && numbers.tempC !== undefined || numbers.cpu !== null && numbers.cpu !== undefined || !!numbers.uptimeText
 readonly property bool prepareKnown: typeof cameraPrepare !== "undefined" && cameraPrepare !== null
 readonly property bool addKnown: typeof cameraAdd !== "undefined" && cameraAdd !== null
 // The network the video goes through now: the chosen one that answers.
 readonly property string videoKind: links.chosen && (links[links.chosen] || {}).ok ? links.chosen : ""
 readonly property string verdictText: {
  var parts = ["На зв’язку"]
  if (videoKind) parts.push("відео " + ({local: "по локальній мережі", cloud: "через WireGuard", starlink: "по IPv6", static: "на адресу станції"}[videoKind] || ("через " + videoKind)))
  else if (links.chosen) parts.push("вибрана мережа не працює")
  if (numbers.fps) parts.push(numbers.fps + " к/с")
  return parts.join(" · ")
 }
 readonly property string verdictLevel: !videoKind ? "warn" : ((numbers.heatLevel || 0) >= 2 ? "bad" : ((numbers.heatLevel || 0) === 1 ? "warn" : "ok"))
 readonly property bool anyOk: { for (var k in links) if (links[k] && links[k].ok) return true; return false }
 function kindName(kind) { return ({local: "Локальна", cloud: "WireGuard", starlink: "IPv6", static: "Адреса станції"})[kind] || kind }
 // «Авто» (the station picks the way, ↑↓ is its order) or «Вручну» (one chosen way): the same switch as the backend's.
 readonly property bool autoKnown: ours && typeof connectionsRuntime.autoFor === "function"
 readonly property bool autoOn: autoKnown && (connectionsRuntime.statuses, connectionsRuntime.selected, connectionsRuntime.autoFor(deviceId))
 function setAutoMode(on) { if (on) hubDrop(); if (autoKnown && on !== autoOn) connectionsRuntime.setAuto(deviceId, on) }
 readonly property bool hubKnown: typeof wireguardHub !== "undefined" && wireguardHub !== null
 // The pilot's choice, as on the home card's chips (never automatic).
 function choose(kind) {
  hubDrop()  // another choice: the camera does not go over when a setup ends
  if (kind === "cloud" && hubKnown && wireguardHub.state === "installing") { hubWait(); return }
  if (kind === "cloud" && hubKnown && hubOff() && wireguardHub.canInstall) {
   // Another station's hub: whose it is and what the press takes from it is said first. The only way back to the
   // tunnel for a station without a group.
   if (wireguardHub.kept === true) { confirmHub = true; return }
   hubWait()
   wireguardHub.setUpAlone()
   if (wireguardHub.state !== "installing") hubMoved()
   return
  }
  // «Адреса станції» not known yet: the station finds the PC's public address and opens the router's port itself.
  if (kind === "static" && (links.static || {}).state === "unconfigured") connectionsRuntime.bindThisNetwork(deviceId)
  connectionsRuntime.select(deviceId, kind)
 }
 // «Мережі камери» (owner 2026-12-16): the order «Авто» tries the kinds in and «Дозволено», per camera.
 readonly property var prefs: ours && typeof connectionsRuntime.linkPrefsFor === "function" ? (connectionsRuntime.statuses, connectionsRuntime.linkPrefsFor(deviceId)) : ({order: ["local", "starlink", "cloud", "static"], allowed: {}})
 function allowedKind(kind) { return !prefs.allowed || prefs.allowed[kind] !== false }
 // A click on a kind that is not «Дозволено» asks once: «Так» allows it again and takes it.
 property string confirmAllow: ""
 property var openKinds: []  // the unfolded rows
 // The kind whose icon was clicked on the home card: its row is unfolded and framed (owner 2026-12-20).
 property string focusedKind: ""
 function toggleOpen(kind) {
  var list = openKinds.slice()
  var i = list.indexOf(kind)
  if (i >= 0) list.splice(i, 1); else list.push(kind)
  openKinds = list
 }
 // A network marked «не працює» is never taken without an explicit «Так».
 property string confirmBroken: ""
 property bool confirmHub: false
 // The cameras that go over to WireGuard once the setup is done: never before, they would be left on a dead network.
 // id: the person's choices up to the press; one more since then (on the home card too) = that later choice stays.
 property var hubWaits: ({})
 function picksOf(id) { return typeof connectionsRuntime.picksFor === "function" ? connectionsRuntime.picksFor(id) : 0 }
 function hubWait() { var w = Object.assign({}, hubWaits); w[deviceId] = picksOf(deviceId); hubWaits = w }
 function hubForget() { var w = Object.assign({}, hubWaits); delete w[deviceId]; hubWaits = w }
 function hubDrop() { hubForget(); confirmHub = false }
 property bool hubTried: false  // a setup begun here came to nothing
 // Nothing here to fly over: also after a failed try, else there is no second one.
 function hubOff() { return wireguardHub.state === "absent" || (wireguardHub.state === "failed" && (wireguardHub.kept === true || hubTried)) }
 function hubMoved() {
  var waits = hubWaits, ids = Object.keys(waits)
  if (!ids.length || wireguardHub.state === "installing") return
  hubWaits = ({})
  if (wireguardHub.state !== "ready" && wireguardHub.state !== "joining") {
   hubTried = true
   if (ids.indexOf(deviceId) >= 0) confirmHub = true  // the card says why, its button tries again
   return
  }
  confirmHub = false
  // A flight opened since the press: its video is never sent another way by a setup that ended.
  if (typeof account !== "undefined" && account && account.inFlight) return
  for (var i = 0; i < ids.length; i++) {
   if (picksOf(ids[i]) !== waits[ids[i]]) continue
   // «Дозволено» taken off WireGuard meanwhile is the later word too.
   var p = typeof connectionsRuntime.linkPrefsFor === "function" ? connectionsRuntime.linkPrefsFor(ids[i]) : ({})
   if (p.allowed && p.allowed.cloud === false) continue
   connectionsRuntime.select(ids[i], "cloud")
  }
 }
 Connections { target: root.hubKnown ? wireguardHub : null; function onChanged() { root.hubMoved() } }
 function pick(kind) {
  if (!allowedKind(kind)) { confirmAllow = kind; return }
  if (linkMark(kind) === "bad" && links.chosen !== kind) { confirmBroken = kind; return }
  choose(kind)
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
  if (kind === "cloud" && link.state === "unconfigured") return hubKnown && hubOff() && wireguardHub.canInstall
  if (kind === "static") return true  // not known yet: the station determines it on the press
  return link.state !== "unconfigured"
 }
 // The short word of a network's row; the reason and the advice are in the hint (linkTip).
 function linkWord(kind) {
  var link = links[kind] || {}
  var chosen = links.chosen === kind
  if (link.ok) return "працює"
  if (link.state === "checking") return "перевіряю…"
  if (kind === "starlink" && !link.address) return "немає"
  if (link.blocked) return link.short || "не підходить"
  if (link.state === "unconfigured") return kind === "static" ? "станція визначить сама" : (canChoose(kind) ? "можна ввімкнути" : "не налаштовано")
  return "не працює"
 }
 // The rows: whether the network has a reason it fails (the › is then marked).
 function linkHasReason(kind) {
  var link = links[kind] || {}
  return !link.ok && !!(link.text || link.reason)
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
 property color fg: theme.winText
 property color sub: theme.winText2
 property color red: theme.winBadText
 modal: true
 // A click outside or Esc closes it (owner 2.1.14; the name is saved on close), not while «Перезавантажити / Видалити?»
 // waits: only its buttons then.
 focus: true
 closePolicy: confirmReboot || confirmArchive || confirmStock ? Popup.NoAutoClose : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
 padding: 13
 width: Math.min(540, parent ? parent.width - 40 : 540)
 height: Math.min(implicitHeight, parent ? parent.height - 40 : implicitHeight)
 anchors.centerIn: parent
 // The approved window design (2026-12-15): the window colour, a thin border, radius 14.
 background: Rectangle { color: theme.winBg; border.color: theme.winBorderStrong; border.width: 1; radius: 14 }

 function show(device, focusKind) {
  deviceId = device.id
  camera = device
  nameField.text = device.name || ""
  nameField.cursorPosition = 0  // a long name from its start (audit E16)
  error = ""
  confirmReboot = false
  confirmArchive = false
  confirmStock = false  // asked for another camera
  confirmAllow = ""; confirmBroken = ""; confirmHub = false
  openKinds = []
  focusedKind = ""
  open()
  // The focus is NOT in «Назва» (owner 2026-12-20): a stray keypress must not rename the camera.
  root.forceActiveFocus()
  // On the home screen no camera is flown: the agent is started for this one, so the status line has numbers.
  if (agentKnown) cameraAgent.watchFor(deviceId)
  settingsScroll.contentY = 0
  // From the card's amber ⚙ or its grey «Політ» (owner 2026-12-16): straight to «Оновити прошивку».
  if (focusKind === "update") Qt.callLater(showUpdate)
  // From a connection icon on the card: «Мережі камери», that kind unfolded and framed. Nothing is chosen by the click.
  else if (typeof focusKind === "string" && focusKind.indexOf("link:") === 0 && ours) {
   focusedKind = focusKind.substring(5)
   openKinds = [focusedKind]
   Qt.callLater(showLinks)
  }
 }
 function showLinks() {
  var y = linksSection.mapToItem(settingsColumn, 0, 0).y - 8
  settingsScroll.contentY = Math.max(0, Math.min(y, settingsScroll.contentHeight - settingsScroll.height))
 }
 // A question opened by a button further down or up: straight into view, with its «Так / Скасувати».
 function showAsk(item) { askTimer.item = item; askTimer.restart() }
 // After the layout has placed the question.
 Timer {
  id: askTimer
  property Item item: null
  interval: 60
  onTriggered: {
   if (!item || !item.visible) return
   var y = item.mapToItem(settingsColumn, 0, 0).y
   var top = settingsScroll.contentY, end = Math.max(0, settingsScroll.contentHeight - settingsScroll.height)
   if (y < top) top = y - 8
   else if (y + item.height > top + settingsScroll.height) top = y + item.height - settingsScroll.height + 8
   settingsScroll.contentY = Math.max(0, Math.min(top, end))
  }
 }
 function showUpdate() {
  var y = firmwareRow.mapToItem(settingsColumn, 0, 0).y - 8
  settingsScroll.contentY = Math.max(0, Math.min(y, settingsScroll.contentHeight - settingsScroll.height))
 }

 // The name is kept when the window closes (owner 2026-12-10: no «Зберегти»); the station keeps every address itself.
 function save() {
  if (deviceId === "" || nameField.text.trim() === (camera.name || "")) return
  if (devicesModel.updateDevice(deviceId, nameField.text, camera.host, camera.port || 80, camera.notes || "")) camera.name = nameField.text.trim()
 }

 // The title and × stand still; only the rest scrolls under them (owner 2.1.14).
 contentItem: Item {
  implicitHeight: settingsHeader.implicitHeight + 8 + settingsColumn.implicitHeight
 WindowHeader {
  pad: 13
  id: settingsHeader
  objectName: "cameraSettingsHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  icon: "camera"
  title: "Налаштування камери"
  closeName: "cameraSettingsClose"
  onCloseRequested: root.close()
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
  readonly property var facts: connectionsRuntime.cameraFacts[root.deviceId] || ({})

  // Not online: when and where it was seen last.
  VerdictCard {
   visible: !root.online
   level: root.restarting ? "busy" : "warn"
   title: !root.restarting ? root.seenText : (root.stockState.state === "working" ? root.stockState.text : (root.addKnown && cameraAdd.updating && cameraAdd.deviceId === root.deviceId ? "Оновлюю камеру" : "Камера перезапускається"))
   text: root.restarting ? "Повернеться сама приблизно за " + (root.stockState.state === "working" || (root.addKnown && cameraAdd.updating && cameraAdd.deviceId === root.deviceId) ? "5 хв." : "хвилину.") : ""
   titleName: "cameraOfflineState"
  }

  // Verdict (2.1.26): «На зв’язку · відео через <мережа> · 10 к/с», coloured by level; the numbers are the tiles below.
  Item {
   visible: root.ours && root.online
   Layout.fillWidth: true
   implicitHeight: healthCard.implicitHeight
   VerdictCard {
    id: healthCard
    anchors.left: parent.left; anchors.right: parent.right
    level: root.verdictLevel
    title: root.verdictText
    titleName: "cameraHealth"
   }
   HoverHint { text: root.links.videoWhere ? "Камера шле відео на " + root.links.videoWhere : ""; delay: 600 }
  }
  // Chip °C (amber unit when the camera eases the video for heat), CPU %, free flash, uptime; «—» when unknown.
  MetricTiles {
   objectName: "cameraNumbers"
   visible: root.ours && root.online
   cols: width < 420 ? 2 : 4 // the dialog is narrow over the narrow home window: four labels would be cut
   // The agent is silent: no empty «—» tiles, only the flash (it is read over SSH, not from the agent).
   items: root.numbers.silent ? [flashTile] : [tempTile, cpuTile, flashTile, uptimeTile]
   readonly property var tempTile: ({obj: "cameraNumber-temp", label: "Чип", value: root.numbers.tempC !== null && root.numbers.tempC !== undefined ? String(Math.round(root.numbers.tempC)) : "—", unit: "°C",
     level: (root.numbers.heatLevel || 0) >= 2 ? "bad" : "", alert: (root.numbers.heatLevel || 0) > 0, trend: (root.numbers.heatLevel || 0) > 0 ? "↑" : "",
     hint: (root.numbers.heatLevel || 0) > 0 ? "Чип гарячий: камера сама знижує бітрейт, відео не зупиняється." : ""})
   readonly property var cpuTile: ({obj: "cameraNumber-cpu", label: "Процесор", value: root.numbers.cpu !== null && root.numbers.cpu !== undefined ? String(root.numbers.cpu) : "—", unit: "%"})
   // The place for the camera's settings (/overlay); the firmware itself goes through the camera's RAM, so it needs none (no threshold).
   readonly property var flashTile: ({obj: "cameraNumber-flash", label: "Флеш вільно", value: settingsColumn.facts.freeMb ? String(settingsColumn.facts.freeMb).replace(".", ",") : "—", unit: "МБ",
     hint: "Місце для налаштувань камери. Прошивка пишеться через пам’ять камери і цього місця не потребує."})
   readonly property var uptimeTile: ({obj: "cameraNumber-uptime", label: "Працює", value: root.numbers.uptimeText || "—", unit: ""})
  }
  // A drone that had a camera 2 and does not see it any more (second_camera; owner 2026-12-23: the amber gear leads here).
  VerdictCard {
   objectName: "cameraSecondGone"
   readonly property string line: root.ours && typeof secondCamera !== "undefined" && secondCamera !== null ? (secondCamera.missing[root.deviceId] || "") : ""
   visible: root.online && line !== ""
   level: "warn"
   title: "Камера 2 не відповідає"
   textName: "cameraSecondGoneWhy"
   text: "Дрон більше не бачить другу камеру на USB. Перевірте її кабель і живлення; з’явиться — станція побачить сама."
   RowLayout {
    spacing: 6
    WindowButton { objectName: "cameraSecondForget"; text: "Не нагадувати"; hint: "Камери 2 на дроні більше немає. Підключите знову — станція запам’ятає її сама."; onClicked: secondCamera.forget(root.deviceId) }
    Item { Layout.fillWidth: true }
   }
  }
  // The agent answers nowhere while the camera is «На зв’язку»: said once, in amber (2.1.40), instead of four «—».
  VerdictCard {
   objectName: "cameraAgentSilent"
   visible: root.ours && root.online && !!root.numbers.silent
   level: "warn"
   title: "Прошивка камери не відповідає"
   textName: "cameraAgentSilentWhy"
   text: "Камера на зв’язку, але не дає цифр (чип, процесор, час роботи). Станція сама пробує це виправити."
   RowLayout {
    visible: !!root.numbers.canRestart
    spacing: 6
    WindowButton { objectName: "cameraAgentRestart"; text: "Перезапустити службу камери"; hint: "Служба стану запускається на камері заново; відео не зупиняється."; onClicked: cameraAgent.restartFor(root.deviceId) }
    Item { Layout.fillWidth: true }
   }
  }
  PlainText {
   objectName: "cameraNumbersReason"
   visible: root.ours && root.online && !root.numbersKnown && !root.numbers.silent && text !== ""
   text: root.numbers.reason || ""
   color: root.sub
   font.family: theme.font; font.pixelSize: 13
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // Name and the ID in one row: the ID is given when the camera is added and never changes.
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   PlainText { text: "Назва"; color: root.sub; font.family: theme.font; font.pixelSize: 14 }
   TextField {
    id: nameField
    objectName: "cameraNameField"
    Layout.fillWidth: true
    maximumLength: 80
    placeholderText: "Без назви"
    font.family: theme.font; font.pixelSize: 14
    color: theme.winText
    placeholderTextColor: theme.winMuted
    selectByMouse: true
    verticalAlignment: TextInput.AlignVCenter
    topPadding: 0; bottomPadding: 0; leftPadding: 9; rightPadding: 9
    implicitHeight: 34
    background: Rectangle { radius: 8; color: "transparent"; border.width: 1; border.color: nameField.activeFocus ? theme.winAccentFill : theme.winBorderStrong }
   }
   PlainText {
    objectName: "cameraCode"
    visible: (root.camera.code || "") !== ""
    text: "ID " + (root.camera.code || "") + " · не змінюється"
    color: root.sub
    font.family: theme.font; font.pixelSize: 13
    HoverHint { text: "ID дається, коли камеру додають, і не змінюється. На головному екрані без назви показується ID." }
   }
  }
  // A camera named first by another station keeps its ID (one drone = one ID); its short code may match another here.
  PlainText {
   objectName: "cameraCodeClash"
   visible: root.online && text !== ""
   text: root.camera.codeClash ? "⚠ Такий самий ID має камера «" + root.camera.codeClash + "». Розрізняйте їх за назвою." : ""
   color: theme.winWarnText
   font.family: theme.font; font.pixelSize: 13
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // What the home card says under the name about preparing this camera, in full (owner 2026-12-16: a card message
  // is explained here).
  PlainText {
   objectName: "cameraPrepareProblem"
   readonly property var block: firmwareRow.block
   readonly property bool failed: root.addKnown && cameraAdd.updating && cameraAdd.deviceId === root.deviceId && cameraAdd.phase === "failed"
   visible: root.online && text !== ""
   text: failed ? "Оновлення прошивки: " + cameraAdd.text : (block.state !== "update" && block.text ? [block.text, block.reason || ""].filter(function(x) { return x !== "" }).join(" ") : "")
   color: failed || block.problem ? root.red : theme.winWarnText
   font.family: theme.font; font.pixelSize: 13
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // The firmware: «Uhiles 2.1.25» and, when a newer one is pinned, the card's compact «↑ 2.1.26» (HomePanel, #638).
  RowLayout {
   id: firmwareRow
   objectName: "cameraFirmwareRow"
   visible: root.ours && root.online && settingsColumn.facts.firmware
   Layout.fillWidth: true
   spacing: 8
   readonly property var block: root.prepareKnown ? (cameraPrepare.states, devicesModel.items, devicesModel.activeId, cameraPrepare.blockFor(root.deviceId)) : ({})
   readonly property bool pinned: block.state === "update" || !!block.update
   readonly property bool updating: root.addKnown && cameraAdd.updating && cameraAdd.deviceId === root.deviceId
   readonly property string version: { var m = /\d+(\.\d+)+(-rc\d+)?/.exec(String((block.update || {}).label || "")); return m ? m[0] : "" }
   PlainText { text: "Прошивка"; color: root.sub; font.family: theme.font; font.pixelSize: 14 }
   PlainText { objectName: "cameraFirmwareName"; text: settingsColumn.facts.firmware || ""; color: root.fg; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
   // Beside the version (owner 2026-12-20): «актуальна» when it is the pinned one, «є нова» when the card offers an update.
   PlainText {
    objectName: "cameraFirmwareStatus"
    readonly property bool current: !firmwareRow.pinned && !firmwareRow.updating && block_empty
    readonly property bool block_empty: firmwareRow.block.state === undefined && firmwareRow.block.unchecked !== true
    visible: firmwareRow.pinned || current
    text: firmwareRow.pinned ? "є нова" : "актуальна"
    color: firmwareRow.pinned ? theme.winWarnText : theme.winOkText
    font.family: theme.font; font.pixelSize: 13
   }
   WindowButton {
    objectName: "cameraUpdate"
    visible: firmwareRow.pinned && !firmwareRow.updating
    enabled: root.flyingBy === ""
    primary: true
    text: firmwareRow.version ? "↑ Оновити прошивку до " + firmwareRow.version : "↑ Оновити прошивку"
    hint: "Оновити до " + firmwareRow.version + ". Станція спитає один раз і сама оновить камеру по мережі (≈5 хв, лише на землі, без пропелерів)."
    onClicked: { var id = root.deviceId; root.close(); cameraAdd.update(id) }
   }
   Item { Layout.fillWidth: true }
  }
  PlainText { objectName: "cameraOfflineError"; visible: !root.online && text !== ""; text: root.error; color: root.red; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }

  // Without the camera: one button, to the archive (owner 2026-12-23); forgetting for ever is in the archive.
  RowLayout {
   objectName: "cameraOfflineActions"
   visible: !root.online && !root.restarting && !root.confirmArchive
   Layout.fillWidth: true
   spacing: 6
   WindowButton {
    objectName: "cameraOfflineArchive"
    text: "Прибрати пристрій"
    danger: true
    hint: "Камера зникне з головного екрана. Повернути або остаточно видалити її можна в архіві."
    onClicked: root.confirmArchive = true
   }
   Item { Layout.fillWidth: true }
  }
  // «Прибрати пристрій» (online or not) asks once (owner 2026-12-20).
  VerdictCard {
   objectName: "cameraArchiveRow"
   visible: root.confirmArchive
   onVisibleChanged: if (visible) root.showAsk(this)
   level: "warn"
   title: "Камера зникне з головного екрана. Повернути її можна в архіві. Прибрати?"
   RowLayout {
    spacing: 6
    WindowButton { objectName: "cameraArchiveYes"; text: "Так, прибрати"; danger: true; onClicked: { root.confirmArchive = false; if (devicesModel.archiveDevice(root.deviceId)) root.close() } }
    WindowButton { objectName: "cameraArchiveNo"; text: "Скасувати"; primary: true; onClicked: root.confirmArchive = false }
    Item { Layout.fillWidth: true }
   }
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
  FoldSection {
   id: linksSection
   objectName: "cameraOursLinks"
   visible: root.ours
   title: "Мережі камери"
   heading: true
   foldable: false
   bodySpacing: 5
   // The networks ONCE: a row per network, the active one says «відео йде тут»; a click chooses it. A network that does
   // not work while another one does is grey (the reason is in the hint); red only when none works.
   // The same warning as on the home card: Windows' firewall keeps this camera's UDP video out.
   RowLayout {
    objectName: "cameraUdpBlockedSettings"
    visible: typeof videoFirewall !== "undefined" && videoFirewall !== null && typeof udpCheck !== "undefined" && udpCheck !== null
             && root.deviceId === devicesModel.activeId
             && (videoFirewall.state === "blocked" || videoFirewall.state === "blocked-again" || (videoFirewall.state === "busy" && udpCheck.state === "blocked"))
    Layout.fillWidth: true
    spacing: 8
    PlainText { text: "⚠ Windows блокує відео"; color: root.red; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    WindowButton {
     text: videoFirewall && videoFirewall.state === "busy" ? "Чекаю «Так»…" : "Дозволити"
     enabled: videoFirewall && videoFirewall.state !== "busy"
     hint: videoFirewall ? videoFirewall.text : ""
     onClicked: videoFirewall.allow()
    }
   }
   // «Авто / Вручну» (owner 2026-12-20): instead of mixing the order with the choice.
   RowLayout {
    objectName: "cameraLinkMode"
    visible: root.autoKnown
    spacing: 6
    Layout.fillWidth: true
    PlainText { text: "Вибір мережі"; color: root.sub; font.family: theme.font; font.pixelSize: 14 }
    WindowButton { objectName: "cameraLinkMode-auto"; text: "Авто"; primary: root.autoOn; hint: "Станція сама вибирає мережу за порядком нижче."; onClicked: root.setAutoMode(true) }
    WindowButton { objectName: "cameraLinkMode-manual"; text: "Вручну"; primary: !root.autoOn; hint: "Відео йде лише обраною мережею; станція її сама не міняє."; onClicked: root.setAutoMode(false) }
    Item { Layout.fillWidth: true }
   }
   PlainText {
    objectName: "cameraLinkOrderNote"
    text: root.autoOn ? "«Авто» пробує згори вниз; ↑↓ змінюють порядок. › — подробиці."
                      : "Вручну: клік по рядку вибирає мережу, станція сама її не міняє. › — подробиці."
    color: root.sub
    font.family: theme.font; font.pixelSize: 13
    wrapMode: Text.WordWrap
    Layout.fillWidth: true
   }
   Repeater {
    model: (root.prefs.order || ["local", "starlink", "cloud", "static"]).map(function(k) { return {key: k, label: root.kindName(k)} })
    ColumnLayout {
     id: kindItem
     required property var modelData
     required property int index
     Layout.fillWidth: true
     spacing: 4
    Rectangle {
     id: kindButton
     readonly property var modelData: kindItem.modelData
     objectName: "cameraLinkChoice-" + modelData.key
     readonly property bool chosen: root.links.chosen === modelData.key
     readonly property bool highlighted: chosen
     readonly property string mark: root.linkMark(modelData.key)
     readonly property bool choosable: chosen || root.canChoose(modelData.key)
     readonly property bool allowed: root.allowedKind(modelData.key)
     readonly property bool open: root.openKinds.indexOf(modelData.key) >= 0
     readonly property string word: allowed ? root.linkWord(modelData.key) : "вимкнено (не дозволено)"
     readonly property color tone: root.linkTone(modelData.key)
     readonly property string toneLevel: tone === theme.ok ? "ok" : (tone === theme.bad ? "bad" : (tone === theme.warn ? "warn" : "off"))
     signal clicked()
     Layout.fillWidth: true
     implicitHeight: 44
     radius: 8
     color: chosen ? theme.winAccentBg : (rowHover.hovered && choosable ? Qt.lighter(theme.winTile, 1.08) : theme.winTile)
     readonly property bool focusedRow: root.focusedKind === modelData.key
     border.width: focusedRow ? 2 : 1
     border.color: chosen || focusedRow ? theme.winAccentBorder : theme.winBorder
     HoverHandler { id: rowHover; cursorShape: kindButton.choosable ? Qt.PointingHandCursor : Qt.ArrowCursor }
     TapHandler { onTapped: kindButton.clicked() }
     // «Авто»: the click only unfolds the details (the order is the arrows'); «Вручну»: it chooses the network.
     onClicked: { if (root.autoOn) root.toggleOpen(modelData.key); else if (choosable) root.pick(modelData.key) }
     RowLayout {
      anchors.fill: parent
      anchors.leftMargin: 10; anchors.rightMargin: 10
      spacing: 8
      PlainText { objectName: "cameraLinkNumber-" + kindButton.modelData.key; visible: root.autoOn; text: (kindItem.index + 1) + "."; color: theme.winText2; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
      Rectangle { width: 8; height: 8; radius: 4; color: theme.winFill(kindButton.toneLevel) }
      PlainText {
       objectName: "cameraLink-" + kindButton.modelData.key
       text: kindButton.modelData.label + " — " + kindButton.word
       color: kindButton.chosen ? theme.winAccentText : (!kindButton.allowed || kindButton.mark === "off" || (kindButton.mark === "bad" && kindButton.tone === theme.unknown) ? theme.winMuted : (kindButton.tone === theme.ok ? theme.winText : theme.winText2))
       font.family: theme.font; font.pixelSize: 14
       font.weight: kindButton.chosen ? Font.DemiBold : Font.Normal
       wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
       Layout.fillWidth: true
      }
      // «Активна зараз» apart from the state dot: the network the video goes through (or is chosen but not working).
      Rectangle {
       objectName: "cameraLinkActive-" + kindButton.modelData.key
       visible: kindButton.chosen
       radius: 9; color: kindButton.mark === "ok" ? theme.winFill("ok") : theme.winFill("warn")
       implicitWidth: activeText.implicitWidth + 14; implicitHeight: 18
       PlainText { id: activeText; anchors.centerIn: parent; text: kindButton.mark === "ok" ? "активна зараз" : "вибрана"; color: theme.winBg; font.family: theme.font; font.pixelSize: 11; font.weight: Font.DemiBold }
      }
      // ↑↓: the order «Авто» tries; › unfolds the path, the state and «Дозволено». The area under the two buttons
      // swallows the press, so a click on them (a greyed one too) never chooses the network.
      Item {
       visible: root.autoOn
       implicitWidth: moveRow.implicitWidth; implicitHeight: moveRow.implicitHeight
       MouseArea { anchors.fill: parent }
       Row {
        id: moveRow
        spacing: 8
        Repeater {
         model: [{d: -1, i: "arrow-up", t: "Вище в черзі Авто", on: kindItem.index > 0}, {d: 1, i: "arrow-down", t: "Нижче в черзі Авто", on: kindItem.index < 3}]
         WindowButton {
          required property var modelData
          objectName: "cameraLinkMove-" + kindButton.modelData.key + (modelData.d < 0 ? "-up" : "-down")
          width: 34; height: 34
          enabled: modelData.on
          hint: modelData.t
          onClicked: if (modelData.on) connectionsRuntime.moveKind(root.deviceId, kindButton.modelData.key, modelData.d)
          Icon { anchors.centerIn: parent; name: parent.modelData.i; size: 18; color: parent.modelData.on ? theme.winText : theme.winMuted }
         }
        }
       }
      }
      Item {
       objectName: "cameraLinkOpen-" + kindButton.modelData.key
       implicitWidth: 20; implicitHeight: 20
       signal clicked()
       onClicked: root.toggleOpen(kindButton.modelData.key)
       // A network that fails with a reason: the › is amber and bigger, so the reason is easy to find (owner 2026-12-20).
       readonly property bool reason: root.linkHasReason(kindButton.modelData.key)
       Icon { anchors.centerIn: parent; name: kindButton.open ? "chevron-down" : "chevron-right"; size: parent.reason ? 19 : 15; color: parent.reason ? theme.winWarnText : theme.winText2 }
       // A MouseArea, as under ↑↓: it takes the press, so «›» only unfolds and never also chooses the network (2.1.30
       // tests: a TapHandler here let the row's own tap pick WireGuard as well).
       MouseArea { anchors.fill: parent; anchors.margins: -6; cursorShape: Qt.PointingHandCursor; onClicked: parent.clicked() }
      }
     }
     HoverHint { text: root.linkTip(modelData.key) }
    }
    CameraLinkDetails {
     visible: kindButton.open
     deviceId: root.deviceId
     kind: kindButton.modelData.key
     link: root.links[kindButton.modelData.key] || ({})
     allowed: kindButton.allowed
    }
    }
   }
   VerdictCard {
    objectName: "cameraBrokenAsk"
    visible: root.confirmBroken !== ""
    level: "warn"
    title: "«" + root.kindName(root.confirmBroken) + "» зараз не працює: відео там не буде. Все одно вибрати?"
    RowLayout {
     spacing: 6
     WindowButton { objectName: "cameraBrokenYes"; text: "Так, вибрати"; onClicked: { var k = root.confirmBroken; root.confirmBroken = ""; root.choose(k) } }
     WindowButton { objectName: "cameraBrokenNo"; text: "Скасувати"; primary: true; onClicked: root.confirmBroken = "" }
     Item { Layout.fillWidth: true }
    }
   }
   VerdictCard {
    id: hubAsk
    objectName: "cameraHubAsk"
    visible: root.confirmHub
    level: "warn"
    title: (root.hubKnown && String(wireguardHub.message || "")) || "WireGuard на цьому ПК ще не налаштовано."
    RowLayout {
     spacing: 6
     WindowButton {
      objectName: "cameraHubYes"; text: "Налаштувати WireGuard"
      enabled: Object.keys(root.hubWaits).length === 0
      onClicked: { root.hubWait(); if (!wireguardHub.setUp(hubAsk.title)) root.hubForget() }
     }
     WindowButton { objectName: "cameraHubNo"; text: "Скасувати"; primary: true; onClicked: root.hubDrop() }
     Item { Layout.fillWidth: true }
    }
   }
   VerdictCard {
    objectName: "cameraAllowAsk"
    visible: root.confirmAllow !== ""
    level: "warn"
    title: "«" + root.kindName(root.confirmAllow) + "» не дозволено для цієї камери. Дозволити й перейти на цю мережу?"
    RowLayout {
     spacing: 6
     WindowButton { objectName: "cameraAllowYes"; text: "Так"; primary: true; onClicked: { var k = root.confirmAllow; root.confirmAllow = ""; connectionsRuntime.setAllowed(root.deviceId, k, true); root.choose(k) } }
     WindowButton { objectName: "cameraAllowNo"; text: "Скасувати"; onClicked: root.confirmAllow = "" }
     Item { Layout.fillWidth: true }
    }
   }
   PlainText {
    objectName: "cameraFcLine"
    visible: root.fcKnown
    text: "Польотник: " + (root.fcPlain.plain || root.fcLine.text || "—")
    color: root.fcLine.ok === true ? theme.winOkText : (root.fcLine.ok === false ? theme.winWarnText : root.sub)
    font.family: theme.font; font.pixelSize: 14
    wrapMode: Text.WordWrap
    Layout.fillWidth: true
    Layout.topMargin: 3
   }
   // «Не вважати за проблему» of the GPS warning (owner 2026-12-10, Б) is given back here, for this drone.
   RowLayout {
    objectName: "cameraGpsIgnored"
    readonly property bool known: typeof gpsSource !== "undefined" && gpsSource !== null
    visible: known && root.deviceId !== "" && (gpsSource.ignored, gpsSource.ignoredFor(root.deviceId))
    Layout.fillWidth: true
    spacing: 8
    PlainText { text: "GPS: попередження вимкнено для цього дрона"; color: root.sub; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    WindowButton { objectName: "cameraGpsIgnoredBack"; text: "Повернути"; onClicked: gpsSource.setIgnoredFor(root.deviceId, false) }
   }
   PlainText { objectName: "cameraOursError"; visible: text !== ""; text: root.error; color: root.red; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  }

  // The camera's clock is set from this PC by itself at every connect (owner 2026-12-16): only shown here.
  FoldSection {
   id: diagSection
   objectName: "cameraDiagnostics"
   readonly property bool clockKnown: settingsColumn.facts.clockOffsetS !== undefined && settingsColumn.facts.clockOffsetS !== null
   readonly property bool fcTech: !!root.fcPlain.tech
   visible: root.ours && (clockKnown || fcTech)
   title: "Для діагностики"
   KeyValueGrid {
    boxed: true
    rows: {
     var out = []
     if (root.fcPlain.tech) out.push({k: "Польотник: порт", obj: "cameraFcTech", v: root.fcPlain.tech})
     if (!diagSection.clockKnown) return out
     out.push({k: "Годинник камери", obj: "cameraClockOffset",
            v: (function(o, ok) {
             var d = Math.abs(o) < 1 ? "збігається з ПК" : "відставав від ПК на " + Math.round(Math.abs(o)) + " с"
             if (o >= 1) d = "поспішав на " + Math.round(o) + " с"
             return d + (Math.abs(o) >= 2 ? (ok ? " · виправлено" : " · виправити не вдалося") : "")
            })(Number(settingsColumn.facts.clockOffsetS || 0), settingsColumn.facts.clockSynced === true),
            level: settingsColumn.facts.clockSynced === false ? "warn" : ""})
     return out
    }
   }
  }

  // Bottom: only the restart (never in flight) and «В архів» (owner 2026-12-10).
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 2; color: theme.winBorder }
  PlainText { visible: root.flyingBy !== ""; text: "Зараз на цій камері летить " + root.flyingBy + ": обслуговування — лише на землі."; color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  PlainText { objectName: "cameraRebootHeld"; visible: text !== ""; text: root.rebootHeld; color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  RowLayout {
   visible: !root.confirmReboot && !root.confirmStock
   Layout.fillWidth: true
   spacing: 6
   WindowButton {
    objectName: "cameraReboot"
    visible: root.guardKnown
    enabled: root.guardKnown && !cameraGuard.busy && root.flyingBy === "" && root.rebootHeld === ""
    text: "Перезапустити камеру"
    hint: "Камера перезапуститься; відео зникне приблизно на хвилину. Лише на землі."
    onClicked: root.confirmReboot = true
   }
   Item { Layout.fillWidth: true }
  }
  // Back to the official OpenIPC firmware (owner 2026-12-21): Uhiles's protection goes, the licence stays.
  RowLayout {
   visible: root.online && root.reflashKnown && !root.confirmStock && !root.confirmArchive && !root.confirmReboot && root.stockState.state !== "working"
   Layout.fillWidth: true
   spacing: 6
   WindowButton {
    objectName: "cameraRestoreStock"
    enabled: root.flyingBy === ""
    text: "Повернути стандартну прошивку"
    hint: "Камера отримає звичайну прошивку OpenIPC замість Uhiles. Лише на землі, без пропелерів."
    onClicked: root.confirmStock = true
   }
   Item { Layout.fillWidth: true }
  }
  VerdictCard {
   objectName: "cameraRestoreStockAsk"
   onVisibleChanged: if (visible) root.showAsk(this)
   visible: root.confirmStock
   level: "warn"
   title: "Повернути стандартну прошивку OpenIPC?"
   textName: "cameraRestoreStockWhat"
   text: "Дрон має стояти на землі. Захист Uhiles буде знято: станція більше не керуватиме камерою, налаштування на камері зітруться. Ліцензія лишається за цією камерою — поставити Uhiles знову можна безкоштовно («Пристрої» → «Додати»). Вхід після прошивки: root, пароль задаєте самі на сторінці камери."
    + (root.stockCloudNote !== "" ? " " + root.stockCloudNote : "")
   RowLayout {
    spacing: 6
    WindowButton { objectName: "cameraRestoreStockYes"; text: "Так, повернути"; danger: true; enabled: root.flyingBy === ""; onClicked: { root.confirmStock = false; cameraReflash.restoreStock(root.deviceId) } }
    WindowButton { objectName: "cameraRestoreStockNo"; text: "Скасувати"; primary: true; onClicked: root.confirmStock = false }
    Item { Layout.fillWidth: true }
   }
  }
  PlainText {
   objectName: "cameraRestoreStockState"
   visible: text !== ""
   text: root.stockState.stock || (root.stockState.state === "failed" && root.stockState.text) ? (root.stockState.text || "") : ""
   color: root.stockState.state === "failed" ? root.red : root.sub
   font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // Apart from the restart and red: a different, rarer act (owner 2026-12-20).
  RowLayout {
   visible: root.online && !root.confirmArchive && !root.confirmReboot && !root.confirmStock
   Layout.fillWidth: true
   Layout.topMargin: 6
   spacing: 6
   WindowButton {
    objectName: "cameraArchive"
    text: "Прибрати пристрій"
    danger: true
    hint: "Камера зникне з головного екрана. Повернути або остаточно видалити її можна в архіві."
    onClicked: root.confirmArchive = true
   }
   Item { Layout.fillWidth: true }
  }
  VerdictCard {
   objectName: "cameraRebootRow"
   onVisibleChanged: if (visible) root.showAsk(this)
   visible: root.confirmReboot
   level: "warn"
   title: "Відео зникне приблизно на хвилину. Перезапустити?"
   RowLayout {
    spacing: 6
    WindowButton { objectName: "cameraRebootYes"; text: "Так"; primary: true; enabled: root.flyingBy === "" && root.rebootHeld === ""; onClicked: { root.confirmReboot = false; cameraGuard.rebootFor(root.deviceId) } }
    WindowButton { text: "Скасувати"; onClicked: root.confirmReboot = false }
    Item { Layout.fillWidth: true }
   }
  }
  // What the restart said, for this camera only.
  PlainText {
   objectName: "cameraRebootResult"
   readonly property bool mine: root.guardKnown && cameraGuard.reportFor === root.deviceId
   visible: mine && text !== ""
   text: mine ? cameraGuard.message : ""
   color: root.sub
   font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }

  }

 }
 }
 }
}
