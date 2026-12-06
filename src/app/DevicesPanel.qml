import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal flashRequested()  // a camera that does not show up: flash it over an adapter or a programmer
 property color fg: theme.text
 property color muted: theme.textDim
 property color surface: theme.surface2
 property color raised: theme.hover
 property color accent: theme.ok
 property color blue: theme.accent
 property color amber: theme.warn
 property color line: theme.line
 property color danger: theme.bad
 property string authHost: ""
 property string authName: ""
 function readiness(item) { return item ? devicesModel.onboardingReadiness(item.host) : ({ready:false,stageable:false,reason:""}) }
 function readySaved(item) { if (!item) return false; for (var i = 0; i < devicesModel.homeItems.length; i++) if (devicesModel.homeItems[i].host === item.host) return true; return false }
 // Found cameras that are not saved yet: the saved ones are on the home screen.
 readonly property var newFound: devicesModel.discovered.filter(function(found) {
  for (var i = 0; i < devicesModel.items.length; i++) if (devicesModel.items[i].host === found.host) return false
  return true
 })
 // «Додавання камери» (owner, 2026-12-05): a camera the search found that is not added yet (new, deleted and found
 // again, or one that lost the station's trust) waits here with one «Додати»; the window does the rest.
 // Owner, 2026-12-05 («А»): only what the station recognised as a camera gets a card; routers, PCs and the like
 // fold into one line (their «Увійти» only confused).
 function cameraLike(item) { return !!(item.openipc || item.authRequired) }
 readonly property var newCameras: newFound.filter(function(item) { return root.cameraLike(item) })
 readonly property var otherDevices: newFound.filter(function(item) { return !root.cameraLike(item) })
 property bool otherOpen: false
 readonly property int cameraCount: newCameras.length + foundCameras.length
 component LinkText: Text {
  signal clicked()
  property alias hint: linkHint.text
  color: root.blue; font.pixelSize: 13; font.underline: linkArea.containsMouse
  MouseArea { id: linkArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: parent.clicked() }
  HoverHint { id: linkHint; delay: 400 }
 }
 readonly property bool addKnown: typeof cameraAdd !== "undefined" && cameraAdd !== null
 // «adding» too: a camera being flashed / prepared is never on the home screen before it is ready (owner, 2026-12-07).
 readonly property var foundCameras: devicesModel.items.filter(function(item) { return (item.onboardingState === "found" || item.onboardingState === "adding") && !item.archived })
 function startAdding(id) { if (id !== "" && root.addKnown) cameraAdd.start(id) }
 // A camera marked «Втрачено» that answers again (owner, 2026-12-05): the station does not connect to it.
 readonly property var lostFound: devicesModel.items.filter(function(item) {
  if (!item.lost) return false
  for (var i = 0; i < devicesModel.discovered.length; i++) if (devicesModel.discovered[i].host === item.host) return true
  return false
 })
 // The found device described (owner, 2026-12-06, «А»): what it is, then what the station will do with it.
 // Anything the station could not learn is said so («сенсор невідомий»), never left out.
 function describe(identity, host, mac) {
  var id = identity || {}
  var chip = String(id.platform || id.soc || "").toUpperCase()
  var parts = [chip !== "" ? chip : "чип невідомий", id.sensor ? "сенсор " + String(id.sensor).toUpperCase() : "сенсор невідомий",
               id.firmware ? "прошивка " + id.firmware : "прошивка невідома", host]
  if (mac) parts.push("MAC " + String(mac).toUpperCase())
  return parts.join(" · ")
 }
 function newPlan(item) {
  var r = root.readiness(item)
  if (r.ready) return root.readySaved(item) ? "Вже на головному екрані." : "Готова: після «Додати» з’явиться на головному екрані."
  if (item.authRequired && !item.identityVerified) return "Потрібен пароль камери: «Увійти», далі станція все зробить сама."
  if (r.reason) return r.reason
  return "Станція перевіряє, що це за пристрій."
 }
 readonly property string foundPlan: "Після «Додати» станція перевірить, чи прошивала її сама; якщо ні — один раз спитає й перепрошиє з нуля, потім підготує й перевірить відео."
 function foundActionText(item) {
  var r = root.readiness(item)
  if (r.ready) return root.readySaved(item) ? "" : "Додати"
  if (r.stageable) return r.state === "pending-firmware" ? "Підготувати прошивку" : "Зберегти для перевірки"
  return item.openipc && item.identityVerified ? "" : "Увійти"
 }
 function foundAction(item) {
  var state = root.readiness(item)
  if (state.ready) {
   var id = devicesModel.addDiscovered(item.host, item.name, true)
   if (id !== "") root.startAdding(id)
  } else if (state.stageable) {
   devicesModel.stageDiscovered(item.host)
  } else {
   root.authHost = item.host; root.authName = item.name; authPopup.open()
  }
 }
 // The camera-simulator the station started (virtual_camera_launch): never taken for a real camera.
 readonly property bool simulatorKnown: typeof simulatorLauncher !== "undefined" && simulatorLauncher !== null
 property bool simulatorOpen: false
 readonly property bool simulatorShown: simulatorKnown && simulatorLauncher.available && (simulatorOpen || simulatorLauncher.busy || simulatorLauncher.state === "running")
 readonly property string simulatorHost: typeof simulatorLauncher !== "undefined" && simulatorLauncher !== null ? simulatorLauncher.host : ""
 function foundName(item) { return (root.simulatorHost !== "" && item.host === root.simulatorHost ? "СИМУЛЯТОР · " : "") + root.plainFoundName(item) }
 function plainFoundName(item) { return item.name && item.name !== item.host && item.name.indexOf(item.host) < 0 ? item.name : ((item.openipc || (item.identity && item.identity.platform)) ? "Нова камера OpenIPC" : "Пристрій у мережі") }

 Rectangle { anchors.fill: parent; color: theme.surface }
 ColumnLayout {
  anchors.fill: parent
  anchors.margins: 20
  spacing: 14
  RowLayout {
   Layout.fillWidth: true
   Text { text: "Пристрої"; color: fg; font.pixelSize: 26; font.bold: true }
   Item { Layout.fillWidth: true }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested(); HoverHint { text: "Повернутися до попереднього екрана." } }
  }

  // One line, one action (owner, 2026-12-05, «А»): what the search is doing and «Шукати ще раз».
  Rectangle {
   objectName: "devicesSearch"
   Layout.fillWidth: true; implicitHeight: searchColumn.implicitHeight + 24; radius: theme.radius; color: theme.surface2; border.color: theme.line
   ColumnLayout {
    id: searchColumn
    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 14
    spacing: 8
    RowLayout {
     Layout.fillWidth: true; spacing: 10
     Text {
      objectName: "devicesSearchText"
      Layout.fillWidth: true; color: devicesModel.scanning || root.cameraCount > 0 ? fg : muted; font.pixelSize: 15; font.bold: true; elide: Text.ElideRight
      text: devicesModel.scanning ? "Шукаю… " + devicesModel.scanDone + " з " + Math.max(devicesModel.scanTotal, devicesModel.scanDone) : (root.cameraCount > 0 ? "Знайдено камер: " + root.cameraCount : "Камер не знайдено")
     }
     Button { objectName: "devicesSearchAgain"; text: devicesModel.scanning ? "Скасувати" : "Шукати ще раз"; Layout.preferredHeight: theme.target; onClicked: devicesModel.scanning ? devicesModel.cancelDiscovery() : devicesModel.discoverOpenIPC(); HoverHint { text: devicesModel.scanning ? "Зупинити поточний пошук." : "Ще раз перевірити мережі цього ПК." } }
    }
    ProgressBar { visible: devicesModel.scanning; Layout.fillWidth: true; from: 0; to: Math.max(1, devicesModel.scanTotal); value: devicesModel.scanDone }
   }
  }

  SimulatorLauncherBox {
   visible: root.simulatorShown
   onSearchRequested: devicesModel.discoverOpenIPC()
   onManualRequested: manualPopup.open()
  }

  Flickable {
   id: devicesScroll
   Layout.fillWidth: true; Layout.fillHeight: true
   contentHeight: listColumn.implicitHeight; clip: true; boundsBehavior: Flickable.StopAtBounds
   ScrollBar.vertical: ScrollBar { policy: devicesScroll.contentHeight > devicesScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
   ColumnLayout {
    id: listColumn
    width: devicesScroll.width - theme.scrollGutter; spacing: 8

    Repeater {
     model: root.lostFound
     delegate: Rectangle {
      objectName: "lostCameraSeen"
      Layout.fillWidth: true
      implicitHeight: lostText.implicitHeight + 20
      radius: theme.radius
      color: theme.badTint
      border.color: theme.bad
      Text {
       id: lostText
       anchors.fill: parent; anchors.margins: 10
       text: "⚠ Втрачена камера «" + (modelData.displayName || modelData.name) + "» знову в мережі (" + modelData.host + "). Станція до неї не підключається. Якщо камеру повернули, перепрошийте її («Прошити через адаптер») і лише тоді поверніть з архіву."
       color: fg; wrapMode: Text.Wrap; font.pixelSize: 13
      }
     }
    }
    // «Знайдено нову камеру»: one «Додати» each; the window flashes, prepares and checks it by itself.
    Repeater {
     model: root.foundCameras
     delegate: Rectangle {
      id: foundRect
      objectName: "foundCamera"
      required property var modelData
      readonly property bool adding: root.addKnown && cameraAdd.deviceId === modelData.id && (["check", "confirm", "flash", "reboot", "prepare", "video", "adapter", "claim", "reset"].indexOf(cameraAdd.phase) >= 0 || modelData.onboardingState === "adding")
      Layout.fillWidth: true; implicitHeight: foundColumn.implicitHeight + 24; radius: theme.radius; color: theme.surface2; border.color: blue; border.width: 2
      RowLayout {
       anchors.fill: parent; anchors.margins: 12; spacing: 12
       Text { text: "◉"; color: blue; font.pixelSize: 22 }
       ColumnLayout { id: foundColumn; Layout.fillWidth: true; spacing: 2
        Text { text: "Знайдено нову камеру · " + modelData.displayName; color: fg; font.pixelSize: 15; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
        Text { objectName: "foundCameraWhat"; text: root.describe(modelData.openipcIdentity, modelData.host, (modelData.openipcIdentity || {}).mac || (modelData.openipcIdentity || {}).seenMac); color: muted; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
        Text { objectName: "foundCameraPlan"; text: root.foundPlan; color: muted; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true } }
       PrimaryButton {
        objectName: "foundCameraAdd"
        big: false
        text: foundRect.adding ? "Відкрити" : "Додати"
        onClicked: root.startAdding(modelData.id)
        HoverHint { text: "Станція сама перевірить камеру, за потреби прошиє її з нуля (спитає один раз), підготує й перевірить відео. Потім камера з’явиться на головному екрані." }
       }
      }
     }
    }
    // Cameras the search recognised: each with its own button, nothing to select first.
    Text { visible: devicesModel.scanning && root.cameraCount === 0; text: "Знайдені камери з’являться тут одразу, щойно відповідатимуть."; color: muted; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
    Repeater {
     model: root.newCameras
     delegate: Rectangle {
      objectName: "foundCard"
      required property var modelData
      Layout.fillWidth: true; implicitHeight: newColumn.implicitHeight + 24; radius: theme.radius; color: theme.surface2; border.color: theme.line
      RowLayout {
       anchors.fill: parent; anchors.margins: 12; spacing: 12
       Text { text: "◉"; color: blue; font.pixelSize: 22 }
       ColumnLayout { id: newColumn; Layout.fillWidth: true; spacing: 2
        Text { text: root.foundName(modelData); color: fg; font.pixelSize: 15; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
        Text { objectName: "foundCardWhat"; text: root.describe(modelData.identity, modelData.host, modelData.mac); color: muted; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
        Text { objectName: "foundCardPlan"; text: root.newPlan(modelData); color: root.readiness(modelData).ready ? accent : muted; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true } }
       PrimaryButton { objectName: "foundAdd"; big: false; visible: root.foundActionText(modelData) !== ""; text: root.foundActionText(modelData); onClicked: root.foundAction(modelData); HoverHint { text: "Станція сама перевірить камеру, підготує її й перевірить відео. Потім камера з’явиться на головному екрані." } }
      }
     }
    }
    Text { objectName: "devicesNotFound"; visible: !devicesModel.scanning && root.cameraCount === 0; text: "Нова камера із заводською прошивкою в мережі не видна: прошийте її через адаптер (посилання внизу)."; color: muted; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }

    // Everything else that answered (routers, PCs…): folded, kept only for the rare case.
    LinkText {
     objectName: "devicesOther"
     visible: root.otherDevices.length > 0; Layout.topMargin: 6
     color: muted
     text: "Є ще " + root.otherDevices.length + " пристр" + (root.otherDevices.length === 1 ? "ій" : (root.otherDevices.length < 5 ? "ої" : "оїв")) + ", не схож" + (root.otherDevices.length === 1 ? "ий" : "их") + " на камеру " + (root.otherOpen ? "▾" : "▸")
     hint: "Роутери, комп’ютери та інше в мережі. Якщо серед них ваша камера, увійдіть до неї тут."
     onClicked: root.otherOpen = !root.otherOpen
    }
    Repeater {
     model: root.otherOpen ? root.otherDevices : []
     delegate: RowLayout {
      objectName: "otherDevice"
      required property var modelData
      Layout.fillWidth: true; Layout.leftMargin: 12; spacing: 10
      Text { text: modelData.host + (root.plainFoundName(modelData) !== "Пристрій у мережі" ? " · " + root.plainFoundName(modelData) : ""); color: muted; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true }
      Button { text: "Увійти"; flat: true; onClicked: root.foundAction(modelData); HoverHint { text: "Якщо це камера з паролем: ввести логін і перевірити її." } }
     }
    }
    Item { implicitHeight: 6 }
   }
  }

  // Rare ways in (owner, 2026-12-05, «А»): small links at the bottom.
  RowLayout {
   Layout.fillWidth: true; spacing: 22
   LinkText { objectName: "devicesManual"; text: "Вказати IP вручну"; hint: "Камера в іншій мережі чи пошук її не бачить: перевірити її за приватною IPv4-адресою."; onClicked: manualPopup.open() }
   LinkText { objectName: "devicesFlash"; text: "Прошити через адаптер"; hint: "Камера нова, із заводською прошивкою чи не запускається: прошити її через USB-UART адаптер або програматор. Станція веде крок за кроком."; onClicked: root.flashRequested() }
   // «Камера-симулятор» (owner, 2026-12-05): only when the station runs from the project folder.
   LinkText { objectName: "devicesSimulator"; visible: root.simulatorKnown && simulatorLauncher.available; text: "◈ Камера-симулятор"; color: "#b48cff"; hint: "Несправжня камера для перевірки станції без дрона (лише на ПК розробника)."; onClicked: root.simulatorOpen = !root.simulatorShown }
   Item { Layout.fillWidth: true }
  }
 }

 Popup {
  id: manualPopup
  anchors.centerIn: parent; width: Math.min(500, root.width - 40); modal: true; padding: 20
  property string verifiedHost: ""
  property string addedHost: ""
  // Owner's option «Б» (2026-12-05): one action button at a time, never a disabled one.
  // check → «Перевірити»; ready → «Додати»; auth → «Ввести логін»; retry → «Спробувати ще раз»; done → «Готово».
  readonly property bool hostMatches: verifiedHost !== "" && manualIp.text.trim() === verifiedHost
  readonly property string step: devicesModel.manualBusy ? "busy"
   : (devicesModel.manualStatus === "added" || devicesModel.manualStatus === "staged") ? "done"
   : (devicesModel.manualStatus === "verified" && hostMatches && devicesModel.manualResult.camera === true && devicesModel.manualResult.openipc === true && devicesModel.manualResult.identityVerified === true) ? "ready"
   : devicesModel.manualStatus === "auth-required" ? "auth"
   : (devicesModel.manualStatus === "error" || devicesModel.manualStatus === "candidate") ? "retry"
   : "check"
  function identityLine() { var id = devicesModel.manualResult.identity || {}; var parts = ["OpenIPC"]; [id.platform || id.soc, id.sensor, id.firmware].forEach(function(p) { if (p) parts.push(p) }); return "✓ " + parts.join(" · ") }
  function invalidateEvidence(hostText) { verifiedHost = ""; addedHost = ""; devicesModel.invalidateManualIp(hostText) }
  function check() { devicesModel.inspectManualIp(manualIp.text) }
  function add() {
   var id = devicesModel.addDiscovered(verifiedHost, "OpenIPC " + verifiedHost, true)
   if (id === "") return
   addedHost = verifiedHost
   // A camera not added yet: «Додавання камери» takes it from here (owner, 2026-12-05).
   if (devicesModel.manualStatus === "found") { close(); root.startAdding(id) }
  }
  function primary() { if (step === "check" || step === "retry") check(); else if (step === "ready") add(); else if (step === "auth") { root.authHost = manualIp.text.trim(); root.authName = "OpenIPC " + root.authHost; authPopup.open() } else if (step === "done") close() }
  onOpened: { manualIp.text = root.simulatorHost; invalidateEvidence(manualIp.text); manualIp.forceActiveFocus() }
  background: Rectangle { color: theme.surface; radius: 18; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 13
   Text { text: "Вказати IP"; color: fg; font.pixelSize: 22; font.bold: true }
   Text { text: "Введіть адресу пристрою. Решту програма перевірить автоматично."; color: muted; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   TextField { id: manualIp; Layout.fillWidth: true; placeholderText: "192.168.1.50"; inputMethodHints: Qt.ImhFormattedNumbersOnly; readOnly: manualPopup.step === "busy" || manualPopup.step === "done"; onTextEdited: manualPopup.invalidateEvidence(text); onAccepted: manualPopup.primary(); HoverHint { text: "Приватна IPv4-адреса пристрою. Enter — те саме, що кнопка нижче." } }
   Text { objectName: "manualSimulatorHint"; visible: root.simulatorHost !== "" && manualIp.text.trim() === root.simulatorHost; text: "Це адреса камери-симулятора, яку запустила станція."; color: "#b48cff"; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Connections { target: devicesModel; function onManualChanged() { if (devicesModel.manualStatus === "verified") manualPopup.verifiedHost = devicesModel.manualResult.host || ""; if (devicesModel.manualStatus === "added") manualPopup.addedHost = devicesModel.manualResult.host || "" } }
   Text { visible: manualPopup.step === "busy"; text: "Перевіряю…"; color: blue; font.bold: true }
   // The check's result, shown once.
   Rectangle { visible: manualPopup.step === "ready"; Layout.fillWidth: true; implicitHeight: readyText.implicitHeight + 20; radius: 12; color: theme.okTint; Text { id: readyText; anchors.fill: parent; anchors.margins: 10; text: manualPopup.identityLine(); color: accent; font.bold: true; wrapMode: Text.WordWrap; verticalAlignment: Text.AlignVCenter } }
   // The add's result, shown once; «Підготовка камери» starts by itself afterwards.
   Rectangle { visible: manualPopup.step === "done"; Layout.fillWidth: true; implicitHeight: doneColumn.implicitHeight + 20; radius: 12; color: devicesModel.manualStatus === "added" ? theme.okTint : theme.surface2
    Column { id: doneColumn; anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 10; spacing: 4
     Text { width: parent.width; text: devicesModel.manualMessage; color: devicesModel.manualStatus === "added" ? accent : amber; font.bold: true; wrapMode: Text.WordWrap }
     Text { visible: devicesModel.manualStatus === "added"; width: parent.width; text: "Станція сама підготує камеру до польоту."; color: muted; wrapMode: Text.WordWrap } } }
   Text { visible: manualPopup.step === "auth" || (manualPopup.step === "retry" && devicesModel.manualStatus === "candidate"); text: devicesModel.manualMessage; color: amber; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.bold: true }
   Text { visible: manualPopup.step === "retry" && devicesModel.manualError !== ""; text: devicesModel.manualError; color: danger; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.bold: true }
   RowLayout {
    Layout.fillWidth: true
    Button {
     visible: manualPopup.step !== "busy"
     font.bold: true
     text: ({ check: "Перевірити", ready: "Додати", auth: "Ввести логін", retry: "Спробувати ще раз", done: "Готово" })[manualPopup.step] || "Перевірити"
     onClicked: manualPopup.primary()
     HoverHint { text: manualPopup.step === "ready" ? "Відкрити «Додавання камери»: станція сама перевірить, за потреби прошиє, підготує камеру й покаже її на головному екрані." : (manualPopup.step === "done" ? "Закрити вікно." : "Перевірити доступність, OpenIPC та ідентичність пристрою.") }
    }
    Item { Layout.fillWidth: true }
    Button { visible: manualPopup.step !== "done"; text: "Закрити"; flat: true; onClicked: manualPopup.close() }
   }
  }
 }

 Popup {
  id: authPopup
  anchors.centerIn: parent; width: Math.min(440, root.width - 40); modal: true; padding: 20
  background: Rectangle { color: theme.surface; radius: 18; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 12
   Text { text: "Доступ до пристрою"; color: fg; font.pixelSize: 22; font.bold: true }
   Text { text: root.authHost; color: muted }
   TextField { id: authUser; Layout.fillWidth: true; text: "root"; placeholderText: "Логін" }
   TextField { id: authPassword; Layout.fillWidth: true; placeholderText: "Пароль"; echoMode: TextInput.Password }
   Text { visible: devicesModel.manualError !== ""; text: devicesModel.manualError; color: danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    Layout.fillWidth: true
    Button {
     text: "Перевірити й додати"; font.bold: true
     onClicked: { var added = devicesModel.authenticateAndAdd(root.authHost, root.authName, authUser.text, authPassword.text); authPassword.text = ""; if (added !== "") { authPopup.close(); if (devicesModel.manualStatus === "found") { manualPopup.close(); root.startAdding(added) } } }
     HoverHint { text: "Дані доступу використовуються лише для перевірки цієї сесії." }
    }
    Item { Layout.fillWidth: true }
    Button { text: "Скасувати"; flat: true; onClicked: { authPassword.text = ""; authPopup.close() } }
   }
  }
 }
}
