import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Connection / Starlink: the dish, the internet route, video, telemetry and control are shown
// separately — a working dish does not prove that video or control work. The address is technical
// and waits behind "Деталі".
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad

 readonly property string deviceId: devicesModel.activeId
 readonly property var link: (connectionsRuntime.statuses[deviceId] || {}).starlink || ({})
 readonly property var facts: connectionsRuntime.cameraFacts[deviceId] || ({})
 readonly property string address: deviceId !== "" ? connectionsRuntime.addressFor(deviceId, "starlink") : ""

 readonly property var telemetry: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? (telemetryRuntime.telemetry || ({})) : ({})
 readonly property string controlHealth: typeof controllerRuntime !== "undefined" && controllerRuntime ? (controllerRuntime.health || "unknown") : "unknown"
 property bool detailsOpen: false
 // The dish's own path back to the network, from what it reports (never guessed).
 readonly property var path: ["Перезапуск або немає відповіді", "Завантажується", "Шукає супутник", "На зв’язку"]
 readonly property int pathStep: {
  if (!starlinkDish.available) return 0
  var t = starlinkDish.status.stateText
  return t === "завантажується" ? 1 : (t === "шукає супутник" ? 2 : (t === "на зв’язку" ? 3 : -1))
 }
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 readonly property var rows: [
  {label: "Антена Starlink", level: !starlinkDish.available ? "unknown" : (pathStep === 3 ? ((starlinkDish.status.alerts || []).length > 0 || starlinkDish.status.currentlyObstructed ? "attention" : "ready") : "attention"),
   detail: starlinkDish.available ? starlinkDish.status.stateText : (starlinkDish.reason || "дані ще не отримано")},
  {label: "Маршрут інтернету", level: link.state === "available" ? "ready" : (link.state === "unavailable" ? "problem" : (link.state === "checking" ? "attention" : "unknown")),
   detail: link.state === "available" ? "Станція бачить камеру · затримка " + link.label : (link.state === "unconfigured" ? "Адресу камери ще не отримано" : (link.state === "unavailable" ? "Камера не відповідає · відновлюю" : "Перевіряю"))},
  {label: "Відео", level: linkMonitor.lost ? "problem" : (linkMonitor.fps > 0 ? "ready" : "unknown"),
   detail: linkMonitor.lost ? "Відео немає " + linkMonitor.lostSeconds + " с" : (linkMonitor.fps > 0 ? linkMonitor.fps + " кадрів/с" : "Немає даних")},
  {label: "Телеметрія", level: telemetry.connected === true ? "ready" : (telemetry.connected === false && fcSeen ? "problem" : "unknown"),
   detail: telemetry.connected === true ? "Дані польотника надходять" : (fcSeen ? "Дані польотника не надходять" : "Польотник не підключено")},
  {label: "Керування", level: controlHealth === "ready" ? "ready" : (controlHealth === "problem" ? "problem" : (controlHealth === "attention" ? "attention" : "unknown")),
   detail: typeof controllerRuntime !== "undefined" && controllerRuntime && controllerRuntime.summary ? controllerRuntime.summary : "Немає даних"}
 ]

 ScrollView {
  id: scroll
  anchors.fill: parent
  contentWidth: availableWidth
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
 ColumnLayout {
  width: scroll.availableWidth
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   Text { text: "Зв’язок і Starlink"; color: theme.text; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "closeStarlink"; flat: true; text: "Закрити"; Layout.preferredHeight: theme.target; onClicked: root.closeRequested() }
  }
  RowLayout {
   spacing: 10
   Text { text: theme.stateIcon(root.rows[1].level); color: theme.stateColor(root.rows[1].level); font.pixelSize: 20; font.bold: true }
   Text {
    objectName: "starlinkState"
    text: root.link.state === "available" ? "Зв’язок є · затримка " + root.link.label
        : (root.link.state === "unconfigured" ? "Адресу камери в Starlink ще не отримано"
        : (root.link.state === "unavailable" ? "Зв’язку немає · відновлюю автоматично" : "Перевіряю…"))
    color: theme.text; font.pixelSize: 18; font.bold: true
   }
  }

  // Five separate answers.
  GridLayout {
   Layout.fillWidth: true
   columns: root.width > 760 ? 2 : 1
   columnSpacing: 8
   rowSpacing: 8
   Repeater {
    model: root.rows
    delegate: CheckRow {
     required property var modelData
     objectName: "starlinkRow"
     Layout.fillWidth: true
     label: modelData.label
     detail: modelData.detail
     level: modelData.level
    }
   }
  }

  // The dish's way back: shown step by step, as the dish reports it.
  Rectangle {
   objectName: "starlinkPath"
   // Only once the dish has answered at least once: before that there is no path to show.
   visible: starlinkDish.available || Object.keys(starlinkDish.status || {}).length > 0
   Layout.fillWidth: true
   implicitHeight: pathRow.implicitHeight + 24
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   Flow {
    id: pathRow
    anchors.fill: parent
    anchors.margins: 12
    spacing: 8
    Repeater {
     model: root.path
     delegate: Row {
      required property string modelData
      required property int index
      spacing: 6
      Rectangle {
       width: 24; height: 24; radius: 12
       color: index < root.pathStep ? theme.okTint : (index === root.pathStep ? (index === 3 ? theme.okTint : theme.warnTint) : theme.surface)
       border.color: index < root.pathStep || (index === 3 && root.pathStep === 3) ? theme.ok : (index === root.pathStep ? theme.warn : theme.line)
       Text { anchors.centerIn: parent; text: index < root.pathStep || (index === 3 && root.pathStep === 3) ? "✓" : (index === root.pathStep ? "…" : String(index + 1)); color: theme.text; font.pixelSize: 11; font.bold: true }
      }
      Text { anchors.verticalCenter: parent.verticalCenter; text: modelData; color: index === root.pathStep ? theme.text : theme.textDim; font.pixelSize: 13; font.bold: index === root.pathStep }
      Text { anchors.verticalCenter: parent.verticalCenter; visible: index < 3; text: "→"; color: theme.textFaint; font.pixelSize: 14 }
     }
    }
   }
  }

  Rectangle {
   objectName: "starlinkDishSection"
   Layout.fillWidth: true
   implicitHeight: dishColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: dishColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 4
    Text { text: "Антена на дроні"; color: theme.textDim; font.pixelSize: 12 }
    Text {
     objectName: "starlinkDishState"
     text: starlinkDish.available ? starlinkDish.status.stateText + " · затримка до мережі Starlink " + starlinkDish.status.latencyMs + " мс · втрати " + String(starlinkDish.status.dropPct).replace(".", ",") + "%" : (starlinkDish.reason || "дані ще не отримано")
     color: theme.text; font.pixelSize: 15; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     visible: starlinkDish.available
     text: "небо закрите на " + String(starlinkDish.status.obstructedPct).replace(".", ",") + "%" + (starlinkDish.status.currentlyObstructed ? " · ЗАРАЗ перешкода" : "") + " · ↓ " + String(starlinkDish.status.downMbps).replace(".", ",") + " Мбіт/с · ↑ " + String(starlinkDish.status.upMbps).replace(".", ",") + " Мбіт/с"
     color: starlinkDish.status.currentlyObstructed ? theme.warn : theme.textDim; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     objectName: "starlinkDishAlerts"
     visible: starlinkDish.available && (starlinkDish.status.alerts || []).length > 0
     text: "Увага: " + (starlinkDish.status.alerts || []).join(", ")
     color: theme.bad; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     objectName: "starlinkLastOutage"
     visible: starlinkDish.lastOutageCause !== ""
     text: "Останній обрив: " + starlinkDish.lastOutageCause
     color: theme.textDim; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }

  ColumnLayout {
   spacing: 4
   Layout.fillWidth: true
   Text { text: "Відео за останню хвилину (кадрів щосекунди)"; color: theme.textDim; font.pixelSize: 12 }
   LinkGraph { Layout.fillWidth: true; Layout.preferredHeight: 44; values: linkMonitor.history }
  }

  RowLayout {
   Layout.fillWidth: true
   Layout.topMargin: 6
   spacing: 10
   Button { objectName: "starlinkDetailsToggle"; flat: true; text: root.detailsOpen ? "Деталі ▾" : "Деталі ▸"; Layout.preferredHeight: theme.target; onClicked: root.detailsOpen = !root.detailsOpen }
   Text {
    objectName: "starlinkAddress"
    visible: root.detailsOpen
    text: (root.address || "не вказана") + (root.facts.starlinkFromCamera ? " — зчитано з камери" : "")
    color: theme.textDim; font.pixelSize: 13; font.family: theme.mono
    Layout.fillWidth: true; elide: Text.ElideMiddle
   }
   Item { visible: !root.detailsOpen; Layout.fillWidth: true }
   PrimaryButton { objectName: "starlinkCheckNow"; big: false; text: "Перевірити зараз"; onClicked: { connectionsRuntime.refresh(); starlinkDish.poll() } }
  }
 }
}
}
