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
   // The camera's IPv6 address left this window (owner 2026-12-12: «краще це в Зв’язок перенести»): «Зв’язок» says
   // «IPv6 камери: є · прямий шлях працює», the address only in its hover hint.
   ["Небо закрите", st.obstructedPct === undefined ? "—" : num(st.obstructedPct, 1) + "%"]]},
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
   ["Самоперевірка", det.selfTest === "failed" ? "не пройшла" + (det.selfTestText && det.selfTestText.indexOf(": ") > 0 ? " (" + det.selfTestText.split(": ")[1] + ")" : "") : (det.selfTestText || "—")],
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


 // The verdict, the four big numbers and the antenna tiles (owner 2026-12-15): top to bottom, one idea each.
 property real nowS: Date.now() / 1000
 Timer { interval: 5000; running: root.visible; repeat: true; onTriggered: root.nowS = Date.now() / 1000 }
 property string tileOpen: ""
 readonly property var qual: starlinkDish.quality || ({})
 readonly property var dishPower: det.power || ({})
 readonly property bool dishUp: starlinkDish.available || ground.available
 readonly property var dishAlerts: dishUp ? (st.alerts || []) : []
 function hot(a) { return a.indexOf("перегрі") >= 0 || a.indexOf("гаряч") >= 0 }
 readonly property var heatAlerts: dishAlerts.filter(function (a) { return root.hot(a) })
 readonly property bool shutOff: dishAlerts.some(function (a) { return a.indexOf("вимкнулась") >= 0 })
 readonly property bool water: dishAlerts.some(function (a) { return a.indexOf("вода") >= 0 })
 readonly property bool lowQuality: qual.pct !== undefined && qual.pct < 70
 readonly property string statusLevel: !dishUp ? "problem" : (pathStep !== 3 ? "attention" : (shutOff || water || (qual.pct !== undefined && qual.pct < 40) ? "problem" : (dishAlerts.length > 0 || st.currentlyObstructed || lowQuality ? "attention" : "ready")))
 // «На зв’язку · антена гаряча, швидкість знижена»: the state, then why.
 readonly property string statusText: {
  if (!dishUp) return "Антена не відповідає · " + (starlinkDish.reason || "дані ще не отримано")
  var head = pathStep === 3 ? "На зв’язку" : (st.stateText ? st.stateText.charAt(0).toUpperCase() + st.stateText.slice(1) : "Стан невідомий")
  var why = dishAlerts.slice()
  if (st.currentlyObstructed) why.push("зараз перешкода в небі")
  if (lowQuality && why.length === 0) why.push("якість зв’язку низька")
  return why.length > 0 ? head + " · " + why.join(", ") : head
 }
 // One short line: what to do.
 readonly property string adviceText: {
  if (!dishUp) return "Перевірте живлення і кабель антени; станція підключається сама."
  if (pathStep !== 3) return "Антена шукає зв’язок. Зачекайте: станція підключиться сама."
  if (shutOff) return "Літати не варто: антена вимкнулась від перегріву. Дайте їй охолонути."
  if (water) return "Літати не варто: у приладі вода. Огляньте антену на землі."
  if (heatAlerts.length > 0) return "Летіти можна. Дайте антені охолонути: тінь, обдув, менше навантаження."
  if (st.currentlyObstructed) return "Небо закрите: змініть напрям польоту або наберіть висоту."
  if (lowQuality) return "Зв’язок слабкий: тримайтеся ближче або піднімайтеся вище."
  return "Усе гаразд, летіти можна."
 }
 function lvl(ok, warn) { return ok ? "ready" : (warn ? "attention" : "problem") }
 // Latency, speed, outages: only from what the dish says; unknown stays «—».
 readonly property var outages5: (starlinkDish.events || []).filter(function (e) { return e.kind === "outage" && (e.ongoing || (e.at !== undefined && root.nowS - e.at <= 300)) })
 readonly property bool slow: dishAlerts.some(function (a) { return a.indexOf("швидкість знижена") >= 0 })
 readonly property var bigNumbers: [
  {key: "Quality", label: "Якість", value: qual.pct === undefined ? "—" : qual.pct + "%", level: qual.pct === undefined ? "unknown" : lvl(qual.pct >= 90, qual.pct >= 70)},
  {key: "Latency", label: "Затримка антени", value: dishUp && st.latencyMs !== undefined ? st.latencyMs + " мс" : "—", level: !dishUp || st.latencyMs === undefined ? "unknown" : lvl(st.latencyMs < 80, st.latencyMs < 150)},
  {key: "Speed", label: "Швидкість ↓ / ↑", value: dishUp && st.downMbps !== undefined ? num(st.downMbps, 0) + " / " + num(st.upMbps, 0) : "—", unit: "Мбіт/с", level: !dishUp || st.downMbps === undefined ? "unknown" : (slow ? "attention" : "ready")},
  {key: "Outages", label: "Обриви за 5 хв", value: dishUp ? String(outages5.length) : "—", level: !dishUp ? "unknown" : lvl(outages5.length === 0, outages5.length <= 2)}
 ]
 // The antenna tiles: one word or number each; a click shows the details under them.
 readonly property real obstructed: st.obstructedPct === undefined ? -1 : st.obstructedPct
 readonly property var tiles: [
  {key: "temp", label: "Температура", value: !dishUp ? "—" : (shutOff ? "перегрів" : (heatAlerts.length > 0 ? "гаряча" : "норма")), level: !dishUp ? "unknown" : (shutOff ? "problem" : (heatAlerts.length > 0 ? "attention" : "ready")),
   detail: !dishUp ? "Антена не відповідає." : (heatAlerts.length > 0 ? heatAlerts.join(", ") + "." : "Антена не повідомляє про перегрів.")},
  {key: "sky", label: "Небо", value: obstructed < 0 ? "—" : "закрито " + num(obstructed, 1) + "%", level: obstructed < 0 ? "unknown" : (obstructed >= 15 ? "problem" : (obstructed >= 5 || st.currentlyObstructed ? "attention" : "ready")),
   detail: obstructed < 0 ? "Антена ще не сказала." : (st.currentlyObstructed ? "Зараз щось закриває небо. " : "") + "За останній час закрито " + num(obstructed, 1) + "% неба. Мапа неба нижче."},
  {key: "power", label: "Живлення", value: dishUp && dishPower.nowW ? dishPower.nowW + " Вт" : "—", level: "unknown",
   detail: dishPower.series && dishPower.series.length > 1 ? "За " + (dishPower.minutes || 0) + " хв: у середньому " + (dishPower.avgW || 0) + " Вт, найбільше " + (dishPower.maxW || 0) + " Вт." : "Антена ще не дала історії живлення."},
  {key: "test", label: "Самоперевірка", value: det.selfTest === "failed" ? "помилка" : (det.selfTest === "passed" ? "пройдена" : "—"), level: det.selfTest === "failed" ? (pathStep === 3 ? "attention" : "problem") : (det.selfTest === "passed" ? "ready" : "unknown"),
   detail: det.selfTest === "failed" ? "Антена каже: " + (det.selfTestText || "помилка") + (pathStep === 3 ? ". Але інтернет працює." : ".") : (det.selfTestText ? "Самоперевірка " + det.selfTestText + "." : "Антена ще не повідомила.")}
 ]
 function tileDetail() { for (var i = 0; i < tiles.length; i++) if (tiles[i].key === tileOpen) return tiles[i].detail; return "" }
 function shortCause(t) { return String(t).replace(/\s*\([^)]*\)/g, "") }

 // The title and «Закрити» stand still; only the content under them scrolls (owner 2.1.14).
 RowLayout {
  id: header
  objectName: "starlinkHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  spacing: 8
  Text { text: "Starlink · антена дрона/ПК"; color: theme.text; font.pixelSize: theme.title; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
  Button {
   id: closeBtn; objectName: "closeStarlink"; text: "Закрити"; onClicked: root.closeRequested()
   Layout.preferredHeight: theme.target
   contentItem: Text { text: closeBtn.text; color: theme.text; font.pixelSize: 16; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   background: Rectangle { radius: 7; color: closeBtn.down ? theme.surface : theme.surface2; border.color: theme.lineStrong }
  }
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
  spacing: 10

  // 1. «Дрон / ПК» (only with two dishes): which dish the commands go to.
  StarlinkControls { mode: "target"; Layout.fillWidth: true }

  // 2. The verdict: one sentence (the state and why) coloured by level, and what to do.
  Rectangle {
   objectName: "starlinkStatus"
   Layout.fillWidth: true
   implicitHeight: statusColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.stateTint(root.statusLevel)
   border.color: theme.stateColor(root.statusLevel)
   ColumnLayout {
    id: statusColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 4
    RowLayout {
     Layout.fillWidth: true
     spacing: 10
     Text { text: theme.stateIcon(root.statusLevel); color: theme.stateColor(root.statusLevel); font.pixelSize: 22; font.bold: true }
     Text { objectName: "starlinkState"; text: root.statusText; color: theme.stateColor(root.statusLevel); font.pixelSize: 17; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
    }
    Text { objectName: "starlinkAdvice"; text: root.adviceText; color: theme.text; font.pixelSize: 15; wrapMode: Text.Wrap; Layout.fillWidth: true }
   }
  }

  // 3. Four big numbers, each coloured by its level.
  GridLayout {
   objectName: "starlinkBigNumbers"
   Layout.fillWidth: true
   columns: 2
   columnSpacing: 8; rowSpacing: 8
   Repeater {
    model: root.bigNumbers
    Rectangle {
     required property var modelData
     objectName: "starlinkBig" + modelData.key
     Layout.fillWidth: true; Layout.preferredWidth: 1
     implicitHeight: bigCol.implicitHeight + 16
     radius: theme.radius
     color: theme.surface2
     border.color: theme.stateColor(modelData.level)
     ColumnLayout {
      id: bigCol
      anchors.fill: parent; anchors.margins: 8
      spacing: 0
      Text { text: modelData.label; color: theme.text; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
      Text {
       objectName: modelData.key === "Quality" ? "starlinkQualityPct" : ("starlinkBigValue" + modelData.key)
       text: modelData.value; color: theme.stateColor(modelData.level); font.pixelSize: 26; font.bold: true; font.features: {"tnum": 1}
       elide: Text.ElideRight; Layout.fillWidth: true
      }
      Text { text: modelData.unit || " "; color: theme.textDim; font.pixelSize: 14 }
     }
    }
   }
  }

  // 4. «Антена»: four equal tiles, a click shows the details.
  Rectangle {
   objectName: "starlinkAntenna"
   Layout.fillWidth: true
   implicitHeight: antennaColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: antennaColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 8
    Text { text: "Антена"; color: theme.text; font.pixelSize: 16; font.bold: true }
    GridLayout {
     Layout.fillWidth: true
     columns: 2
     columnSpacing: 8; rowSpacing: 8
     Repeater {
      model: root.tiles
      Rectangle {
       required property var modelData
       objectName: "starlinkTile-" + modelData.key
       Layout.fillWidth: true; Layout.preferredWidth: 1
       implicitHeight: 62
       radius: 8
       color: root.tileOpen === modelData.key ? theme.surface : theme.stateTint(modelData.level)
       border.color: root.tileOpen === modelData.key ? theme.accent : theme.stateColor(modelData.level)
       Column {
        anchors.fill: parent; anchors.margins: 8
        spacing: 2
        Text { text: modelData.label; color: theme.text; font.pixelSize: 14; elide: Text.ElideRight; width: parent.width }
        Text { text: modelData.value; color: modelData.level === "unknown" ? theme.text : theme.stateColor(modelData.level); font.pixelSize: 18; font.bold: true; elide: Text.ElideRight; width: parent.width }
       }
       TapHandler { onTapped: root.tileOpen = root.tileOpen === modelData.key ? "" : modelData.key }
       HoverHandler { cursorShape: Qt.PointingHandCursor }
      }
     }
    }
    Text {
     objectName: "starlinkTileDetail"
     visible: root.tileOpen !== ""
     text: root.tileDetail()
     color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }

  // 5. One chart: the link quality of the last 5 minutes, 0 / 50 / 100 % and red where the link fell or the sky was blocked.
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
    Text { text: "Останні 5 хвилин"; color: theme.text; font.pixelSize: 16; font.bold: true }
    StarlinkLineChart {
     objectName: "starlinkQualityChart"
     Layout.fillWidth: true
     readonly property var points: parent.parent.q.series || []
     series: points.map(function (p) { return p.q || 0 })
     maxValue: 100
     chartHeight: 100
     showScale: true
     markers: points.map(function (p) { return !!p.blocked || (p.q || 0) < 70 })
     colourAt: function (i) { var p = points[i] || ({}); return p.blocked ? theme.bad : (p.q >= 90 ? theme.ok : (p.q >= 70 ? theme.warn : theme.bad)) }
     fromLabel: "5 хв тому · червоне — зв’язок падав"
    }
   }
  }

  // 6. «Обриви»: time · how long · why; the 4 newest, the rest under «▸ Ще N».
  Rectangle {
   objectName: "starlinkEvents"
   visible: (starlinkDish.events || []).length > 0 || starlinkDish.lastOutageCause !== ""
   Layout.fillWidth: true
   implicitHeight: eventsColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: eventsColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 3
    Text { text: "Обриви"; color: theme.text; font.pixelSize: 16; font.bold: true }
    Text {
     objectName: "starlinkLastOutage"
     visible: starlinkDish.lastOutageCause !== ""
     text: "Останній обрив: " + root.shortCause(starlinkDish.lastOutageCause)
     color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    readonly property var all: (starlinkDish.events || []).slice(0, 12)
    property bool unfolded: false
    Repeater {
     model: eventsColumn.unfolded ? eventsColumn.all : eventsColumn.all.slice(0, 4)
     RowLayout {
      required property var modelData
      Layout.fillWidth: true
      spacing: 10
      Text { text: modelData.time; color: theme.text; font.pixelSize: 14; font.features: {"tnum": 1}; Layout.preferredWidth: 52 }
      Text { text: modelData.ongoing ? "триває" : String(modelData.seconds).replace(".", ",") + " с"; color: theme.text; font.pixelSize: 14; font.bold: true; font.features: {"tnum": 1}; Layout.preferredWidth: 64 }
      Text {
       text: (root.ground.read === true && !root.ground.same ? modelData.side + ": " : "") + root.shortCause(modelData.text)
       color: modelData.kind === "outage" ? theme.warn : theme.text; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true
      }
     }
    }
    Text {
     objectName: "starlinkEventsMore"
     visible: eventsColumn.all.length > 4
     text: eventsColumn.unfolded ? "▾ Згорнути" : "▸ Ще " + (eventsColumn.all.length - 4)
     color: theme.accent; font.pixelSize: 14
     Layout.topMargin: 4
     TapHandler { onTapped: eventsColumn.unfolded = !eventsColumn.unfolded }
     HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
   }
  }

  // 7. Folded: the sky map, the commands, the diagnostics.

  // The sky map from the dish itself: where it hears the satellites and where something blocks them.
  // Folded by default (owner 2026-12-15); everything inside stays within the card at any window width.
  Rectangle {
   id: skyMap
   objectName: "starlinkSkyMap"
   readonly property var sky: starlinkDish.skyMap || ({})
   property bool open: false
   readonly property var reset: starlinkDish.skyReset || ({})
   visible: starlinkDish.available && ((sky.rows || 0) > 0 || (reset.state || "") !== "")
   Layout.fillWidth: true
   implicitHeight: skyCol.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: skyCol
    anchors.fill: parent
    anchors.margins: 10
    spacing: 8
    Text {
     objectName: "starlinkSkyToggle"
     text: skyMap.open ? "▾ Мапа неба" : "▸ Мапа неба"
     color: theme.accent; font.pixelSize: 15; font.bold: true
     TapHandler { onTapped: skyMap.open = !skyMap.open }
     HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
    ColumnLayout {
     id: skyBody
     objectName: "starlinkSkyBody"
     visible: skyMap.open
     Layout.fillWidth: true
     spacing: 8
     readonly property var mount: starlinkDish.mount || ({})
     Canvas {
      id: skyCanvas
      objectName: "starlinkSkyCanvas"
      property var sky: skyMap.sky
      Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredWidth: 200; Layout.preferredHeight: 230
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
      ctx.font = "bold 13px sans-serif"; ctx.textAlign = Math.sin(rad) >= 0 ? "left" : "right"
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
      ctx.fillStyle = "#c2cfdd"; ctx.font = "bold 13px sans-serif"; ctx.textAlign = "center"
      ctx.fillText("ніс", cx, cy - r - 4); ctx.fillText("хвіст", cx, cy + r + 13)
      ctx.textAlign = "left"; ctx.fillText("право", cx + r + 3, cy + 4)
      ctx.textAlign = "right"; ctx.fillText("ліво", cx - r - 3, cy + 4)
     }
    }
     // After «Скинути»: the old map is gone at once; the dish refills it, or is told to still send the old one.
     Text {
      objectName: "starlinkSkyResetText"
      visible: (skyMap.reset.state || "") !== ""
      text: skyMap.reset.text || ""
      color: skyMap.reset.state === "waiting" ? theme.text : theme.warn
      font.pixelSize: 14; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
     Text {
      text: "Центр — небо над дроном, край — горизонт. Антена заповнює мапу сама."
      color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
     ColumnLayout {
      Layout.fillWidth: true
      spacing: 4
      Repeater {
       model: [["#3d8bfd", "небо чисте"], ["#f2c037", "сигнал слабшає"], ["#ff5d5d", "щось закриває небо"], ["#0b1420", "антена туди ще не дивилася"]]
       Row {
        required property var modelData
        spacing: 6
        Rectangle { width: 14; height: 14; radius: 3; color: modelData[0]; border.color: theme.line; anchors.verticalCenter: parent.verticalCenter }
        Text { text: modelData[1]; color: theme.text; font.pixelSize: 14 }
       }
      }
     }
     // The dish's angle to the drone's nose: found by the station in level flight; a typed one wins.
     Text {
      objectName: "starlinkMountText"
      text: skyBody.mount.angle === undefined || skyBody.mount.angle < 0
            ? "Кут антени до носа ще не визначено: станція визначить сама за ~2 хв рівного польоту (зараз " + (skyBody.mount.samples || 0) + " з " + (skyBody.mount.needed || 40) + ")"
            : "Антена повернута на " + skyBody.mount.angle + "° від носа · " + (skyBody.mount.source === "manual" ? "введено вручну" : "визначено автоматично")
      color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
     Flow {
      Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredWidth: 100
      spacing: 8
      Text { text: "Задати вручну:"; color: theme.text; font.pixelSize: 14; height: mountSpin.height; verticalAlignment: Text.AlignVCenter }
      // «−  45°  +» in the station's colours (the angle only; typing a number still works).
      SpinBox {
       id: mountSpin
       objectName: "starlinkMountAngle"
       from: 0; to: 359; editable: true; wrap: true
       value: skyBody.mount.angle >= 0 ? skyBody.mount.angle : 0
       onValueModified: starlinkDish.setMountAngle(value)
       font.pixelSize: 14; font.bold: true
       implicitWidth: 170; implicitHeight: theme.target
       textFromValue: function (v) { return v + "°" }
       valueFromText: function (t) { var n = parseInt(t); return isNaN(n) ? 0 : n }
       validator: RegularExpressionValidator { regularExpression: /^[0-9]{1,3}°?$/ }
       background: Rectangle { color: theme.surface; border.color: theme.line; radius: 6 }
       contentItem: TextField {
        text: mountSpin.displayText
        font: mountSpin.font
        color: theme.text
        selectionColor: theme.accent
        horizontalAlignment: Qt.AlignHCenter; verticalAlignment: Qt.AlignVCenter
        readOnly: !mountSpin.editable
        validator: mountSpin.validator
        inputMethodHints: Qt.ImhDigitsOnly
        background: null
       }
       down.indicator: Rectangle {
        x: 0; width: 44; height: parent.height; radius: 6
        color: mountSpin.down.pressed ? theme.surface : theme.surface2; border.color: theme.line
        Text { anchors.centerIn: parent; text: "−"; color: theme.text; font.pixelSize: 20; font.bold: true }
       }
       up.indicator: Rectangle {
        x: parent.width - width; width: 44; height: parent.height; radius: 6
        color: mountSpin.up.pressed ? theme.surface : theme.surface2; border.color: theme.line
        Text { anchors.centerIn: parent; text: "+"; color: theme.text; font.pixelSize: 20; font.bold: true }
       }
      }
      Button {
       objectName: "starlinkMountAuto"
       visible: skyBody.mount.source === "manual"
       flat: true; text: "Визначати автоматично"
       onClicked: starlinkDish.clearMountAngle()
      }
     }
     // «Скинути мапу неба» stands by the map itself (owner 2026-12-15), not among the commands.
     StarlinkControls { mode: "sky"; Layout.fillWidth: true }
    }
   }
  }

  // Commands: folded, dangerous ones red and asked first (owner 2026-12-15).
  StarlinkControls { Layout.fillWidth: true }

  // Everything else the dish reports, the PC's own dish and the router's devices (owner 2026-12-15: folded).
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
    spacing: 6
    property bool open: false
    Text {
     objectName: "starlinkFactsToggle"
     text: factsColumn.open ? "▾ Для діагностики" : "▸ Для діагностики"
     color: theme.accent; font.pixelSize: 15; font.bold: true
     TapHandler { onTapped: factsColumn.open = !factsColumn.open }
     HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
    ColumnLayout {
     visible: factsColumn.open
     Layout.fillWidth: true
     spacing: 8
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
    Text { text: "Антена біля ПК"; color: theme.textDim; font.pixelSize: 14 }
    Text {
     objectName: "starlinkGroundState"
     readonly property var g: root.ground.status || ({})
     text: root.ground.available ? g.stateText + " · затримка " + g.latencyMs + " мс · втрати " + String(g.dropPct).replace(".", ",") + "%" : (root.ground.reason || "читаю…")
     color: root.ground.available ? theme.text : theme.textDim; font.pixelSize: 15; font.bold: root.ground.available; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }
  // The dish's way back: shown step by step, as the dish reports it.
  Rectangle {
   objectName: "starlinkPath"
   // Only once the dish has answered at least once: before that there is no path to show.
   visible: root.pathStep < 3 && (starlinkDish.available || ground.available || Object.keys(starlinkDish.status || {}).length > 0)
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
      Text { anchors.verticalCenter: parent.verticalCenter; text: modelData; color: index === root.pathStep ? theme.text : theme.textDim; font.pixelSize: 14; font.bold: index === root.pathStep }
      Text { anchors.verticalCenter: parent.verticalCenter; visible: index < 3; text: "→"; color: theme.textFaint; font.pixelSize: 14 }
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
      Text { text: modelData.name; color: theme.text; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
      Text { text: modelData.ip; color: theme.textDim; font.pixelSize: 14; font.features: {"tnum": 1} }
      Text { text: modelData.via + (modelData.signalDbm !== null && modelData.signalDbm !== undefined ? " · " + modelData.signalDbm + " дБм" : ""); color: theme.textDim; font.pixelSize: 14 }
     }
    }
   }
  }
    Repeater {
     model: factsColumn.open ? root.facts2 : []
     ColumnLayout {
      required property var modelData
      Layout.fillWidth: true
      spacing: 2
      Text { text: modelData.group; color: theme.textDim; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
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
         Text { text: modelData[0]; color: theme.textDim; font.pixelSize: 14; Layout.fillWidth: true; elide: Text.ElideRight }
         Text { text: modelData[1]; color: theme.text; font.pixelSize: 14; font.bold: true; font.features: {"tnum": 1} }
        }
       }
      }
     }
    }
    }
   }
  }

 }
}
}
