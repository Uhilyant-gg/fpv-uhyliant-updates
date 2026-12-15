import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Starlink: the dish on the drone and the one next to the PC (owner 2026-12-11, p5) — state, the way back to the
// network, sky and speed, alerts, the outages both dishes reported (M2), power (M6), self-test (M7), the dish's
// settings (M8), model and firmware (M9), the Starlink router's clients (M10). Commands only through the buttons of
// StarlinkControls (M11, M12, M15, M18, M20–M24), each pressed by the pilot.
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

 readonly property var telemetry: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? (telemetryRuntime.fields || ({})) : ({})
 readonly property string controlHealth: typeof controllerRuntime !== "undefined" && controllerRuntime ? (controllerRuntime.health || "unknown") : "unknown"
 onVisibleChanged: {
  if (visible && typeof starlinkDish.refreshSkyMap === "function") starlinkDish.refreshSkyMap()
  if (typeof starlinkDish.setMenuOpen === "function") starlinkDish.setMenuOpen(visible)
 }
 Component.onCompleted: if (visible && typeof starlinkDish.setMenuOpen === "function") starlinkDish.setMenuOpen(true)
 Component.onDestruction: if (typeof starlinkDish.setMenuOpen === "function") starlinkDish.setMenuOpen(false)
 readonly property var ground: starlinkDish.ground || ({})
 readonly property var det: starlinkDish.details || ({})
 readonly property var cfg: (det.config || ({}))
 function mins(s) { return s === undefined || s === null ? "—" : (s >= 3600 ? Math.floor(s / 3600) + " год " + Math.floor(s % 3600 / 60) + " хв" : Math.round(s / 60) + " хв") }
 // What the dish reports, as «назва — значення»; «—» when the dish does not say (never guessed).
 readonly property var st: starlinkDish.available ? (starlinkDish.status || ({})) : (ground.available ? (ground.status || ({})) : ({}))
 readonly property var pos: starlinkDish.position || ({})
 function num(v, digits) { return v === undefined || v === null || !isFinite(Number(v)) ? "—" : Number(v).toFixed(digits || 0).replace(".", ",") }
 readonly property var facts2: [
  {group: "Зв’язок", items: [
   ["Сигнал", st.snrAboveNoise === undefined ? "—" : (st.snrPersistentlyLow ? "довго слабкий" : (st.snrAboveNoise ? "добрий" : "слабкий"))],
   ["Затримка", st.latencyMs === undefined ? "—" : st.latencyMs + " мс"],
   ["↓ Від супутника", st.downMbps === undefined ? "—" : num(st.downMbps, 1) + " Мбіт/с"],
   ["↑ До супутника", st.upMbps === undefined ? "—" : num(st.upMbps, 1) + " Мбіт/с"],
   ["Втрати", st.dropPct === undefined ? "—" : num(st.dropPct, 1) + "%"],
   ["Небо закрите", st.obstructedPct === undefined ? "—" : num(st.obstructedPct, 1) + "%"],
   // Owner, 2026-12-04: the address is a plain row here (no «Деталі», no «Перевірити зараз»: the station
   // asks the dish by itself every 3 s).
   ["Адреса антени", (root.address || "не вказана") + (root.address && root.facts.starlinkFromCamera ? " (з камери)" : "")]]},
  {group: "GPS антени", items: [
   ["GPS", st.gpsValid === undefined || st.gpsValid === null ? "—" : (st.gpsValid ? "є" : "немає")],
   ["Супутники GPS", st.gpsSats === undefined || st.gpsSats === null ? "—" : String(st.gpsSats)],
   ["Координати", pos.lat === undefined ? "—" : Number(pos.lat).toFixed(5) + ", " + Number(pos.lon).toFixed(5)],
   ["Точність", pos.sigmaM === undefined ? "—" : "±" + num(pos.sigmaM) + " м"],
   ["Висота", pos.alt === undefined || pos.alt === null ? "—" : num(pos.alt) + " м"]]},
  {group: "Положення антени", items: [
   ["Азимут", starlinkDish.dishHeading === undefined || starlinkDish.dishHeading < 0 ? "—" : num(starlinkDish.dishHeading) + "°"],
   ["Нахил", st.tiltDeg === undefined || st.tiltDeg === null ? "—" : num(st.tiltDeg) + "°"],
   ["Тангаж", st.dishPitchDeg === undefined || st.dishPitchDeg === null ? "—" : num(st.dishPitchDeg, 1) + "°"],
   ["Крен", st.dishRollDeg === undefined || st.dishRollDeg === null ? "—" : num(st.dishRollDeg, 1) + "°"],
   ["Впевненість", st.attitudeUncertaintyDeg !== undefined && st.attitudeUncertaintyDeg !== null ? "±" + num(st.attitudeUncertaintyDeg, 1) + "°" : (st.attitudeText || "—")],
   ["Кут над горизонтом", st.elevationDeg === undefined || st.elevationDeg === null ? "—" : num(st.elevationDeg) + "°"]]},
  {group: "Оновлення", items: [
   ["Стан", st.softwareUpdateText || "—"],
   ["Прогрес", st.softwareUpdateState === 2 || st.softwareUpdateState === 3 || st.softwareUpdateState === 4 ? num(st.softwareUpdateProgress) + "%" : "—"],
   ["Перезавантаження", st.updateRequiresReboot === undefined ? "—" : (st.updateRequiresReboot ? "потрібне" : "не потрібне")],
   ["Версія ПЗ", st.software || "—"]]},
  // M9: what the dish is; M7: its own self-test; M8: its settings (shown only, never changed here).
  {group: "Антена", items: [
   ["Модель", det.hardware || "—"],
   ["Час роботи", root.mins(det.uptimeS)],
   ["Перезапусків усього", det.bootcount === undefined || det.bootcount === null ? "—" : String(det.bootcount)],
   ["Самоперевірка", det.selfTestText || "—"],
   ["Обмеження швидкості", det.speedLimited || (det.side ? "немає" : "—")],
   ["Інше", (det.notes || []).join(", ") || "—"]]},
  {group: "Налаштування антени", items: [
   ["Година оновлення", cfg.updateHour === undefined ? "—" : String(cfg.updateHour).padStart(2, "0") + ":00"],
   ["Відкладати оновлення на 3 дні", cfg.updateDeferral === undefined ? "—" : (cfg.updateDeferral ? "так" : "ні")],
   ["Танення снігу", cfg.snowMelt || "—"],
   ["Енергозбереження", cfg.powerSave === undefined ? "—" : (cfg.powerSave ? "з " + cfg.powerSaveFrom + ", " + root.mins(cfg.powerSaveMinutes * 60) : "вимкнено")],
   ["Вимкнення без живлення", cfg.autoOffNoPower === undefined ? "—" : (cfg.autoOffNoPower ? "через " + root.mins(cfg.autoOffNoPowerS) : "вимкнено")],
   ["Вимкнення без супутників", cfg.autoOffNoSats === undefined ? "—" : (cfg.autoOffNoSats ? "через " + root.mins(cfg.autoOffNoSatsS) : "вимкнено")]]}
 ]
 // The dish's own path back to the network, from what it reports (never guessed).
 readonly property var path: ["Не відповідає", "Завантажується", "Шукає супутник", "На зв’язку"]
 readonly property int pathStep: {
  if (!starlinkDish.available && !ground.available) return 0
  var t = root.st.stateText
  return t === "завантажується" ? 1 : (t === "шукає супутник" ? 2 : (t === "на зв’язку" ? 3 : -1))
 }
 readonly property bool fcSeen: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true
 readonly property var rows: [
  {label: "Антена Starlink", level: !(starlinkDish.available || ground.available) ? "unknown" : (pathStep === 3 ? ((root.st.alerts || []).length > 0 || root.st.currentlyObstructed ? "attention" : "ready") : "attention"),
   detail: starlinkDish.available || ground.available ? root.st.stateText : (starlinkDish.reason || "дані ще не отримано")},
  {label: "Маршрут інтернету", level: link.state === "available" ? "ready" : (link.state === "unavailable" ? "problem" : (link.state === "checking" ? "attention" : "unknown")),
   detail: link.state === "available" ? "Станція бачить камеру · затримка " + link.label : (link.state === "unconfigured" ? "Адресу камери ще не отримано" : (link.state === "unavailable" ? "Камера не відповідає · відновлюю" : "Перевіряю"))},
  {label: "Відео", level: linkMonitor.lost ? "problem" : (linkMonitor.fps > 0 ? "ready" : "unknown"),
   detail: linkMonitor.lost ? "Відео немає " + linkMonitor.lostSeconds + " с" : (linkMonitor.fps > 0 ? linkMonitor.fps + " кадрів/с" : "Немає даних")},
  {label: "Телеметрія", level: telemetry.connected === true ? "ready" : (telemetry.connected === false && fcSeen ? "problem" : "unknown"),
   detail: telemetry.connected === true ? "Дані польотника надходять" : (fcSeen ? "Дані польотника не надходять" : "Польотник не підключено")},
  {label: "Керування", level: controlHealth === "ready" ? "ready" : (controlHealth === "problem" ? "problem" : (controlHealth === "attention" ? "attention" : "unknown")),
   detail: typeof controllerRuntime !== "undefined" && controllerRuntime && controllerRuntime.summary ? controllerRuntime.summary : "Немає даних"}
 ]

 // The title and «Закрити» stand still; only the content under them scrolls (owner 2.1.14).
 RowLayout {
  id: header
  objectName: "starlinkHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  Text { text: "Starlink"; color: theme.text; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
  Button { objectName: "closeStarlink"; flat: true; text: "Закрити"; Layout.preferredHeight: theme.target; onClicked: root.closeRequested() }
 }
 ScrollView {
  id: scroll
  objectName: "starlinkScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 12
  contentWidth: availableWidth
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
 ColumnLayout {
  // Room for the scroll bar on the right (owner, 2026-12-04: the values stood at the window's edge).
  width: scroll.availableWidth - theme.scrollGutter
  spacing: 12

  // Only the dish (owner decision): the link, video and control are in «Зв’язок» on the flight bar.
  RowLayout {
   spacing: 10
   Text { text: theme.stateIcon(root.rows[0].level); color: theme.stateColor(root.rows[0].level); font.pixelSize: 20; font.bold: true }
   Text { objectName: "starlinkState"; text: "Антена: " + root.rows[0].detail; color: theme.text; font.pixelSize: 18; font.bold: true }
  }

  // Quality over the last 5 minutes (owner, 2026-12-03): one bar per 5 s, red when the sky was blocked.
  Rectangle {
   objectName: "starlinkQuality"
   readonly property var q: starlinkDish.quality || ({})
   visible: (q.series || []).length > 0
   Layout.fillWidth: true
   implicitHeight: qualityColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: qualityColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 6
    RowLayout {
     Text { text: "Якість зв’язку"; color: theme.text; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true }
     Text {
      objectName: "starlinkQualityPct"
      text: (parent.parent.parent.q.pct !== undefined ? parent.parent.parent.q.pct : "—") + "%"
      color: parent.parent.parent.q.pct >= 90 ? theme.ok : (parent.parent.parent.q.pct >= 70 ? theme.warn : theme.bad)
      font.pixelSize: 20; font.bold: true
     }
    }
    Item {
     Layout.fillWidth: true
     Layout.preferredHeight: 60
     readonly property var series: parent.parent.q.series || []
     Rectangle { anchors.fill: parent; color: theme.surface; radius: 4 }
     Row {
      anchors.fill: parent
      anchors.margins: 2
      spacing: 1
      Repeater {
       model: parent.parent.series.length
       Rectangle {
        readonly property var p: parent.parent.series[index] || ({})
        width: Math.max(2, (parent.width - parent.parent.series.length) / Math.max(1, parent.parent.series.length))
        height: Math.max(2, (parent.height) * (p.q || 0) / 100)
        anchors.bottom: parent.bottom
        color: p.blocked ? theme.bad : (p.q >= 90 ? theme.ok : (p.q >= 70 ? theme.warn : theme.bad))
       }
      }
     }
    }
    RowLayout {
     Text { text: "5 хв тому"; color: theme.textFaint; font.pixelSize: 11; Layout.fillWidth: true }
     Text { text: "зараз"; color: theme.textFaint; font.pixelSize: 11 }
    }
    Text {
     objectName: "starlinkTraffic"
     readonly property var q: parent.parent.q
     text: "Трафік антени: ↓ " + String(q.downMbps || 0).replace(".", ",") + " ↑ " + String(q.upMbps || 0).replace(".", ",") + " Мбіт/с · за 5 хв " + String(q.mb || 0).replace(".", ",") + " МБ" + (q.flightMb !== undefined ? " · за політ " + String(q.flightMb).replace(".", ",") + " МБ" : "")
     color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
   }
  }

  // The dish's way back: shown step by step, as the dish reports it.
  Rectangle {
   objectName: "starlinkPath"
   // Only once the dish has answered at least once: before that there is no path to show.
   visible: starlinkDish.available || ground.available || Object.keys(starlinkDish.status || {}).length > 0
   Layout.fillWidth: true
   implicitHeight: pathRow.implicitHeight + 24
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   Flow {
    id: pathRow
    anchors.fill: parent
    anchors.margins: 10
    spacing: 5
    Repeater {
     model: root.path
     delegate: Row {
      required property string modelData
      required property int index
      spacing: 6
      Rectangle {
       width: 20; height: 20; radius: 10
       color: index < root.pathStep ? theme.okTint : (index === root.pathStep ? (index === 3 ? theme.okTint : theme.warnTint) : theme.surface)
       border.color: index < root.pathStep || (index === 3 && root.pathStep === 3) ? theme.ok : (index === root.pathStep ? theme.warn : theme.line)
       Text { anchors.centerIn: parent; text: index < root.pathStep || (index === 3 && root.pathStep === 3) ? "✓" : (index === root.pathStep ? "…" : String(index + 1)); color: theme.text; font.pixelSize: 11; font.bold: true }
      }
      Text { anchors.verticalCenter: parent.verticalCenter; text: modelData; color: index === root.pathStep ? theme.text : theme.textDim; font.pixelSize: 12; font.bold: index === root.pathStep }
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
    Text { text: root.ground.same ? "Антена Starlink · одна для дрона й ПК" : "Антена на дроні"; color: theme.textDim; font.pixelSize: 12 }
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

  // The dish next to the PC (owner 2026-12-11, p5): an outage there is the PC's end, not the drone's.
  Rectangle {
   objectName: "starlinkGroundSection"
   visible: root.ground.read === true && !root.ground.same
   Layout.fillWidth: true
   implicitHeight: groundColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: groundColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 4
    Text { text: "Антена біля ПК"; color: theme.textDim; font.pixelSize: 12 }
    Text {
     objectName: "starlinkGroundState"
     readonly property var g: root.ground.status || ({})
     text: root.ground.available ? g.stateText + " · затримка " + g.latencyMs + " мс · втрати " + String(g.dropPct).replace(".", ",") + "%" : (root.ground.reason || "читаю…")
     color: root.ground.available ? theme.text : theme.textDim; font.pixelSize: 15; font.bold: root.ground.available; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }

  StarlinkControls { Layout.fillWidth: true }

  // M2: the outages and troubles both dishes reported, with their time (newest first).
  Rectangle {
   objectName: "starlinkEvents"
   visible: (starlinkDish.events || []).length > 0
   Layout.fillWidth: true
   implicitHeight: eventsColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: eventsColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 2
    Text { text: "Обриви й втрати (антена записує сама)"; color: theme.text; font.pixelSize: 15; font.bold: true }
    Repeater {
     model: (starlinkDish.events || []).slice(0, 12)
     RowLayout {
      required property var modelData
      Layout.fillWidth: true
      spacing: 8
      Text { text: modelData.time; color: theme.textDim; font.pixelSize: 12; font.features: {"tnum": 1} }
      Text {
       text: (root.ground.read === true && !root.ground.same ? modelData.side + ": " : "") + modelData.text
       color: modelData.kind === "outage" ? theme.warn : theme.text; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true
      }
      Text { text: modelData.ongoing ? "триває" : String(modelData.seconds).replace(".", ",") + " с"; color: theme.textDim; font.pixelSize: 12; font.features: {"tnum": 1} }
     }
    }
   }
  }

  // M6: what the dish draws (W), its last 15 minutes — what a drone's battery has to give.
  Rectangle {
   objectName: "starlinkPower"
   readonly property var p: (root.det.power || ({}))
   visible: (p.series || []).length > 1
   Layout.fillWidth: true
   implicitHeight: powerColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: powerColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 6
    RowLayout {
     Text { text: "Живлення антени"; color: theme.text; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true }
     Text { objectName: "starlinkPowerNow"; text: (parent.parent.parent.p.nowW || 0) + " Вт"; color: theme.text; font.pixelSize: 20; font.bold: true }
    }
    Canvas {
     id: powerCanvas
     Layout.fillWidth: true
     Layout.preferredHeight: 50
     property var series: parent.parent.p.series || []
     onSeriesChanged: requestPaint()
     onWidthChanged: requestPaint()
     onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      var n = series.length
      if (n < 2) return
      var top = Math.max(10, Math.max.apply(null, series))
      ctx.strokeStyle = String(theme.accent || "#3d8bfd"); ctx.lineWidth = 2
      ctx.beginPath()
      for (var i = 0; i < n; i++) {
       var x = i * (width - 1) / (n - 1), y = height - 2 - (height - 4) * series[i] / top
       if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y)
      }
      ctx.stroke()
     }
    }
    Text {
     readonly property var p: parent.parent.p
     text: "за " + (p.minutes || 0) + " хв: у середньому " + (p.avgW || 0) + " Вт, найбільше " + (p.maxW || 0) + " Вт"
     color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }

  // Everything else the dish reports (owner, 2026-12-02: as much as other Starlink programs show).
  Rectangle {
   objectName: "starlinkFacts"
   visible: starlinkDish.available || ground.available
   Layout.fillWidth: true
   implicitHeight: factsColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: factsColumn
    anchors.fill: parent
    anchors.margins: 10
    anchors.leftMargin: 14; anchors.rightMargin: 18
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
       columnSpacing: 32; rowSpacing: 2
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
     Layout.preferredWidth: 220; Layout.preferredHeight: 200
     onSkyChanged: requestPaint()
     // The dish's map is turned by the mount angle (clockwise, as the angle is measured), so the drone's nose is up and its sides are
     // where the drone silhouette shows them (owner, 2026-12-02).
     // In the dish's own frame (or not said) the map turns by the mount angle; with north up (newer
     // firmware says so) it turns by the drone's heading. -1: not known, the map stays as the dish gives it.
     readonly property int mountAngle: (starlinkDish.mount || {}).angle === undefined ? -1 : starlinkDish.mount.angle
     readonly property real droneHeading: starlinkDish.droneHeading === undefined ? -1 : starlinkDish.droneHeading
     property int angle: (sky.frame === 1) ? (droneHeading >= 0 ? Math.round(droneHeading) : -1) : mountAngle
     onAngleChanged: requestPaint()
     // Degrees clockwise from the nose where the map's own top is drawn.
     readonly property int turn: sky.frame === 1 ? -angle : angle
     onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      var n = Math.min(width - 84, height - 30), r = n / 2, cx = width / 2, cy = height / 2
      ctx.fillStyle = "#0b1420"
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill()
      var rows = sky.rows || 0, cols = sky.cols || 0, cells = sky.snr || []
      if (rows > 0 && cols > 0) {
       ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, r - 1, 0, Math.PI * 2); ctx.clip()
       ctx.translate(cx, cy)
       // The map's top goes where it points: the dish's front at +mount angle from the nose (the angle is
       // dish azimuth − drone heading), north at −heading for a north-up map.
       if (angle >= 0) ctx.rotate(turn * Math.PI / 180)
       ctx.translate(-r, -r)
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
      ctx.beginPath(); ctx.arc(cx, cy, r - 1, 0, Math.PI * 2); ctx.stroke()
      ctx.beginPath(); ctx.arc(cx, cy, r * 0.5, 0, Math.PI * 2); ctx.stroke()
      if (angle < 0) return
      // A scale on the rim (a tick every 30°, longer each 90°) turns with the map, and a mark shows where
      // the map's own top is: the dish's front, or north when the dish gives the map north-up. So the turn
      // is visible even when the whole sky is one colour (owner, 2026-12-02).
      var rad = turn * Math.PI / 180
      ctx.strokeStyle = "#c2cfdd"; ctx.lineWidth = 1.5
      for (var t = 0; t < 360; t += 30) {
       var ta = rad + t * Math.PI / 180, len = (t % 90 === 0) ? 10 : 5
       ctx.beginPath()
       ctx.moveTo(cx + (r - 1) * Math.sin(ta), cy - (r - 1) * Math.cos(ta))
       ctx.lineTo(cx + (r - 1 - len) * Math.sin(ta), cy - (r - 1 - len) * Math.cos(ta))
       ctx.stroke()
      }
      var mx = cx + r * Math.sin(rad), my = cy - r * Math.cos(rad)
      ctx.strokeStyle = "#ffb84d"; ctx.lineWidth = 2
      ctx.setLineDash([4, 3])
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(mx, my); ctx.stroke()
      ctx.setLineDash([])
      ctx.fillStyle = "#ffb84d"; ctx.strokeStyle = "#0b1420"; ctx.lineWidth = 1.5
      ctx.beginPath(); ctx.moveTo(mx, my - 7); ctx.lineTo(mx + 7, my); ctx.lineTo(mx, my + 7); ctx.lineTo(mx - 7, my); ctx.closePath(); ctx.fill(); ctx.stroke()
      var label = sky.frame === 1 ? "Пн" : "антена " + angle + "°"
      ctx.font = "bold 11px sans-serif"; ctx.textAlign = Math.sin(rad) >= 0 ? "left" : "right"
      var lx = mx + (Math.sin(rad) >= 0 ? 10 : -10), ly = my + (Math.cos(rad) >= 0 ? -6 : 14)
      ctx.lineWidth = 3; ctx.strokeStyle = "#0b1420"; ctx.strokeText(label, lx, ly)
      ctx.fillStyle = "#ffb84d"; ctx.fillText(label, lx, ly)
      // The drone, nose up: four arms with rotors and an arrow at the nose.
      var a = r * 0.2
      ctx.strokeStyle = "#ffffff"; ctx.fillStyle = "rgba(11,20,32,0.75)"; ctx.lineWidth = 2
      ctx.beginPath(); ctx.moveTo(cx - a, cy - a); ctx.lineTo(cx + a, cy + a); ctx.moveTo(cx + a, cy - a); ctx.lineTo(cx - a, cy + a); ctx.stroke()
      var rotors = [[-a, -a], [a, -a], [a, a], [-a, a]]
      for (var i = 0; i < 4; i++) { ctx.beginPath(); ctx.arc(cx + rotors[i][0], cy + rotors[i][1], a * 0.45, 0, Math.PI * 2); ctx.fill(); ctx.stroke() }
      ctx.fillStyle = "#ffb84d"
      ctx.beginPath(); ctx.moveTo(cx, cy - a * 1.1); ctx.lineTo(cx + a * 0.35, cy - a * 0.35); ctx.lineTo(cx - a * 0.35, cy - a * 0.35); ctx.closePath(); ctx.fill()
      ctx.fillStyle = "#c2cfdd"; ctx.font = "bold 11px sans-serif"; ctx.textAlign = "center"
      ctx.fillText("ніс", cx, cy - r - 4); ctx.fillText("хвіст", cx, cy + r + 13)
      ctx.textAlign = "left"; ctx.fillText("право", cx + r + 3, cy + 4)
      ctx.textAlign = "right"; ctx.fillText("ліво", cx - r - 3, cy + 4)
     }
    }
    ColumnLayout {
     Layout.fillWidth: true
     spacing: 6
     Text { text: "Мапа неба від антени"; color: theme.text; font.pixelSize: 15; font.bold: true }
     Text {
      text: "Центр — небо прямо над дроном, край кола — горизонт. Антена заповнює мапу сама, коли над нею пролітають супутники."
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
     // The dish's angle to the drone's nose: found by the station in level flight; a typed one wins.
     readonly property var mount: starlinkDish.mount || ({})
     Text {
      objectName: "starlinkMountText"
      Layout.topMargin: 6
      text: parent.mount.angle === undefined || parent.mount.angle < 0
            ? "Кут антени до носа ще не визначено: станція визначить сама за ~2 хв рівного польоту (зараз " + (parent.mount.samples || 0) + " з " + (parent.mount.needed || 40) + ")"
            : "Антена повернута на " + parent.mount.angle + "° від носа · " + (parent.mount.source === "manual" ? "введено вручну" : "визначено автоматично")
      color: theme.text; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
     RowLayout {
      spacing: 6
      Text { text: "Задати вручну:"; color: theme.textDim; font.pixelSize: 12 }
      SpinBox {
       id: mountSpin
       objectName: "starlinkMountAngle"
       from: 0; to: 359; editable: true; wrap: true
       value: parent.parent.mount.angle >= 0 ? parent.parent.mount.angle : 0
       onValueModified: starlinkDish.setMountAngle(value)
      }
      Text { text: "°"; color: theme.textDim }
      Button {
       objectName: "starlinkMountAuto"
       visible: parent.parent.mount.source === "manual"
       flat: true; text: "Визначати автоматично"
       onClicked: starlinkDish.clearMountAngle()
      }
     }
    }
   }
  }


  // M10: who is connected to the Starlink router next to the PC.
  Rectangle {
   objectName: "starlinkClients"
   visible: (starlinkDish.clients || []).length > 0
   Layout.fillWidth: true
   implicitHeight: clientsColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: clientsColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 2
    Text { text: "Підключено до роутера Starlink: " + (starlinkDish.clients || []).length; color: theme.text; font.pixelSize: 15; font.bold: true }
    Repeater {
     model: starlinkDish.clients || []
     RowLayout {
      required property var modelData
      Layout.fillWidth: true
      spacing: 8
      Text { text: modelData.name; color: theme.text; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
      Text { text: modelData.ip; color: theme.textDim; font.pixelSize: 12; font.features: {"tnum": 1} }
      Text { text: modelData.via + (modelData.signalDbm !== null && modelData.signalDbm !== undefined ? " · " + modelData.signalDbm + " дБм" : ""); color: theme.textDim; font.pixelSize: 12 }
     }
    }
   }
  }

 }
}
}
