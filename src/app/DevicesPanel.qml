import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal activateDevice(string deviceId)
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
 property var selectedFound: null
 property var selectedSaved: null
 property string authHost: ""
 property string authName: ""
 function value(v) { return v === undefined || v === null || v === "" ? "Не визначено" : v }
 function lastActivity(timestamp) { return !timestamp ? "Ще не спостерігалася" : Qt.formatDateTime(new Date(Number(timestamp) * 1000), "dd.MM.yyyy hh:mm") }
 function selectFound(item) { selectedFound = item }
 function readiness(item) { return item ? devicesModel.onboardingReadiness(item.host) : ({ready:false,stageable:false,reason:""}) }
 function readySaved(item) { if (!item) return false; for (var i = 0; i < devicesModel.homeItems.length; i++) if (devicesModel.homeItems[i].host === item.host) return true; return false }
 // Found cameras that are not saved yet: the saved ones are already on the left.
 readonly property var newFound: devicesModel.discovered.filter(function(found) {
  for (var i = 0; i < devicesModel.items.length; i++) if (devicesModel.items[i].host === found.host) return false
  return true
 })
 // «Додавання камери» (owner, 2026-12-05): a camera the search found that is not added yet (new, deleted and found
 // again, or one that lost the station's trust) waits here with one «Додати»; the window does the rest.
 readonly property bool addKnown: typeof cameraAdd !== "undefined" && cameraAdd !== null
 readonly property var foundCameras: devicesModel.items.filter(function(item) { return item.onboardingState === "found" && !item.archived })
 readonly property var savedCameras: devicesModel.items.filter(function(item) { return item.onboardingState !== "found" || item.archived })
 function startAdding(id) { if (id !== "" && root.addKnown) cameraAdd.start(id) }
 // A camera marked «Втрачено» that answers again (owner, 2026-12-05): the station does not connect to it.
 readonly property var lostFound: devicesModel.items.filter(function(item) {
  if (!item.lost) return false
  for (var i = 0; i < devicesModel.discovered.length; i++) if (devicesModel.discovered[i].host === item.host) return true
  return false
 })
 function savedStateText(item) { var prep = typeof cameraPrepare !== "undefined" && cameraPrepare !== null ? cameraPrepare.stateText(item.id) : ""; if (prep !== "") return prep; return item.onboardingState === "pending-firmware" ? "Потрібна перевірка прошивки" : (item.onboardingState === "pending-video" ? "Потрібна перевірка відео" : item.healthLabel) }

 function foundStatus(item) {
  var r = root.readiness(item)
  if (r.ready) return root.readySaved(item) ? "Вже на головному екрані" : "Готова до додавання"
  if (r.stageable) return r.reason
  return item.authRequired ? "Потрібен логін" : (item.openipc ? "Перевіряю доступ" : "Пристрій у мережі, не схожий на камеру")
 }
 function foundActionText(item) {
  var r = root.readiness(item)
  if (r.ready) return root.readySaved(item) ? "" : "Додати"
  if (r.stageable) return r.state === "pending-firmware" ? "Підготувати прошивку" : "Зберегти для перевірки"
  return item.openipc && item.identityVerified ? "" : "Увійти"
 }
 function foundAction(item) {
  selectedFound = item
  var state = root.readiness(item)
  if (state.ready) {
   var id = devicesModel.addDiscovered(item.host, item.name, true)
   if (id !== "") { selectedSaved = null; selectedFound = null; root.startAdding(id) }
  } else if (state.stageable) {
   devicesModel.stageDiscovered(item.host)
  } else {
   root.authHost = item.host; root.authName = item.name; authPopup.open()
  }
 }
 function savedLevel(item) { return item.onboardingState === "ready" && item.health === "ready" ? "ready" : (item.health === "problem" ? "problem" : "attention") }
 // The camera-simulator the station started (virtual_camera_launch): never taken for a real camera.
 readonly property bool simulatorKnown: typeof simulatorLauncher !== "undefined" && simulatorLauncher !== null
 property bool simulatorOpen: false
 readonly property bool simulatorShown: simulatorKnown && simulatorLauncher.available && (simulatorOpen || simulatorLauncher.busy || simulatorLauncher.state === "running")
 readonly property string simulatorHost: typeof simulatorLauncher !== "undefined" && simulatorLauncher !== null ? simulatorLauncher.host : ""
 function foundName(item) { return (root.simulatorHost !== "" && item.host === root.simulatorHost ? "СИМУЛЯТОР · " : "") + root.plainFoundName(item) }
 function plainFoundName(item) { return item.name && item.name !== item.host && item.name.indexOf(item.host) < 0 ? item.name : (item.openipc ? "Нова камера OpenIPC" : "Пристрій у мережі") }

 Rectangle { anchors.fill: parent; color: theme.surface }
 ColumnLayout {
  anchors.fill: parent
  anchors.margins: 20
  spacing: 14
  RowLayout {
   Layout.fillWidth: true
   ColumnLayout { spacing: 3; Text { text: "Пристрої"; color: fg; font.pixelSize: 26; font.bold: true } Text { text: "Станція сама шукає пристрої в мережах цього ПК і перевіряє збережені."; color: muted; font.pixelSize: 13 } }
   Item { Layout.fillWidth: true }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested(); HoverHint { text: "Повернутися до попереднього екрана." } }
  }

  // One line that says what the search is doing; the bar fills while it runs.
  Rectangle {
   objectName: "devicesSearch"
   Layout.fillWidth: true; implicitHeight: searchColumn.implicitHeight + 24; radius: theme.radius; color: theme.surface2; border.color: theme.line
   ColumnLayout {
    id: searchColumn
    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 14
    spacing: 8
    RowLayout {
     Layout.fillWidth: true; spacing: 10
     StatusChip { level: devicesModel.scanning ? "attention" : (root.newFound.length + root.foundCameras.length > 0 ? "ready" : "unknown"); label: devicesModel.scanning ? "Шукаю…" : (root.newFound.length + root.foundCameras.length > 0 ? "Є нові" : "Пошук завершено") }
     Text {
      objectName: "devicesSearchText"
      Layout.fillWidth: true; color: fg; font.pixelSize: 14; wrapMode: Text.Wrap
      text: devicesModel.scanning
       ? "Перевірено адрес: " + devicesModel.scanDone + " з " + Math.max(devicesModel.scanTotal, devicesModel.scanDone) + (devicesModel.foundCount > 0 ? " · відповіли: " + devicesModel.foundCount : "")
       : (root.newFound.length + root.foundCameras.length > 0 ? "Нових пристроїв: " + (root.newFound.length + root.foundCameras.length) + ". Додайте потрібний кнопкою «Додати» поруч із ним." : "Нових пристроїв немає. Збережені пристрої нижче.")
     }
     Button { objectName: "devicesSearchAgain"; text: devicesModel.scanning ? "Скасувати" : "Шукати ще раз"; Layout.preferredHeight: theme.target; onClicked: devicesModel.scanning ? devicesModel.cancelDiscovery() : devicesModel.discoverOpenIPC(); HoverHint { text: devicesModel.scanning ? "Зупинити поточний пошук." : "Автоматично перевірити доступні безпечні приватні мережі." } }
     Button { text: "Додати вручну"; flat: true; Layout.preferredHeight: theme.target; onClicked: manualPopup.open(); HoverHint { text: "Перевірити камеру безпосередньо за приватною IPv4-адресою." } }
     // Owner, 2.0.45 tests: flashing over an adapter beside the search, easy to see.
     // «Камера-симулятор» (owner, 2026-12-05, option «А»): a separate item here, only when the station runs from the
     // project folder; launched here, then added right here the normal way.
     Button { objectName: "devicesSimulator"; visible: root.simulatorKnown && simulatorLauncher.available; text: "◈ Камера-симулятор"; flat: !root.simulatorShown; Layout.preferredHeight: theme.target; onClicked: root.simulatorOpen = !root.simulatorShown; HoverHint { delay: 400; text: "Несправжня камера для перевірки станції без дрона (лише на ПК розробника)." } }
     Button { objectName: "devicesFlash"; text: "Прошити через адаптер"; Layout.preferredHeight: theme.target; onClicked: root.flashRequested(); HoverHint { delay: 400; text: "Камера нова, із заводською прошивкою чи не запускається: прошити її через USB-UART адаптер або програматор. Станція веде крок за кроком." } }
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
      readonly property bool adding: root.addKnown && cameraAdd.deviceId === modelData.id && ["check", "confirm", "flash", "reboot", "prepare", "video", "adapter"].indexOf(cameraAdd.phase) >= 0
      Layout.fillWidth: true; implicitHeight: 76; radius: theme.radius; color: theme.surface2; border.color: blue; border.width: 2
      RowLayout {
       anchors.fill: parent; anchors.margins: 12; spacing: 12
       Text { text: "◉"; color: blue; font.pixelSize: 22 }
       ColumnLayout { Layout.fillWidth: true; spacing: 2
        Text { text: "Знайдено нову камеру"; color: fg; font.pixelSize: 15; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
        Text { text: modelData.displayName + " · " + modelData.host + (modelData.openipcIdentity.platform ? " · " + String(modelData.openipcIdentity.platform).toUpperCase() : ""); color: muted; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true } }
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
    // New cameras: each with its own button, nothing to select first.
    Text { visible: root.newFound.length > 0 || devicesModel.scanning; text: "НОВІ ПРИСТРОЇ"; color: muted; font.bold: true; font.pixelSize: 12; Layout.topMargin: 4 }
    Text { visible: devicesModel.scanning && root.newFound.length === 0; text: "Знайдені пристрої з’являться тут одразу, щойно відповідатимуть."; color: muted; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
    Repeater {
     model: root.newFound
     delegate: Rectangle {
      objectName: "foundCard"
      required property var modelData
      Layout.fillWidth: true; implicitHeight: 72; radius: theme.radius; color: theme.surface2; border.color: theme.line
      RowLayout {
       anchors.fill: parent; anchors.margins: 12; spacing: 12
       Text { text: "◉"; color: blue; font.pixelSize: 22 }
       ColumnLayout { Layout.fillWidth: true; spacing: 2
        Text { text: root.foundName(modelData); color: fg; font.pixelSize: 15; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
        Text { text: root.foundStatus(modelData); color: root.readiness(modelData).ready ? accent : muted; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true } }
       Button { text: "Відомості"; flat: true; onClicked: { selectedFound = modelData; detailsPopup.open() } HoverHint { text: "Показати спостережену ідентичність та технічні відомості." } }
       PrimaryButton { objectName: "foundAdd"; big: false; visible: root.foundActionText(modelData) !== ""; text: root.foundActionText(modelData); onClicked: root.foundAction(modelData); HoverHint { text: "Прошивка та відео мають бути підтверджені до появи пристрою на головному екрані." } }
      }
     }
    }

    // Nothing new found: what to do with a camera that does not show up.
    Rectangle {
     objectName: "devicesNotFound"
     visible: !devicesModel.scanning && root.newFound.length === 0 && root.foundCameras.length === 0
     Layout.fillWidth: true; implicitHeight: notFoundRow.implicitHeight + 28; radius: theme.radius; color: theme.surface2; border.color: theme.warn
     RowLayout {
      id: notFoundRow
      anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 14
      spacing: 12
      ColumnLayout { Layout.fillWidth: true; spacing: 3
       Text { text: "Камеру не знайдено?"; color: fg; font.pixelSize: 15; font.bold: true }
       Text { text: "Нова камера із заводською прошивкою або камера, що не запускається, у мережі не видна. Її прошивають через USB-UART адаптер або програматор: станція покаже кожен крок і сама знайде камеру після прошивки."; color: muted; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
      }
      PrimaryButton { objectName: "devicesFlashCard"; big: false; text: "Прошити через адаптер"; onClicked: root.flashRequested() }
     }
    }

    // Saved cameras.
    RowLayout { Layout.fillWidth: true; Layout.topMargin: 10; Text { text: "МОЇ ПРИСТРОЇ"; color: muted; font.bold: true; font.pixelSize: 12 } Text { text: root.savedCameras.length > 0 ? root.savedCameras.length : ""; color: muted; font.pixelSize: 12 } }
    Text { visible: root.savedCameras.length === 0; text: devicesModel.scanning ? "Збережених пристроїв ще немає. Перевірений пристрій станція збереже сама." : "Збережених пристроїв ще немає. Увімкніть пристрій у тій самій мережі й натисніть «Шукати ще раз»."; color: muted; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
    Repeater {
     model: root.savedCameras
     delegate: Rectangle {
      objectName: "savedCard"
      required property var modelData
      Layout.fillWidth: true; implicitHeight: 72; radius: theme.radius; color: theme.surface2
      border.color: modelData.active ? accent : theme.line; border.width: modelData.active ? 2 : 1
      RowLayout {
       anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; height: 72; anchors.leftMargin: 12; anchors.rightMargin: 12; spacing: 12
       ColumnLayout { Layout.fillWidth: true; spacing: 2
        Text { text: modelData.displayName; color: fg; font.pixelSize: 15; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
        Text { text: modelData.deviceTypeLabel + (modelData.versionLabel && modelData.versionLabel !== "Не спостерігалася" ? " · " + modelData.versionLabel : "") + " · " + root.lastActivity(modelData.lastObservedAt); color: muted; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true } }
       StatusChip { compact: true; level: modelData.active ? "ready" : root.savedLevel(modelData); label: modelData.active ? "Активна" : root.savedStateText(modelData) }
       Button { text: "Відомості"; flat: true; onClicked: { selectedSaved = modelData; savedDetails.open() } HoverHint { text: "Показати збережені відомості про пристрій." } }
       Button { visible: !modelData.active && modelData.onboardingState === "ready"; text: "Зробити активною"; onClicked: { selectedSaved = modelData; root.activateDevice(selectedSaved.id) } HoverHint { text: "Вибрати лише перевірений пристрій як активний для FPV." } }
      }
     }
    }
    Item { implicitHeight: 6 }
   }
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
   selectedSaved = null; addedHost = verifiedHost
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

 Popup {
  id: detailsPopup
  anchors.centerIn: parent; width: Math.min(540, root.width - 40); modal: true; padding: 20
  background: Rectangle { color: theme.surface; radius: 18; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 9
   Text { text: "Відомості про пристрій"; color: fg; font.pixelSize: 21; font.bold: true }
   Text { text: "Адреса  " + (selectedFound ? selectedFound.host : ""); color: fg }
   Text { text: "OpenIPC  " + (selectedFound && selectedFound.openipc ? "підтверджено" : "не підтверджено"); color: selectedFound && selectedFound.openipc ? accent : muted }
   Text { text: "Платформа / SoC  " + value(selectedFound ? selectedFound.identity.platform : "") + " / " + value(selectedFound ? selectedFound.identity.soc : ""); color: fg }
   Text { text: "Сенсор  " + value(selectedFound ? selectedFound.identity.sensor : ""); color: fg }
   Text { text: "Прошивка  " + value(selectedFound ? selectedFound.identity.firmware : ""); color: fg }
   Button { text: "Закрити"; Layout.alignment: Qt.AlignRight; onClicked: detailsPopup.close() }
  }
 }

 Popup {
  id: savedDetails
  anchors.centerIn: parent; width: Math.min(500, root.width - 40); modal: true; padding: 20
  background: Rectangle { color: theme.surface; radius: 18; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 9
   Text { text: selectedSaved ? selectedSaved.displayName : "Камера"; color: fg; font.pixelSize: 21; font.bold: true }
   Text { text: selectedSaved ? selectedSaved.host : ""; color: muted }
   Text { visible: selectedSaved && selectedSaved.onboardingState !== "ready"; text: selectedSaved ? root.savedStateText(selectedSaved) : ""; color: amber; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Text { text: selectedSaved && selectedSaved.openipcIdentity.verified ? "OpenIPC підтверджено" : "OpenIPC не підтверджено"; color: selectedSaved && selectedSaved.openipcIdentity.verified ? accent : muted }
   Text { visible: selectedSaved && selectedSaved.openipcIdentity.verified; text: "Платформа / SoC  " + value(selectedSaved ? selectedSaved.openipcIdentity.platform : "") + " / " + value(selectedSaved ? selectedSaved.openipcIdentity.soc : ""); color: fg }
   Text { visible: selectedSaved && selectedSaved.openipcIdentity.verified; text: "Сенсор  " + value(selectedSaved ? selectedSaved.openipcIdentity.sensor : ""); color: fg }
   Button { text: "Закрити"; Layout.alignment: Qt.AlignRight; onClicked: savedDetails.close() }
  }
 }
}
