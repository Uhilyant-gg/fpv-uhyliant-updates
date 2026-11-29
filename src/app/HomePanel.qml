import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Home before flight. Answers in under 10 seconds: is everything ready, what works, what needs
// attention, what to do now — with exactly one primary action ("Почати політ" or "Знайти камеру").
// Only what is connected or set up is listed; nothing is guessed.
Item {
 id: root
 property bool restartLater: false
 signal openDevices()
 signal openFirmware()
 signal openUpdate()
 signal openDiagnostics()
 signal openPreflight()
 signal openTimeline()
 signal openOsdSettings()
 signal openBackup()
 signal openController()
 signal openPresets()
 signal openRecording()
 signal openFlights()
 signal openStationSettings()
 signal openVehicleSettings()
 signal openService()
 signal connectDevice(string deviceId)
 signal openPreflightFor(string deviceId)
 signal openFirmwareFor(string deviceId)
 signal runNextAction(string action)
 signal quitRequested()
 signal minimizeRequested()
 signal maximizeToggleRequested()
 signal moveToScreenRequested()
 // Set by the window: whether it fills the screen, and how many displays there are.
 property bool windowMaximized: true
 property int screenCount: 1

 Theme { id: theme }
 property bool menuOpen: false
 readonly property var menuItems: [
  {label: "Політ", detail: "Передпольотна перевірка й політ", glyph: "▶", action: "flight", section: "main"},
  {label: "Пристрої", detail: "Камери, польотники й пульти", glyph: "◉", action: "devices", section: "main"},
  {label: "Журнал польотів", detail: "Усі польоти за днями", glyph: "▤", action: "flights", section: "main"},
  {label: "Налаштування", detail: "Пресети, OSD, пульт, запис, резервна копія, вигляд", glyph: "⚙", action: "settings", section: "main"},
  {label: "Сервіс", detail: "Діагностика, події, прошивка камери", glyph: "⌕", action: "service", section: "main"}
 ]

 // The camera the readiness block talks about: the active one, the one the pilot clicked, or the first.
 property string pickedId: ""
 readonly property var focusCamera: {
  var items = devicesModel.homeItems
  var picked = null, active = null
  for (var i = 0; i < items.length; i++) {
   if (items[i].id === root.pickedId) picked = items[i]
   if (items[i].active) active = items[i]
  }
  return picked || active || (items.length > 0 ? items[0] : null)
 }
 readonly property string focusId: focusCamera ? focusCamera.id : ""
 readonly property var telemetry: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? (telemetryRuntime.telemetry || ({})) : ({})
 readonly property string controllerHealth: typeof controllerRuntime !== "undefined" && controllerRuntime ? (controllerRuntime.health || "unknown") : "unknown"
 readonly property string controllerSummary: typeof controllerRuntime !== "undefined" && controllerRuntime ? (controllerRuntime.summary || "") : ""

 function canEnterFpv(deviceId) {
  if (!deviceId) return false
  for (var i = 0; i < devicesModel.items.length; i++) {
   if (devicesModel.items[i].id !== deviceId) continue
   for (var n = 0; n < devicesModel.streams.length; n++)
    if (devicesModel.streams[n].device_id === deviceId && devicesModel.streams[n].enabled === true) return true
   return false
  }
  return false
 }
 function connectionState(deviceId, key) {
  return (((connectionsRuntime.statuses[deviceId] || {})[key]) || {}).state || ""
 }
 function connectionReady(deviceId) {
  var kind = connectionsRuntime.selected[deviceId] || ""
  return kind !== "" && connectionState(deviceId, kind) === "available"
 }
 function connectionLabel(key) {
  for (var i = 0; i < connectionsRuntime.types.length; i++) if (connectionsRuntime.types[i].key === key) return connectionsRuntime.types[i].label
  return ""
 }
 function canFly(deviceId) { return canEnterFpv(deviceId) && connectionReady(deviceId) }
 function flyHint(deviceId) {
  if (!canEnterFpv(deviceId)) return "Для камери ще не налаштовано відеопотік."
  if (!(connectionsRuntime.selected[deviceId] || "")) return "Спершу виберіть тип підключення."
  if (!connectionReady(deviceId)) return "Вибране підключення зараз недоступне."
  return "Відкрити відео й перейти до польоту."
 }
 function lastSeenText(seconds) {
  if (!seconds) return "ще не виходила на зв’язок"
  var age = Math.max(0, Date.now() / 1000 - seconds)
  if (age < 120) return "на зв’язку щойно"
  if (age < 3600) return Math.round(age / 60) + " хв тому"
  if (age < 86400) return Math.round(age / 3600) + " год тому"
  return Math.round(age / 86400) + " дн тому"
 }
 function fresh(field) {
  return telemetry.connected === true && (telemetry.freshness || {})[field] !== false &&
   telemetry[field] !== undefined && telemetry[field] !== null && telemetry[field] !== ""
 }

 // Readiness lines: only what is connected or set up. Unknown stays unknown.
 readonly property var checks: {
  var list = []
  var cam = root.focusCamera
  if (!cam) {
   list.push({label: "Камера", level: devicesModel.pendingCount ? "attention" : "unknown",
              detail: devicesModel.pendingCount ? "Камера проходить перевірку" : "Камеру ще не знайдено"})
   return list
  }
  list.push({label: "Камера", level: cam.health || "unknown", stateLabel: cam.healthLabel || "", detail: cam.name + " · " + root.lastSeenText(cam.lastObservedAt)})
  var video = root.canEnterFpv(cam.id)
  list.push({label: "Відео", level: video ? "ready" : "attention",
             detail: video ? "Відеопотік налаштовано, запуститься з польотом" : "Відеопотік камери ще не налаштовано"})
  var kind = connectionsRuntime.selected[cam.id] || ""
  var status = ((connectionsRuntime.statuses[cam.id] || {})[kind]) || {}
  if (kind === "") list.push({label: "Зв’язок", level: "attention", detail: "Виберіть, як з’єднатися з камерою"})
  else list.push({label: "Зв’язок",
                  level: status.state === "available" ? "ready" : (status.state === "unavailable" ? "problem" : (status.state === "checking" ? "attention" : "unknown")),
                  detail: root.connectionLabel(kind) + (status.label ? " · " + status.label : "")})
  if (telemetry.connected === true) {
   list.push({label: "Польотник", level: "ready",
              detail: root.fresh("batteryVoltage") ? "Дані надходять · АКБ " + Number(telemetry.batteryVoltage).toFixed(1).replace(".", ",") + " В" : "Дані надходять"})
   var fix = Number(telemetry.gpsFix)
   if (telemetry.gpsFix !== undefined && telemetry.gpsFix !== null)
    list.push({label: "GPS", level: fix >= 3 ? "ready" : "attention",
               detail: (fix >= 3 ? "3D" : (fix === 2 ? "2D" : "Немає фіксу")) + (telemetry.satellites !== undefined && telemetry.satellites !== null ? " · супутників: " + telemetry.satellites : "")})
  }
  if (root.controllerHealth !== "unknown" && root.controllerHealth !== "")
   list.push({label: "Пульт", level: root.controllerHealth, detail: root.controllerSummary})
  return list
 }
 readonly property string overall: {
  if (!root.focusCamera) return devicesModel.pendingCount ? "attention" : "unknown"
  var worst = "ready"
  for (var i = 0; i < checks.length; i++) {
   var s = theme.normalize(checks[i].level)
   if (s === "problem") return "problem"
   if (s === "attention") worst = "attention"
   else if (s === "unknown" && worst === "ready") worst = "unknown"
  }
  return worst
 }
 readonly property string overallTitle: !focusCamera && !devicesModel.pendingCount ? "Камери ще немає" : overall === "ready" ? "Усе готово" : (overall === "problem" ? "Є проблема" : (overall === "attention" ? "Потрібна увага" : "Ще перевіряю"))

 // The single "what to do now".
 readonly property var primary: {
  if (devicesModel.homeItems.length === 0)
   return {text: devicesModel.pendingCount ? "Відкрити камери" : "Знайти камеру", action: "find-camera", enabled: true}
  if (root.canFly(root.focusId)) return {text: "▶  Почати політ", action: "fly", enabled: true}
  var next = homeDashboard.nextAction
  if (next.available && next.action !== "show-video" && next.action !== "connect-camera" && next.action !== "find-camera")
   return {text: next.label, action: next.action, enabled: true}
  return {text: "▶  Почати політ", action: "fly", enabled: false}
 }
 function runPrimary() {
  if (primary.action === "fly") root.connectDevice(root.focusId)
  else if (primary.action === "find-camera") root.openDevices()
  else root.runNextAction(primary.action)
 }

 function activateMenuItem(action) {
  menuOpen = false
  if (action === "devices") openDevices()
  else if (action === "flight") { if (root.focusId !== "") openPreflightFor(root.focusId); else openDevices() }
  else if (action === "preflight") openPreflight()
  else if (action === "timeline") openTimeline()
  else if (action === "firmware") openFirmware()
  else if (action === "diagnostics") openDiagnostics()
  else if (action === "backup") openBackup()
  else if (action === "controller") openController()
  else if (action === "presets") openPresets()
  else if (action === "recording") openRecording()
  else if (action === "flights") openFlights()
  else if (action === "settings") openStationSettings()
  else if (action === "service") openService()
 }

 Rectangle { anchors.fill: parent; color: theme.bg }

 ColumnLayout {
  anchors.fill: parent
  anchors.margins: 20
  spacing: 16

  // Header: who we are, version (+update), look, menu.
  RowLayout {
   objectName: "homeHeader"
   Layout.fillWidth: true
   Layout.preferredHeight: 56
   spacing: 14
   // No system title bar: a smaller window is moved by dragging the header, a double click fills the screen.
   DragHandler { target: null; enabled: !root.windowMaximized; onActiveChanged: if (active && root.Window.window) root.Window.window.startSystemMove() }
   TapHandler { onDoubleTapped: root.maximizeToggleRequested() }
   Rectangle {
    Layout.preferredWidth: 44; Layout.preferredHeight: 44; radius: 10
    color: theme.accent
    Text { anchors.centerIn: parent; text: "FPV"; color: theme.onAccent; font.pixelSize: 13; font.bold: true }
   }
   ColumnLayout {
    spacing: 0
    Text { text: "ФПВ УХИЛЯНТ"; color: theme.text; font.pixelSize: 20; font.bold: true; font.letterSpacing: 1 }
    Text { text: "НАЗЕМНА СТАНЦІЯ  ·  v" + updater.currentVersion; color: theme.textDim; font.pixelSize: 12 }
   }
   // Update next to the version: a bright button, then the progress, then "restart?".
   Button {
    objectName: "homeUpdate"
    visible: updater.updateState === "available"
    text: "⬆  Оновити до " + updater.availableVersion
    font.pixelSize: 15; font.bold: true
    Layout.preferredHeight: theme.target
    onClicked: updateAsk.open()
    background: Rectangle { radius: theme.radius; color: parent.hovered ? Qt.lighter(theme.ok, 1.15) : theme.ok }
    contentItem: Text { text: parent.text; font: parent.font; color: theme.dark ? "#06200f" : "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    HoverHint { text: "Вийшла нова версія програми. Натисніть, щоб побачити зміни й оновити." }
   }
   RowLayout {
    objectName: "homeUpdateProgress"
    visible: updater.updateState === "download"
    spacing: 8
    Text { text: "Оновлення до " + updater.availableVersion + ": " + updater.progress + "%"; color: theme.text; font.pixelSize: 14; font.bold: true }
    ProgressBar { from: 0; to: 100; value: updater.progress; Layout.preferredWidth: 140 }
   }
   RowLayout {
    objectName: "homeUpdateReady"
    visible: updater.updateState === "ready" && !root.restartLater
    spacing: 8
    Text { text: "Оновлення " + updater.availableVersion + " готове. Перезапустити станцію?"; color: theme.text; font.pixelSize: 14; font.bold: true }
    Button {
     objectName: "homeUpdateRestart"
     text: "Так, перезапустити"; font.bold: true
     Layout.preferredHeight: theme.target
     onClicked: updater.install()
     background: Rectangle { radius: theme.radius; color: parent.hovered ? Qt.lighter(theme.ok, 1.15) : theme.ok }
     contentItem: Text { text: parent.text; font: parent.font; color: theme.dark ? "#06200f" : "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
     HoverHint { text: "Станція закриється, встановить нову версію і відкриється знову." }
    }
    Button { objectName: "homeUpdateLater"; text: "Пізніше"; flat: true; Layout.preferredHeight: theme.target; onClicked: root.restartLater = true }
   }
   RowLayout {
    objectName: "homeUpdateFailed"
    visible: updater.updateState === "error" && updater.availableVersion !== ""
    spacing: 8
    Text { text: "Оновлення не вдалося"; color: theme.bad; font.pixelSize: 14; font.bold: true }
    Button { text: "Спробувати ще"; Layout.preferredHeight: theme.target; onClicked: updater.download() }
    Button { text: "Деталі"; flat: true; Layout.preferredHeight: theme.target; onClicked: root.openUpdate() }
   }
   Item { Layout.fillWidth: true }
   Button {
    objectName: "homeThemeToggle"
    Layout.preferredWidth: theme.target; Layout.preferredHeight: theme.target
    text: theme.dark ? "☀" : "☾"
    font.pixelSize: 20
    Accessible.name: theme.dark ? "Світла тема" : "Темна тема"
    onClicked: if (typeof uiPreferences !== "undefined") uiPreferences.toggleTheme()
    HoverHint { text: theme.dark ? "Світла тема — для яскравого сонця." : "Темна тема." }
   }
   Button {
    objectName: "mainMenuToggle"
    Layout.preferredWidth: theme.target + 60
    Layout.preferredHeight: theme.target
    text: "☰  Меню"
    font.pixelSize: 15
    Accessible.name: root.menuOpen ? "Закрити меню" : "Відкрити меню"
    onClicked: root.menuOpen = !root.menuOpen
   }
  }

  RowLayout {
   Layout.fillWidth: true
   Layout.fillHeight: true
   spacing: 20

   // "Чи все готово?" — the answer, what works, what needs attention, and one action.
   Rectangle {
    objectName: "homeReadiness"
    Layout.preferredWidth: Math.min(500, Math.max(380, root.width * 0.34))
    Layout.fillHeight: true
    radius: 14
    color: theme.surface
    border.color: root.overall === "problem" ? theme.bad : theme.line
    ColumnLayout {
     anchors.fill: parent
     anchors.margins: 22
     spacing: 12
     Text { text: "Чи все готово?"; color: theme.textDim; font.pixelSize: 15; font.bold: true }
     RowLayout {
      objectName: "homeStatus"
      spacing: 12
      Layout.fillWidth: true
      Rectangle {
       Layout.preferredWidth: 46; Layout.preferredHeight: 46; radius: 23
       color: theme.stateTint(root.overall); border.color: theme.stateColor(root.overall); border.width: 2
       Text { anchors.centerIn: parent; text: theme.stateIcon(root.overall); color: theme.stateColor(root.overall); font.pixelSize: 22; font.bold: true }
      }
      Text { objectName: "homeOverallTitle"; text: root.overallTitle; color: theme.text; font.pixelSize: theme.display; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
     }
     Text {
      objectName: "homeSummary"
      text: root.overall === "ready" ? "Можна відкривати відео й летіти." : homeDashboard.summary
      color: theme.textDim; font.pixelSize: theme.body; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     ListView {
      id: checkList
      objectName: "homeChecks"
      Layout.fillWidth: true
      Layout.fillHeight: true
      Layout.topMargin: 4
      clip: true
      spacing: 8
      model: root.checks
      delegate: CheckRow {
       required property var modelData
       width: checkList.width
       label: modelData.label
       detail: modelData.detail || ""
       level: modelData.level
       stateLabel: modelData.stateLabel || ""
      }
     }
     PrimaryButton {
      objectName: "homeNextAction"
      Layout.fillWidth: true
      text: root.primary.text
      enabled: root.primary.enabled
      onClicked: root.runPrimary()
      HoverHint { text: "Рекомендована дія для поточного стану." }
     }
     Text {
      objectName: "homeNextActionWhy"
      visible: !root.primary.enabled && root.focusId !== ""
      text: root.flyHint(root.focusId)
      color: theme.warn; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
      horizontalAlignment: Text.AlignHCenter
     }
    }
   }

   // My cameras: pick one, choose its connection; manual settings behind ⚙.
   ColumnLayout {
    Layout.fillWidth: true
    Layout.fillHeight: true
    spacing: 12
    RowLayout {
     Layout.fillWidth: true
     Layout.preferredHeight: theme.target
     spacing: 8
     Text { text: "МОЇ КАМЕРИ"; color: theme.text; font.bold: true; font.pixelSize: 15; font.letterSpacing: 1 }
     Text { visible: devicesModel.homeItems.length > 0; text: devicesModel.homeItems.length; color: theme.textDim; font.pixelSize: 15; font.bold: true }
     Item { Layout.fillWidth: true }
     Button { objectName: "homeArchive"; visible: devicesModel.archivedItems.length > 0; flat: true; text: "Архів (" + devicesModel.archivedItems.length + ")"; font.pixelSize: 14; Layout.preferredHeight: theme.target; onClicked: archiveDialog.open() }
     Button { objectName: "homeAddCamera"; visible: devicesModel.homeItems.length > 0; flat: true; text: "＋ Камери"; font.pixelSize: 14; Layout.preferredHeight: theme.target; onClicked: root.openDevices() }
    }

    Item {
     visible: devicesModel.homeItems.length > 0
     Layout.fillWidth: true
     Layout.fillHeight: true
     GridView {
      id: list
      objectName: "homeCameraGrid"
      anchors.fill: parent
      anchors.rightMargin: -14
      clip: true
      model: devicesModel.homeItems
      readonly property int columns: Math.max(1, Math.floor(width / 360))
      cellWidth: Math.floor(width / columns)
      cellHeight: 236
      delegate: Item {
       id: cameraCell
       required property var modelData
       readonly property string cameraId: modelData.id
       readonly property string selectedKind: connectionsRuntime.selected[cameraId] || ""
       readonly property bool focused: root.focusId === cameraId
       // Only connections that are set up (or chosen) are shown; the rest wait behind "＋".
       property bool showAllConnections: false
       function connectionShown(key) {
        var state = root.connectionState(cameraId, key)
        return showAllConnections || selectedKind === key || state === "available" || state === "unavailable" || state === "checking"
       }
       readonly property int hiddenConnections: {
        var n = 0
        for (var i = 0; i < connectionsRuntime.types.length; i++) if (!connectionShown(connectionsRuntime.types[i].key)) n++
        return n
       }
       width: list.cellWidth
       height: list.cellHeight
       Rectangle {
        objectName: "cameraCard"
        anchors.fill: parent
        anchors.rightMargin: 14
        anchors.bottomMargin: 14
        radius: 12
        color: cardHover.hovered ? theme.surface2 : theme.surface
        border.color: cameraCell.focused ? theme.accent : theme.line
        border.width: cameraCell.focused ? 2 : 1
        HoverHandler { id: cardHover }
        TapHandler { onTapped: root.pickedId = cameraCell.cameraId }
        ColumnLayout {
         anchors.fill: parent
         anchors.margins: 14
         spacing: 8
         RowLayout {
          Layout.fillWidth: true
          spacing: 10
          ColumnLayout {
           Layout.fillWidth: true
           spacing: 4
           Text { text: modelData.name; color: theme.text; font.bold: true; font.pixelSize: 17; elide: Text.ElideRight; Layout.fillWidth: true }
           RowLayout {
            spacing: 8
            StatusChip { compact: true; level: modelData.health || "unknown"; label: modelData.healthLabel || "" }
            Text { text: root.lastSeenText(modelData.lastObservedAt); color: theme.textDim; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
           }
          }
          Button {
           objectName: "cameraSettings"
           text: "⚙"
           flat: true
           font.pixelSize: 18
           Layout.alignment: Qt.AlignTop
           Layout.preferredWidth: theme.target
           Layout.preferredHeight: theme.target
           onClicked: cameraSettings.show(cameraCell.modelData, "")
           HoverHint { text: "Налаштування камери." }
          }
         }
         GridLayout {
          columns: 2
          columnSpacing: 6
          rowSpacing: 6
          Layout.fillWidth: true
          Repeater {
           model: connectionsRuntime.types
           delegate: Button {
            id: chip
            required property var modelData
            readonly property var status: (connectionsRuntime.statuses[cameraCell.cameraId] || {})[modelData.key] || ({})
            readonly property bool chosen: cameraCell.selectedKind === modelData.key
            objectName: "connection-" + modelData.key
            visible: cameraCell.connectionShown(modelData.key)
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.preferredHeight: theme.target
            enabled: status.state !== "unsupported"
            onClicked: {
             root.pickedId = cameraCell.cameraId
             if (modelData.key === "static" && status.state === "unconfigured") {
              // The station finds the pilot's white address and opens the port itself.
              connectionsRuntime.bindThisNetwork(cameraCell.cameraId)
              connectionsRuntime.select(cameraCell.cameraId, "static")
             } else if (modelData.needsAddress && status.state === "unconfigured") cameraSettings.show(cameraCell.modelData, modelData.key)
             else connectionsRuntime.select(cameraCell.cameraId, modelData.key)
            }
            background: Rectangle {
             radius: 8
             color: chip.chosen ? theme.stateTint(chip.status.state === "available" ? "ready" : chip.status.state) : (chip.hovered ? theme.hover : theme.surface2)
             border.color: chip.chosen ? theme.accent : theme.line
             border.width: chip.chosen ? 2 : 1
            }
            contentItem: RowLayout {
             spacing: 7
             Text {
              text: chip.status.state === "available" ? "✓" : (chip.status.state === "unavailable" ? "✕" : (chip.status.state === "checking" ? "…" : "○"))
              color: chip.status.state === "available" ? theme.ok : (chip.status.state === "unavailable" ? theme.bad : (chip.status.state === "checking" ? theme.warn : theme.unknown))
              font.pixelSize: 13; font.bold: true
             }
             ColumnLayout {
              spacing: 0
              Layout.fillWidth: true
              Text { text: chip.modelData.label; color: chip.enabled ? theme.text : theme.textFaint; font.pixelSize: 12; font.bold: chip.chosen; elide: Text.ElideRight; Layout.fillWidth: true }
              Text { text: chip.status.label || ""; color: theme.textDim; font.pixelSize: 11; elide: Text.ElideRight; Layout.fillWidth: true }
             }
            }
           }
          }
          Button {
           objectName: "connectionMore"
           visible: cameraCell.hiddenConnections > 0 || cameraCell.showAllConnections
           Layout.fillWidth: true
           Layout.preferredWidth: 1
           Layout.preferredHeight: theme.target
           flat: true
           text: cameraCell.showAllConnections ? "Сховати зайві" : "＋ Інші з’єднання"
           font.pixelSize: 12
           onClicked: cameraCell.showAllConnections = !cameraCell.showAllConnections
           HoverHint { text: "Інші способи зв’язку: показати, щоб налаштувати або вибрати." }
          }
         }
         Item { Layout.fillHeight: true }
         RowLayout {
          Layout.fillWidth: true
          spacing: 8
          Button {
           objectName: "homePreflight"
           text: "✓ Перевірка"
           flat: true
           font.pixelSize: 13
           Layout.preferredHeight: theme.target
           onClicked: root.openPreflightFor(modelData.id)
          }
          Item { Layout.fillWidth: true }
          Button {
           objectName: "cameraFly"
           text: "▶  Летіти"
           enabled: root.canEnterFpv(modelData.id) && root.connectionReady(cameraCell.cameraId)
           font.pixelSize: 14
           font.bold: true
           Layout.preferredWidth: 140
           Layout.preferredHeight: theme.target
           onClicked: root.connectDevice(modelData.id)
           // Quiet on purpose: the one bright button of the screen is in the readiness block.
           contentItem: Text { text: parent.text; font: parent.font; color: parent.enabled ? theme.accent : theme.textFaint; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
           background: Rectangle { radius: 8; color: parent.enabled && parent.hovered ? theme.hover : "transparent"; border.color: parent.enabled ? theme.accent : theme.line }
           HoverHint { text: root.flyHint(cameraCell.cameraId) }
          }
         }
        }
       }
      }
     }
    }

    // No cameras yet: what is needed. The primary action ("Знайти камеру") is in the readiness block.
    Item {
     visible: devicesModel.homeItems.length === 0
     Layout.fillWidth: true
     Layout.fillHeight: true
     Rectangle {
      objectName: "homeEmptyCard"
      anchors.centerIn: parent
      width: Math.min(parent.width, 620)
      height: emptyColumn.implicitHeight + 56
      radius: 14
      color: theme.surface
      border.color: theme.line
      ColumnLayout {
       id: emptyColumn
       anchors.fill: parent
       anchors.margins: 28
       spacing: 12
       Text { Layout.alignment: Qt.AlignHCenter; text: "◉"; color: theme.textFaint; font.pixelSize: 40 }
       Text {
        Layout.alignment: Qt.AlignHCenter
        text: devicesModel.pendingCount ? "Камера проходить перевірку" : (devicesModel.archivedItems.length ? "Усі камери в архіві" : "Камер ще не додано")
        color: theme.text; font.pixelSize: 21; font.bold: true
       }
       Text {
        Layout.fillWidth: true
        text: devicesModel.pendingCount
         ? "На головний екран камера потрапить після підтвердження прошивки та відео."
         : "Увімкніть камеру в тій самій мережі, що й цей комп’ютер. Станція знайде її сама — натисніть «Знайти камеру»."
        color: theme.textDim; font.pixelSize: 15; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
       }
      }
     }
    }
   }
  }
 }

 Rectangle {
  anchors.fill: parent
  visible: root.menuOpen
  color: theme.scrim
  z: 10
  MouseArea { anchors.fill: parent; onClicked: root.menuOpen = false }
 }

 Rectangle {
  id: drawer
  objectName: "mainMenuDrawer"
  z: 11
  visible: root.menuOpen
  anchors.top: parent.top
  anchors.right: parent.right
  anchors.topMargin: 84
  anchors.rightMargin: 20
  width: Math.min(380, root.width - 40)
  height: Math.min(drawerContent.implicitHeight + 28, root.height - 104)
  radius: 14
  color: theme.surface
  border.color: theme.lineStrong
  clip: true

  Flickable {
   id: drawerScroll
   anchors.fill: parent
   anchors.margins: 14
   contentHeight: drawerContent.implicitHeight
   clip: true
   boundsBehavior: Flickable.StopAtBounds
   ScrollBar.vertical: ScrollBar { policy: drawerScroll.contentHeight > drawerScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }

   ColumnLayout {
    id: drawerContent
    width: drawerScroll.width
    spacing: 6
    // Title and quick window buttons: pictures only, the name shows under the mouse.
    RowLayout {
     objectName: "menuWindowButtons"
     Layout.fillWidth: true; Layout.bottomMargin: 2; spacing: 6
     Text { text: "МЕНЮ"; color: theme.textDim; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1; Layout.fillWidth: true }
     Repeater {
      model: [
       {name: "menuMinimize", icon: "minimize", hint: "Згорнути вікно", show: true},
       {name: "menuMaximize", icon: root.windowMaximized ? "restore" : "maximize", hint: root.windowMaximized ? "Зменшити вікно" : "Розгорнути на весь екран", show: true},
       {name: "menuScreen", icon: "display", hint: "Перемістити на інший дисплей", show: root.screenCount > 1},
       {name: "menuQuit", icon: "power", hint: "Вийти з програми", show: true}
      ]
      delegate: Button {
       required property var modelData
       objectName: modelData.name
       visible: modelData.show
       Layout.preferredWidth: 40; Layout.preferredHeight: 40
       flat: true
       Accessible.name: modelData.hint
       ToolTip.visible: hovered; ToolTip.delay: 500; ToolTip.text: modelData.hint
       onClicked: {
        root.menuOpen = false
        if (modelData.icon === "minimize") root.minimizeRequested()
        else if (modelData.icon === "display") root.moveToScreenRequested()
        else if (modelData.icon === "power") root.quitRequested()
        else root.maximizeToggleRequested()
       }
       background: Rectangle {
        radius: 9
        color: parent.down ? theme.pressed : (parent.hovered ? (modelData.icon === "power" ? theme.badTint : theme.hover) : theme.surface2)
        border.color: modelData.icon === "power" ? theme.bad : theme.line
       }
       contentItem: Item {
        SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: modelData.icon; color: modelData.icon === "power" ? theme.bad : theme.text }
       }
      }
     }
    }
    Repeater {
     model: root.menuItems
     delegate: Button {
      required property var modelData
      objectName: "menu-" + modelData.action
      Layout.fillWidth: true
      Layout.preferredHeight: 62
      flat: true
      onClicked: root.activateMenuItem(modelData.action)
      background: Rectangle { radius: 10; color: parent.down ? theme.pressed : (parent.hovered ? theme.hover : "transparent") }
      contentItem: RowLayout {
       spacing: 14
       Rectangle {
        Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: 9
        color: theme.surface2
        border.color: theme.line
        Text { anchors.centerIn: parent; text: modelData.glyph; color: theme.text; font.pixelSize: 17; font.bold: true }
       }
       ColumnLayout {
        Layout.fillWidth: true
        spacing: 1
        Text { text: modelData.label; color: theme.text; font.pixelSize: 16; font.bold: true }
        Text { text: modelData.detail; color: theme.textDim; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
       }
       Text { text: "›"; color: theme.textDim; font.pixelSize: 22 }
      }
     }
    }
   }
  }
 }

 ArchiveDialog { id: archiveDialog }

 CameraSettingsDialog {
  id: cameraSettings
  onOpenFirmware: function(deviceId) { root.openFirmwareFor(deviceId) }
 }

 Component.onCompleted: updater.check()
 // Look for a new version every 30 minutes, so the button appears without restarting the station.
 Timer {
  interval: 30 * 60 * 1000; repeat: true; running: true
  onTriggered: if (!updater.busy && (updater.updateState === "current" || updater.updateState === "idle")) updater.check()
 }
 // "Do you want to update?" with what changes; "Yes" downloads and the header shows the progress.
 Popup {
  id: updateAsk
  objectName: "updateAsk"
  parent: Overlay.overlay
  anchors.centerIn: parent
  modal: true; padding: 22
  width: Math.min(600, root.width - 40)
  background: Rectangle { color: theme.surface; radius: 14; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 12
   Text { text: "Бажаєте оновити станцію до " + updater.availableVersion + "?"; color: theme.text; font.pixelSize: 22; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
   Text { text: "Зараз: " + updater.currentVersion + ". Оновлення завантажиться у фоні; коли буде готове, станція запитає, чи перезапуститися."; color: theme.textDim; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
   Text { text: "Що нового"; color: theme.text; font.bold: true; font.pixelSize: 15; Layout.topMargin: 4 }
   Repeater {
    model: updater.releaseNotes
    delegate: Text { required property var modelData; text: "•  " + modelData; color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
   }
   RowLayout {
    Layout.fillWidth: true; Layout.topMargin: 8; spacing: 10
    Item { Layout.fillWidth: true }
    Button { objectName: "updateAskNo"; text: "Ні"; Layout.preferredHeight: theme.target; onClicked: updateAsk.close() }
    Button {
     objectName: "updateAskYes"
     text: "Так, оновити"; font.bold: true
     Layout.preferredHeight: theme.target
     onClicked: { updateAsk.close(); updater.download() }
     background: Rectangle { radius: theme.radius; color: parent.hovered ? theme.accentHover : theme.accent }
     contentItem: Text { text: parent.text; font: parent.font; color: theme.onAccent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
  }
 }
}
