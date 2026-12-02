import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Starlink: only the dish on the drone (owner decision) — its state, its way back to the network,
// sky and speed, alerts, the last outage. Its address is technical and waits behind "Деталі".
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
 onVisibleChanged: if (visible && typeof starlinkDish.refreshSkyMap === "function") starlinkDish.refreshSkyMap()
 // What the dish reports, as «назва — значення»; «—» when the dish does not say (never guessed).
 readonly property var st: starlinkDish.available ? (starlinkDish.status || ({})) : ({})
 readonly property var pos: starlinkDish.position || ({})
 function num(v, digits) { return v === undefined || v === null || !isFinite(Number(v)) ? "—" : Number(v).toFixed(digits || 0).replace(".", ",") }
 readonly property var facts2: [
  {group: "Зв’язок", items: [
   ["Сигнал", st.snrAboveNoise === undefined ? "—" : (st.snrPersistentlyLow ? "довго слабкий" : (st.snrAboveNoise ? "добрий" : "слабкий"))],
   ["Затримка", st.latencyMs === undefined ? "—" : st.latencyMs + " мс"],
   ["↓ Від супутника", st.downMbps === undefined ? "—" : num(st.downMbps, 1) + " Мбіт/с"],
   ["↑ До супутника", st.upMbps === undefined ? "—" : num(st.upMbps, 1) + " Мбіт/с"],
   ["Втрати", st.dropPct === undefined ? "—" : num(st.dropPct, 1) + "%"],
   ["Небо закрите", st.obstructedPct === undefined ? "—" : num(st.obstructedPct, 1) + "%"]]},
  {group: "GPS антени", items: [
   ["GPS", st.gpsValid === undefined || st.gpsValid === null ? "—" : (st.gpsValid ? "є" : "немає")],
   ["Супутники GPS", st.gpsSats === undefined || st.gpsSats === null ? "—" : String(st.gpsSats)],
   ["Координати", pos.lat === undefined ? "—" : Number(pos.lat).toFixed(5) + ", " + Number(pos.lon).toFixed(5)],
   ["Точність", pos.sigmaM === undefined ? "—" : "±" + num(pos.sigmaM) + " м"],
   ["Висота", pos.alt === undefined || pos.alt === null ? "—" : num(pos.alt) + " м"]]},
  {group: "Куди дивиться антена", items: [
   ["Азимут", st.azimuthDeg === undefined || st.azimuthDeg === null ? "—" : num(st.azimuthDeg) + "°"],
   ["Кут над горизонтом", st.elevationDeg === undefined || st.elevationDeg === null ? "—" : num(st.elevationDeg) + "°"]]},
  {group: "Оновлення", items: [
   ["Стан", st.softwareUpdateText || "—"],
   ["Прогрес", st.softwareUpdateState === 2 || st.softwareUpdateState === 3 || st.softwareUpdateState === 4 ? num(st.softwareUpdateProgress) + "%" : "—"],
   ["Перезавантаження", st.updateRequiresReboot === undefined ? "—" : (st.updateRequiresReboot ? "потрібне" : "не потрібне")],
   ["Версія ПЗ", st.software || "—"]]}
 ]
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
   Text { text: "Starlink"; color: theme.text; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "closeStarlink"; flat: true; text: "Закрити"; Layout.preferredHeight: theme.target; onClicked: root.closeRequested() }
  }
  // Only the dish (owner decision): the link, video and control are in «Зв’язок» on the flight bar.
  RowLayout {
   spacing: 10
   Text { text: theme.stateIcon(root.rows[0].level); color: theme.stateColor(root.rows[0].level); font.pixelSize: 20; font.bold: true }
   Text { objectName: "starlinkState"; text: "Антена: " + root.rows[0].detail; color: theme.text; font.pixelSize: 18; font.bold: true }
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

  // Everything else the dish reports (owner, 2026-12-02: as much as other Starlink programs show).
  Rectangle {
   objectName: "starlinkFacts"
   visible: starlinkDish.available
   Layout.fillWidth: true
   implicitHeight: factsColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: factsColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 4
    Repeater {
     model: root.facts2
     ColumnLayout {
      required property var modelData
      Layout.fillWidth: true
      spacing: 2
      Text { text: modelData.group; color: theme.textDim; font.pixelSize: 12; font.bold: true; Layout.topMargin: 4 }
      GridLayout {
       Layout.fillWidth: true
       columns: 2
       columnSpacing: 12; rowSpacing: 2
       Repeater {
        model: modelData.items
        RowLayout {
         required property var modelData
         Layout.fillWidth: true
         Layout.preferredWidth: 1
         Text { text: modelData[0]; color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
         Text { text: modelData[1]; color: theme.text; font.pixelSize: 13; font.bold: true; font.features: {"tnum": 1} }
        }
       }
      }
     }
    }
   }
  }

  // The sky map from the dish itself: where it hears the satellites and where something blocks them.
  Rectangle {
   objectName: "starlinkSkyMap"
   readonly property var sky: starlinkDish.skyMap || ({})
   visible: starlinkDish.available && (sky.rows || 0) > 0
   Layout.fillWidth: true
   implicitHeight: skyRow.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   RowLayout {
    id: skyRow
    anchors.fill: parent
    anchors.margins: 10
    spacing: 14
    Canvas {
     id: skyCanvas
     objectName: "starlinkSkyCanvas"
     property var sky: parent.parent.sky
     Layout.preferredWidth: 200; Layout.preferredHeight: 200
     onSkyChanged: requestPaint()
     onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      var n = Math.min(width, height), r = n / 2
      ctx.fillStyle = "#0b1420"
      ctx.beginPath(); ctx.arc(r, r, r, 0, Math.PI * 2); ctx.fill()
      var rows = sky.rows || 0, cols = sky.cols || 0, cells = sky.snr || []
      if (rows > 0 && cols > 0) {
       ctx.save(); ctx.beginPath(); ctx.arc(r, r, r - 1, 0, Math.PI * 2); ctx.clip()
       var cw = n / cols, ch = n / rows
       for (var y = 0; y < rows; y++) for (var x = 0; x < cols; x++) {
        var v = cells[y * cols + x]
        if (v === undefined || v < 0) continue
        // Clear sky blue, blocked red, in between yellow.
        ctx.fillStyle = v >= 0.7 ? "#3d8bfd" : (v >= 0.35 ? "#f2c037" : "#ff5d5d")
        ctx.fillRect(x * cw, y * ch, Math.ceil(cw), Math.ceil(ch))
       }
       ctx.restore()
      }
      ctx.strokeStyle = "#5a6a7a"; ctx.lineWidth = 1
      ctx.beginPath(); ctx.arc(r, r, r - 1, 0, Math.PI * 2); ctx.stroke()
      ctx.beginPath(); ctx.arc(r, r, r * 0.5, 0, Math.PI * 2); ctx.stroke()
      ctx.beginPath(); ctx.moveTo(r, 2); ctx.lineTo(r, n - 2); ctx.moveTo(2, r); ctx.lineTo(n - 2, r); ctx.stroke()
     }
    }
    ColumnLayout {
     Layout.fillWidth: true
     spacing: 6
     Text { text: "Карта неба від антени"; color: theme.text; font.pixelSize: 15; font.bold: true }
     Text {
      text: "Центр — небо прямо над антеною, край кола — горизонт. Антена заповнює карту сама, коли над нею пролітають супутники."
      color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
     Repeater {
      model: [["#3d8bfd", "небо чисте"], ["#f2c037", "сигнал слабшає"], ["#ff5d5d", "щось закриває небо"], ["#0b1420", "антена туди ще не дивилася"]]
      RowLayout {
       required property var modelData
       spacing: 6
       Rectangle { width: 14; height: 14; radius: 3; color: modelData[0]; border.color: theme.line }
       Text { text: modelData[1]; color: theme.textDim; font.pixelSize: 12 }
      }
     }
    }
   }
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
