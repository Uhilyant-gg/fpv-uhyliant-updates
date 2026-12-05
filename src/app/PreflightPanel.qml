import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal openDiagnostics()
 signal openOsdSettings()
 signal openFirmwareFor(string deviceId)
 // The active camera's firmware against what this station was checked with (owner, 2.0.45 tests: an
 // out-of-date camera does not fly; one button updates it).
 readonly property bool firmwareKnown: typeof firmwareAcquisition !== "undefined" && firmwareAcquisition !== null
   && typeof devicesModel !== "undefined" && devicesModel !== null
 readonly property var firmwareRow: {
  if (!firmwareKnown) return ({})
  var rows = (devicesModel.items, firmwareAcquisition.status, firmwareAcquisition.deviceRows())
  for (var i = 0; i < rows.length; i++) if (rows[i].id === devicesModel.activeId) return rows[i]
  return ({})
 }
 readonly property bool cameraOutdated: firmwareRow.state === "required"
 property string cameraName: ""
 property var video: ({})
 property var telemetry: ({})
 property var network: ({})
 property var navigation: ({})
 property var nextAction: ({})
 property bool osdEnabled: true
 property string controllerHealth: "unknown"
 property string controllerDetail: ""
 property color foreground: theme.text
 property color secondary: theme.textDim
 property color line: theme.line
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad

 function stateLabel(state) {
  var labels = {
   "ready": "Працює",
   "playing": "Працює",
   "connected": "Підключено",
   "degraded": "Погіршено",
   "stale": "Дані застаріли",
   "error": "Є проблема",
   "unavailable": "Немає даних",
   "not-integrated": "Не інтегровано",
   "attention": "Потрібна дія",
   "disconnected": "Немає зв’язку"
  }
  return labels[state] || "Не перевірено"
 }
 function stateColor(state) {
  if (state === "ready" || state === "playing" || state === "connected") return green
  if (state === "error" || state === "disconnected") return red
  return amber
 }
 function gpsAge() {
  if (telemetry.ages && telemetry.ages.gps !== undefined) return Number(telemetry.ages.gps)
  if (telemetry.ages && telemetry.ages.gpsFix !== undefined) return Number(telemetry.ages.gpsFix)
  return null
 }
 function gpsState() {
  if (telemetry.connected !== true) return "unavailable"
  if (telemetry.provider === "CRSF") return "degraded"
  if (telemetry.gpsFix === null || telemetry.gpsFix === undefined) return "unavailable"
  if (Number(telemetry.gpsFix) <= 1) return "degraded"
  var age = gpsAge()
  if (age === null || !isFinite(age)) return "degraded"
  return age <= 3 ? "ready" : "stale"
 }
 function gpsDetail() {
  if (telemetry.connected !== true) return "Телеметрія не підтверджена"
  if (telemetry.provider === "CRSF") return "Координати не надходять у цьому потоці"
  if (telemetry.gpsFix === null || telemetry.gpsFix === undefined) return "GPS-фікс відсутній"
  var fix = Number(telemetry.gpsFix)
  if (!isFinite(fix) || fix <= 1) return "GPS-фікс відсутній"
  var age = gpsAge()
  var fixLabel = fix === 2 ? "2D" : "3D"
  var satellites = telemetry.satellites === null || telemetry.satellites === undefined ? "" : " · супутників: " + telemetry.satellites
  return age === null || !isFinite(age)
   ? fixLabel + satellites + " · свіжість не підтверджена"
   : fixLabel + satellites + " · оновлено " + age.toFixed(1) + " с тому"
 }

 // The selected link of the camera, as the camera card shows it (given by the main window).
 property string linkKind: ""
 property string linkLabel: ""
 property var linkStatus: ({})

 // Only what is useful before take-off; a flight controller that is not connected is one calm line.
 property var checks: {
  var list = [
   {label: "Камера", state: cameraName ? "ready" : "unavailable", detail: cameraName || "Не вибрано"},
   {label: "Відео", state: video.state || "unavailable", detail: video.streamId ? stateLabel(video.state) : "Потік не запущено"},
   // A camera pushing to a static IP is not pinged: its video arriving is the answer.
   linkKind === "static" && video.state === "playing"
    ? {label: "Зв’язок", state: "ready", detail: linkLabel + " · камера надсилає відео"}
    : {label: "Зв’язок", state: linkStatus.state === "available" ? "ready" : (linkKind === "" ? "unavailable" : (linkStatus.state === "unavailable" ? "error" : "degraded")),
       detail: linkKind === "" ? "Тип з’єднання не вибрано" : linkLabel + (linkStatus.label ? " · " + linkStatus.label : "")}
  ]
  if (cameraOutdated) list.splice(1, 0, {label: "Прошивка камери", state: "error", detail: firmwareRow.text})
  if (telemetry.connected === true) {
   list.push({label: "Польотник", state: "connected", detail: telemetry.provider || ""})
   list.push({label: "GPS", state: gpsState(), detail: gpsDetail()})
  } else {
   list.push({label: "Польотник", state: "unavailable", detail: "Дані польотника не надходять"})
  }
  list.push({label: "Пульт", state: controllerHealth === "ready" ? "ready" : (controllerHealth === "problem" ? "error" : (controllerHealth === "attention" ? "attention" : "unavailable")), detail: controllerDetail || "Не перевірено"})
  if (navigation.state === "ready" || navigation.state === "degraded")
   list.push({label: "Зовнішня навігація", state: navigation.state, detail: navigation.source || ""})
  return list
 }

 readonly property bool hasLinkTest: typeof linkTest !== "undefined" && linkTest !== null
 readonly property string verdictLevel: !hasLinkTest || linkTest.running ? "" : (linkTest.result.level || "")
 readonly property string verdictWord: verdictLevel === "ok" ? "Зв’язок добрий" : (verdictLevel === "warning" ? "Є ризик" : (verdictLevel === "bad" ? "Зв’язок поганий" : ""))
 // One recommended action: test the link first, then fix it or go fly.
 readonly property var recommended: {
  if (cameraOutdated) return {text: "⬆  Оновити зараз", action: "camera-update"}
  if (!hasLinkTest) return {text: "Закрити", action: "close"}
  if (linkTest.running) return {text: "Зупинити тест", action: "stop"}
  if (verdictLevel === "bad") return {text: "Діагностика мережі", action: "diagnostics"}
  if (verdictLevel === "ok" || verdictLevel === "warning") return {text: "Готово, до польоту", action: "close"}
  return {text: "Перевірити зв’язок (20 с)", action: "test"}
 }
 function runRecommended() {
  if (recommended.action === "test") linkTest.start()
  else if (recommended.action === "stop") linkTest.stop()
  else if (recommended.action === "diagnostics") root.openDiagnostics()
  else if (recommended.action === "camera-update") root.openFirmwareFor(devicesModel.activeId)
  else root.closeRequested()
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   ColumnLayout {
    spacing: 2
    Layout.fillWidth: true
    Text { text: "Передпольотна перевірка"; color: theme.text; font.pixelSize: theme.title; font.bold: true }
    Text { text: root.cameraName || "Камеру не вибрано"; color: theme.textDim; font.pixelSize: 14 }
   }
   Item { Layout.fillWidth: true }
   Button { text: "Закрити"; flat: true; Layout.preferredHeight: theme.target; onClicked: root.closeRequested() }
  }
  // What the silent check at «Почати політ» found (owner, 2026-12-05: this window opens only on a problem).
  Rectangle {
   id: problemsBox
   objectName: "preflightProblems"
   readonly property var problems: typeof preflightCheck !== "undefined" && preflightCheck !== null ? preflightCheck.problems : []
   visible: problems.length > 0
   Layout.fillWidth: true
   implicitHeight: problemsColumn.implicitHeight + 24
   radius: theme.radius
   color: theme.stateTint("bad")
   border.color: root.red
   ColumnLayout {
    id: problemsColumn
    anchors.fill: parent
    anchors.margins: 12
    spacing: 4
    Text { text: "Станція знайшла проблему перед польотом"; color: root.red; font.pixelSize: 16; font.bold: true }
    Repeater {
     model: problemsBox.problems
     Text { required property var modelData; text: "• " + modelData.label + ": " + modelData.text; color: theme.text; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
    }
   }
  }
  Rectangle {
   objectName: "linkTestBox"
   Layout.fillWidth: true
   implicitHeight: linkTestColumn.implicitHeight + 28
   radius: theme.radius
   color: root.verdictLevel === "" ? theme.surface2 : theme.stateTint(root.verdictLevel)
   border.color: root.verdictLevel === "" ? theme.line : theme.stateColor(root.verdictLevel)
   ColumnLayout {
    id: linkTestColumn
    anchors.fill: parent
    anchors.margins: 14
    spacing: 6
    RowLayout {
     Layout.fillWidth: true
     spacing: 12
     Rectangle {
      visible: root.verdictLevel !== ""
      Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: 18
      color: theme.surface; border.color: theme.stateColor(root.verdictLevel); border.width: 2
      Text { anchors.centerIn: parent; text: theme.stateIcon(root.verdictLevel); color: theme.stateColor(root.verdictLevel); font.pixelSize: 17; font.bold: true }
     }
     ColumnLayout {
      spacing: 1
      Layout.fillWidth: true
      Text {
       objectName: "linkTestVerdict"
       visible: text !== ""
       text: root.verdictWord
       color: theme.stateColor(root.verdictLevel)
       font.pixelSize: 20; font.bold: true
      }
      Text {
       objectName: "linkTestTitle"
       text: !root.hasLinkTest ? "Тест зв’язку (20 с)" : (linkTest.running ? "Тест зв’язку: ще " + linkTest.secondsLeft + " с" : (linkTest.result.title || "Тест зв’язку (20 с): станція 20 секунд слухає відео й зв’язок"))
       color: root.verdictLevel === "" ? theme.text : theme.textDim
       font.pixelSize: root.verdictLevel === "" ? 16 : 14; font.bold: root.verdictLevel === ""
       wrapMode: Text.Wrap; Layout.fillWidth: true
      }
     }
     Button {
      objectName: "linkTestStart"
      flat: true
      visible: root.hasLinkTest && root.verdictLevel !== "" && !linkTest.running
      Layout.preferredHeight: theme.target
      text: "Повторити"
      enabled: root.cameraName !== ""
      onClicked: linkTest.running ? linkTest.stop() : linkTest.start()
     }
    }
    ProgressBar { visible: root.hasLinkTest && linkTest.running; value: root.hasLinkTest ? linkTest.progress : 0; Layout.fillWidth: true }
    Repeater {
     model: !root.hasLinkTest || linkTest.running ? [] : (linkTest.result.lines || [])
     delegate: Text { required property string modelData; text: "• " + modelData; color: theme.textDim; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
    }
   }
  }
  ListView {
   id: checkList
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   spacing: 8
   model: root.checks
   delegate: CheckRow {
    required property var modelData
    width: checkList.width
    label: modelData.label
    detail: modelData.detail
    level: modelData.state
    stateLabel: root.stateLabel(modelData.state)
   }
  }
  Text {
   text: "Тут лише те, що станція бачить сама; рішення про політ — за пілотом."
   color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  RowLayout {
   Layout.fillWidth: true
   spacing: 10
   Button { objectName: "preflightDiagnostics"; visible: root.recommended.action !== "diagnostics"; flat: true; text: "Діагностика мережі"; Layout.preferredHeight: theme.target; onClicked: root.openDiagnostics() }
   Item { Layout.fillWidth: true }
   PrimaryButton { objectName: "preflightRecommended"; big: false; text: root.recommended.text; enabled: root.recommended.action !== "test" || root.cameraName !== ""; onClicked: root.runRecommended() }
  }
 }
}
