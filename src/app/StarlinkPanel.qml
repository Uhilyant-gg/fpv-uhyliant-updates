import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Starlink in the approved design (owner 2026-12-15, docs/design/windows-concept/3-starlink-full.html): the dish on the
// drone (or the one next to the PC) — the verdict, eight numbers, four charts of the last 15 minutes, then the cards:
// sky map, position of the dish, state, power and settings, the way to the internet, the dish's commands, the outages
// and «Для діагностики». Commands only through the buttons of StarlinkControls (M11, M12, M15, M18, M20–M24), each
// pressed by the pilot and asked first. The data comes from starlinkDish (Python: the dish's own gRPC status and
// history, read in its worker thread); nothing here reads a file or the network.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()

 readonly property string deviceId: devicesModel.activeId
 readonly property var telemetry: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? (telemetryRuntime.fields || ({})) : ({})
 onVisibleChanged: {
  if (visible && typeof starlinkDish.refreshSkyMap === "function") starlinkDish.refreshSkyMap()
  if (typeof starlinkDish.setMenuOpen === "function") starlinkDish.setMenuOpen(visible)
 }
 Component.onCompleted: if (visible && typeof starlinkDish.setMenuOpen === "function") starlinkDish.setMenuOpen(true)
 Component.onDestruction: if (typeof starlinkDish.setMenuOpen === "function") starlinkDish.setMenuOpen(false)
 readonly property var ground: starlinkDish.ground || ({})
 readonly property var det: starlinkDish.details || ({})
 readonly property var cfg: (det.config || ({}))
 // What the dish reports; «—» when the dish does not say (never guessed).
 readonly property var st: starlinkDish.available ? (starlinkDish.status || ({})) : (ground.available ? (ground.status || ({})) : ({}))
 readonly property var pos: starlinkDish.position || ({})
 readonly property var qual: starlinkDish.quality || ({})
 readonly property var hist: starlinkDish.chartHistory || ({})
 readonly property var dishPower: det.power || ({})
 // Another station flies the drone and reads its dish: no data here is no fault.
 readonly property bool elsewhere: !dishUp && starlinkDish.elsewhere === true
 readonly property bool dishUp: starlinkDish.available === true || ground.available === true
 function mins(s) { return s === undefined || s === null ? "—" : (s >= 3600 ? Math.floor(s / 3600) + " год " + Math.floor(s % 3600 / 60) + " хв" : Math.round(s / 60) + " хв") }
 function num(v, digits) { return v === undefined || v === null || !isFinite(Number(v)) ? "—" : theme.winNum(Number(v), digits || 0) }
 // 2 → «2», 3.1 → «3,1».
 function pct(v) { return v === undefined || v === null || !isFinite(Number(v)) ? "—" : num(v, Math.abs(v - Math.round(v)) < 0.05 ? 0 : 1) }
 function speed(v) { return v === undefined || v === null || !isFinite(Number(v)) ? "—" : num(v, v < 10 && Math.abs(v - Math.round(v)) >= 0.05 ? 1 : 0) }
 function known(v) { return v !== undefined && v !== null }
 function shortCause(t) { return String(t).replace(/\s*\([^)]*\)/g, "") }

 // --- the dish's own path back to the network ---------------------------------------------------------------------
 readonly property int pathStep: {
  if (!dishUp) return 0
  var t = root.st.stateText
  return t === "завантажується" ? 1 : (t === "шукає супутник" ? 2 : (t === "на зв’язку" ? 3 : -1))
 }
 readonly property var dishAlerts: dishUp ? (st.alerts || []) : []
 function hot(a) { return a.indexOf("перегрі") >= 0 || a.indexOf("гаряч") >= 0 }
 readonly property var heatAlerts: dishAlerts.filter(function (a) { return root.hot(a) })
 readonly property bool shutOff: dishAlerts.some(function (a) { return a.indexOf("вимкнулась") >= 0 })
 readonly property bool water: dishAlerts.some(function (a) { return a.indexOf("вода") >= 0 })
 readonly property bool lowQuality: qual.pct !== undefined && qual.pct < 70
 readonly property bool slow: dishAlerts.some(function (a) { return a.indexOf("швидкість знижена") >= 0 })
 // The ban from the update gate (starlink_safety): the verdict says it first, never «летіти можна» under it.
 readonly property var safety: starlinkDish.safety || ({})
 readonly property bool banned: dishUp && safety.blocked === true
 readonly property string statusLevel: elsewhere ? "unknown" : !dishUp ? "problem" : (banned ? (safety.reason === "faulted" ? "problem" : (safety.reason === "reboot-required" ? "attention" : "busy")) : (pathStep !== 3 ? "attention" : (shutOff || water || (qual.pct !== undefined && qual.pct < 40) ? "problem" : (dishAlerts.length > 0 || st.currentlyObstructed || lowQuality || selfFailed ? "attention" : "ready"))))
 // «На зв’язку · антена гаряча, швидкість знижена»: the state, then why.
 readonly property string statusText: {
  if (elsewhere) return starlinkDish.reason
  if (!dishUp) return "Антена не відповідає · " + (starlinkDish.reason || "дані ще не отримано")
  var head = pathStep === 3 ? "На зв’язку" : (st.stateText ? st.stateText.charAt(0).toUpperCase() + st.stateText.slice(1) : "Стан невідомий")
  var why = dishAlerts.slice()
  if (st.currentlyObstructed) why.push("зараз перешкода в небі")
  if (selfFailed) why.push("самоперевірка не пройшла")
  if (lowQuality && why.length === 0) why.push("якість зв’язку низька")
  return why.length > 0 ? head + " · " + why.join(", ") : head
 }
 // One short line: what to do.
 readonly property string adviceText: {
  if (elsewhere) return "Робити нічого не треба: ви лише дивитесь політ."
  if (!dishUp) return "Перевірте живлення і кабель антени; станція підключається сама."
  if (banned) return safety.reason === "faulted" ? "Оновлення не вдалося: на землі перезапустіть антену в «Керування антеною»."
                   : (safety.reason === "reboot-required" ? "Потрібен перезапуск антени: зробіть його на землі." : "Зачекайте: антена впорається сама. ARM заборонено, поки вона не стабілізується.")
  if (pathStep !== 3) return "Антена шукає зв’язок. Зачекайте: станція підключиться сама."
  if (shutOff) return "Літати не варто: антена вимкнулась від перегріву. Дайте їй охолонути."
  if (water) return "Літати не варто: у приладі вода. Огляньте антену на землі."
  if (heatAlerts.length > 0) return "Летіти можна. Дайте антені охолонути: тінь, обдув, менше навантаження."
  if (st.currentlyObstructed) return "Небо закрите: змініть напрям польоту або наберіть висоту."
  if (lowQuality) return "Зв’язок слабкий: тримайтеся ближче або піднімайтеся вище."
  if (selfFailed) return "Летіти можна. Самоперевірка антени не пройшла: огляньте антену на землі."
  return "Усе гаразд, летіти можна."
 }

 // --- the verdict («Антена на зв’язку · летіти можна» / «Небо чисте · кут до носа 35° · самоперевірка пройдена») -----
 readonly property var mount: starlinkDish.mount || ({})
 readonly property real obstructed: st.obstructedPct === undefined ? -1 : st.obstructedPct
 readonly property bool selfFailed: det.selfTest === "failed"
 readonly property string verdictTitle: {
  if (elsewhere) return "Антену дрона видно станції, що керує"
  if (!dishUp) return "Антена не відповідає"
  if (banned) return (safety.text || "Антена оновлюється") + " · ARM заборонено"
  if (pathStep !== 3) return "Антена: " + (st.stateText || "стан невідомий")
  return "Антена на зв’язку · " + (statusLevel === "problem" ? "літати не варто" : "летіти можна")
 }
 readonly property string skyWord: !dishUp || obstructed < 0 ? "" : (st.currentlyObstructed ? "небо закрите зараз" : (obstructed >= 15 ? "небо закрите на " + pct(obstructed) + " %" : (obstructed >= 5 ? "небо частково закрите" : "небо чисте")))
 readonly property string verdictLine: {
  if (elsewhere) return adviceText
  if (!dishUp) return (starlinkDish.reason || "дані ще не отримано") + " · станція підключається сама"
  if (banned || pathStep !== 3) return adviceText
  var parts = []
  if (dishAlerts.length > 0) parts.push(dishAlerts.join(", "))
  if (skyWord !== "") parts.push(skyWord)
  if (mount.angle !== undefined && mount.angle >= 0) parts.push("кут до носа " + mount.angle + "°")
  if (selfFailed) parts.push("самоперевірка: помилка")
  else if (det.selfTest === "passed") parts.push("самоперевірка пройдена")
  if (parts.length === 0) return adviceText
  var line = parts.join(" · ")
  return line.charAt(0).toUpperCase() + line.slice(1)
 }

 // --- the eight numbers ------------------------------------------------------------------------------------------------
 function lastNumber(list) { if (!list) return undefined; for (var i = list.length - 1; i >= 0; i--) if (list[i] !== null && list[i] !== undefined) return list[i]; return undefined }
 readonly property var powerNow: dishPower.nowW ? dishPower.nowW : lastNumber(hist.power)
 readonly property string tempWord: !dishUp ? "—" : (shutOff ? "перегрів" : (heatAlerts.length > 0 ? "гаряча" : "норма"))
 readonly property var tiles: [
  {obj: "starlinkBigQuality", valueObj: "starlinkQualityPct", label: "Якість", value: qual.pct === undefined ? "—" : qual.pct, unit: "%", level: qual.pct !== undefined && qual.pct < 70 ? "bad" : ""},
  {obj: "starlinkBigLatency", valueObj: "starlinkBigValueLatency", label: "Затримка антени", value: dishUp && st.latencyMs !== undefined ? st.latencyMs : "—", unit: "мс", level: dishUp && st.latencyMs >= 150 ? "bad" : ""},
  {obj: "starlinkBigLoss", valueObj: "starlinkBigValueLoss", label: "Втрати", value: dishUp ? pct(st.dropPct) : "—", unit: "%", level: dishUp && st.dropPct >= 5 ? "bad" : ""},
  {obj: "starlinkBigOutages", valueObj: "starlinkBigValueOutages", label: "Обриви", value: dishUp ? String(starlinkDish.flightOutages || 0) : "—", unit: "за політ", level: dishUp && starlinkDish.flightOutages > 2 ? "bad" : ""},
  {obj: "starlinkBigDown", valueObj: "starlinkBigValueDown", label: "Вниз", value: dishUp ? speed(st.downMbps) : "—", unit: "Мбіт/с"},
  {obj: "starlinkBigUp", valueObj: "starlinkBigValueUp", label: "Вгору", value: dishUp ? speed(st.upMbps) : "—", unit: "Мбіт/с"},
  // The dish does not say its temperature in °C: only whether it is hot (an alert) — the word instead of the number.
  {obj: "starlinkBigTemp", valueObj: "starlinkBigValueTemp", label: "Температура", value: tempWord, unit: tempWord === "—" ? "°C" : "", level: shutOff ? "bad" : ""},
  {obj: "starlinkBigPower", valueObj: "starlinkBigValuePower", label: "Живлення", value: dishUp && powerNow !== undefined ? powerNow : "—", unit: "Вт"}
 ]

 // --- the charts (15 minutes, 5-s points from the dish's own history) -----------------------------------------------
 readonly property var qualityValues: hist.quality && hist.quality.length ? hist.quality : (qual.series || []).map(function (p) { return p.q || 0 })
 readonly property var lostValues: hist.lost || []

 // --- the cards ------------------------------------------------------------------------------------------------------
 // The sky map's numbers.
 readonly property var sky: starlinkDish.skyMap || ({})
 readonly property real skyFilled: {
  var rows = sky.rows || 0, cols = sky.cols || 0, cells = sky.snr || []
  if (rows <= 0 || cols <= 0) return -1
  var r = Math.min(rows, cols) / 2, seen = 0, total = 0
  for (var y = 0; y < rows; y++) for (var x = 0; x < cols; x++) {
   var dx = x + 0.5 - cols / 2, dy = y + 0.5 - rows / 2
   if (dx * dx + dy * dy > r * r) continue
   total++
   if (cells[y * cols + x] >= 0) seen++
  }
  return total > 0 ? Math.round(100 * seen / total) : -1
 }
 readonly property string skyState: !dishUp || obstructed < 0 ? "" : (st.currentlyObstructed ? "перешкода зараз" : (obstructed >= 15 ? "небо закрите" : (obstructed >= 5 ? "небо частково закрите" : "небо чисте")))
 readonly property string skyLevel: !dishUp || obstructed < 0 ? "off" : (st.currentlyObstructed || obstructed >= 15 ? "bad" : (obstructed >= 5 ? "warn" : "ok"))
 readonly property string mountText: mount.angle === undefined || mount.angle < 0 ? "не визначено · " + (mount.samples || 0) + " з " + (mount.needed || 40)
                                     : mount.angle + "° · " + (mount.source === "manual" ? "вручну" : "автоматично")
 // «Кут до носа» is the dish's heading less the drone's, both clockwise: a plus angle is the dish turned to the
 // right of the nose (starlink_mount.drone_heading_from_dish). -1: not known.
 readonly property int mountTurn: mount.angle === undefined || mount.angle < 0 ? -1 : Math.round(mount.angle) % 360
 readonly property string mountWords: mountTurn < 0 ? "Поворот Starlink ще не визначено"
                                      : mountTurn === 0 ? "Starlink дивиться по носу дрона"
                                      : mountTurn === 180 ? "Starlink повернутий на 180° — назад, до хвоста"
                                      : mountTurn < 180 ? "Starlink повернутий на " + mountTurn + "° праворуч від носа"
                                      : "Starlink повернутий на " + (360 - mountTurn) + "° ліворуч від носа"
 // Whether there are coordinates and where from: not the same as the dish's GPS fix.
 readonly property var posState: starlinkDish.positionState || ({})
 readonly property string gpsSatsText: !known(st.gpsSats) ? "—" : st.gpsSats + (st.gpsInhibited ? " · GPS вимкнено («Ігнорувати GPS»)" : (st.gpsValid === false ? " · без фіксу" : ""))
 readonly property string confidence: pos.sigmaM === undefined ? "—" : (pos.sigmaM <= 10 ? "висока" : (pos.sigmaM <= 30 ? "середня" : "низька"))
 readonly property var attitudeRows: [
  {k: "Азимут", v: starlinkDish.dishHeading === undefined || starlinkDish.dishHeading < 0 ? "—" : num(starlinkDish.dishHeading) + "°"},
  {k: "Кут над горизонтом", v: known(st.elevationDeg) ? num(st.elevationDeg) + "°" : "—"},
  {k: "Нахил", v: known(st.tiltDeg) ? num(st.tiltDeg) + "°" : "—"},
  {k: "Тангаж / крен", v: known(st.dishPitchDeg) && known(st.dishRollDeg) ? num(st.dishPitchDeg) + "° / " + num(st.dishRollDeg) + "°" : "—"},
  {k: "Курс дрона", v: starlinkDish.droneHeading === undefined || starlinkDish.droneHeading < 0 ? "—" : num(starlinkDish.droneHeading) + "° · з антени"}
 ]
 readonly property var positionRows: [
  {k: "Координати", v: pos.lat === undefined ? "—" : Number(pos.lat).toFixed(4).replace(".", ",") + ", " + Number(pos.lon).toFixed(4).replace(".", ",")},
  {k: "Висота", v: known(pos.alt) ? num(pos.alt) + " м" : "—"},
  {k: "Точність", v: pos.sigmaM === undefined ? "—" : "±" + num(pos.sigmaM, pos.sigmaM < 1 ? 1 : 0) + " м"},
  {k: "Джерело", v: posState.source || "—"},
  {k: "Супутники GPS", v: gpsSatsText},
  {k: "Впевненість", v: confidence}
 ]
 readonly property var lastOutage: (starlinkDish.events || []).filter(function (e) { return e.kind === "outage" })[0]
 readonly property string selfTestWord: selfFailed ? "не пройшла" + (det.selfTestText && det.selfTestText.indexOf(": ") > 0 ? " (" + det.selfTestText.split(": ")[1] + ")" : "") : (det.selfTest === "passed" ? "пройдена" : (det.selfTestText || "—"))
 readonly property string stateWord: !dishUp ? "" : (statusLevel === "ready" ? "усе гаразд" : (statusLevel === "problem" ? "є проблема" : (statusLevel === "busy" ? "в процесі" : "є зауваження")))
 readonly property var stateRows: [
  {k: "Самоперевірка", v: selfTestWord, level: selfFailed ? "warn" : ""},
  {k: "Сигнал", v: st.snrAboveNoise === undefined ? "—" : (st.snrPersistentlyLow ? "довго слабкий" : (st.snrAboveNoise ? "добрий" : "слабкий")), level: st.snrAboveNoise === false ? "warn" : ""},
  {k: "Перегрів", v: !dishUp ? "—" : (shutOff ? "вимкнулась" : (heatAlerts.length > 0 ? "так" : "ні")), level: shutOff ? "bad" : (heatAlerts.length > 0 ? "warn" : "")},
  {k: "Обмеження швидкості", v: det.speedLimited ? det.speedLimited : (dishUp ? (slow ? "так" : "ні") : "—"), level: det.speedLimited || slow ? "warn" : ""},
  {k: "Час роботи", v: mins(det.uptimeS)},
  {k: "Перезапусків усього", v: known(det.bootcount) ? String(det.bootcount) : "—"},
  {k: "Останній обрив", v: lastOutage ? String(lastOutage.time).slice(0, 5) + " · " + (lastOutage.ongoing ? "триває" : num(lastOutage.seconds, lastOutage.seconds < 10 ? 1 : 0) + " с") : (dishUp ? "немає" : "—")}
 ]
 readonly property var energyRows: [
  {k: "Енергозбереження", v: cfg.powerSave === undefined ? "—" : (cfg.powerSave ? "з " + cfg.powerSaveFrom + ", " + mins(cfg.powerSaveMinutes * 60) : "вимкнено")},
  {k: "Вимкнення без живлення", v: cfg.autoOffNoPower === undefined ? "—" : (cfg.autoOffNoPower ? "через " + mins(cfg.autoOffNoPowerS) : "ні")},
  {k: "Вимкнення без супутників", v: cfg.autoOffNoSats === undefined ? "—" : (cfg.autoOffNoSats ? "через " + mins(cfg.autoOffNoSatsS) : "ні")},
  {k: "Танення снігу", v: cfg.snowMelt || "—"},
  {k: "Година оновлення ПЗ", v: cfg.updateHour === undefined ? "—" : String(cfg.updateHour).padStart(2, "0") + ":00"}
 ]
 // What the dish tells of the way to the internet: only the ping to Starlink's own station. The hops and the public
 // address are not in its status, so no rows for them (owner 2026-12-16).
 readonly property var routeRows: [
  {k: "Пінг до станції Starlink", v: dishUp && st.latencyMs !== undefined ? "~" + st.latencyMs + " мс" : "—"}
 ]
 readonly property var clientList: starlinkDish.clients || []
 readonly property string nearPc: ground.read === true && !ground.same
                                  ? (ground.available ? (ground.status.stateText + " · затримка " + ground.status.latencyMs + " мс · втрати " + pct(ground.status.dropPct) + " %") : (ground.reason || "читаю…")) : "немає"
 readonly property var diagRows: [
  {k: "Модель / апаратна версія", v: det.hardware ? (/mini/i.test(det.hardware) ? "Starlink Mini · " : "") + det.hardware : "—"},
  {k: "Версія ПЗ", v: det.software || st.software || "—"},
  {k: "Оновлення", v: st.softwareUpdateText ? st.softwareUpdateText + (st.softwareUpdateState === 2 || st.softwareUpdateState === 3 || st.softwareUpdateState === 4 ? " · " + num(st.softwareUpdateProgress) + "%" : "") + (st.updateRequiresReboot ? " · потрібен перезапуск" : "") : "—"},
  {k: "ID антени", v: det.dishId || "—"},
  // The dish's own address (192.168.100.1 is the dish, not the router) and its cable to the router (2.1.32 bench).
  {k: "Адреса антени", v: dishUp ? "192.168.100.1" : "—", obj: "starlinkDishAddress"},
  {k: "Кабель до роутера", v: dishUp && st.ethSpeedMbps ? st.ethSpeedMbps + " Мбіт/с" : "—", obj: "starlinkDishCable"},
  {k: "Пристрої на роутері Starlink", v: clientList.length > 0 ? clientList.length + ": " + clientList.slice(0, 3).map(function (c) { return c.name }).join(", ") : "—", obj: "starlinkClients"},
  {k: "Антена біля ПК", v: nearPc, obj: "starlinkGroundState"}
 ]
 readonly property var eventRows: (starlinkDish.events || []).slice(0, 12).map(function (e) {
  return {time: e.time, text: (root.ground.read === true && !root.ground.same ? e.side + ": " : "") + root.shortCause(e.text) + (e.ongoing ? " · триває" : (e.seconds > 0 ? " · " + String(e.seconds).replace(".", ",") + " с" : "")),
          level: e.kind === "outage" ? "warn" : ""}
 })
 readonly property string modelName: /mini/i.test(det.hardware || "") ? " · Mini" : ""
 readonly property string sideName: (det.side === "ground" || (!starlinkDish.available && ground.available)) ? "антена біля ПК" : "антена на дроні"

 // «Скопіювати звіт».
 function reportText() {
  var lines = ["Starlink · " + root.verdictTitle + (root.verdictLine ? " — " + root.verdictLine : "")]
  for (var i = 0; i < root.tiles.length; i++) lines.push(root.tiles[i].label + ": " + root.tiles[i].value + (root.tiles[i].unit ? " " + root.tiles[i].unit : ""))
  var groups = [["Положення антени", root.attitudeRows], ["Позиція", root.positionRows], ["Стан", root.stateRows], ["Енергія і налаштування", root.energyRows],
                ["Маршрут інтернету", root.routeRows], ["Для діагностики", root.diagRows]]
  for (var g = 0; g < groups.length; g++) {
   lines.push("")
   lines.push(groups[g][0])
   for (var j = 0; j < groups[g][1].length; j++) lines.push("  " + groups[g][1][j].k + ": " + groups[g][1][j].v)
  }
  lines.push("")
  lines.push("Події")
  for (i = 0; i < root.eventRows.length; i++) lines.push("  " + root.eventRows[i].time + " " + root.eventRows[i].text)
  return lines.join("\n")
 }
 TextEdit { id: clip; visible: false }
 Timer { id: copied; interval: 2500 }

 // The sheet is as tall as its content (the sheet adds its own margins).
 readonly property real fitHeight: header.height + 8 + content.implicitHeight

 // A card of the grid: icon · title · a short state at the right, then what is put inside.
 component CardTitle: RowLayout {
  id: title
  property string icon: ""
  property string title: ""
  property string state: ""
  property string stateLevel: "ok"
  Theme { id: ct }
  Layout.fillWidth: true
  spacing: 6
  Icon { name: title.icon; size: 18; color: ct.winText2 }
  PlainText { text: title.title; color: ct.winText; font.family: ct.font; font.pixelSize: 14; font.weight: Font.DemiBold }
  Item { Layout.fillWidth: true }
  PlainText { visible: title.state !== ""; text: title.state; color: ct.winTextOf(title.stateLevel); font.family: ct.font; font.pixelSize: 13 }
 }
 component Card: Rectangle {
  id: card
  property string icon: ""
  property string title: ""
  property string state: ""
  property string stateLevel: "ok"
  default property alias body: bodyColumn.data
  Theme { id: ct }
  Layout.fillWidth: true
  Layout.fillHeight: true
  Layout.preferredWidth: 10
  implicitHeight: bodyColumn.implicitHeight + 16
  radius: 10
  color: "transparent"
  border.width: 1
  border.color: ct.winBorder
  ColumnLayout {
   id: bodyColumn
   anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
   anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.topMargin: 8
   spacing: 4
   CardTitle { icon: card.icon; title: card.title; state: card.state; stateLevel: card.stateLevel }
  }
 }

 // The title and × stand still; only the content under them scrolls (owner 2.1.14).
 WindowHeader {
  id: header
  objectName: "starlinkHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  icon: "satellite"
  title: "Starlink"
  titleName: "starlinkTitle"
  subtitle: root.sideName + root.modelName
  closeName: "closeStarlink"
  pad: 12
  onCloseRequested: root.closeRequested()
 }
 // «Керування антеною» brought into view (the message «Starlink: потрібен перезапуск» was clicked).
 function showControls() {
  var flick = scroll.contentItem
  if (!flick || !controlsCard.visible) return
  var y = controlsCard.mapToItem(content, 0, 0).y
  flick.contentY = Math.max(0, Math.min(y - 8, content.height - flick.height))
 }
 ScrollView {
  id: scroll
  objectName: "starlinkScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 8
  contentWidth: width - theme.scrollGutter
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
  // Stays while something is below the fold, as in the camera's ⚙.
  ScrollBar.vertical.policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
  // The wheel stops at the end: no empty band under «Скопіювати звіт» that springs back (2.1.32 bench).
  Component.onCompleted: if (scroll.contentItem && scroll.contentItem.boundsBehavior !== undefined) scroll.contentItem.boundsBehavior = Flickable.StopAtBounds
  ColumnLayout {
   id: content
   width: scroll.width - theme.scrollGutter // scroll.width, never availableWidth: the bar showing must not change the width (a wrap → height → bar loop hung 2.1.26)
   spacing: 8
   readonly property int cols: width >= 500 ? 2 : 1

   // The verdict: the state of the dish and what it means for the flight.
   VerdictCard {
    objectName: "starlinkStatus"
    level: root.statusLevel
    title: root.verdictTitle
    text: root.verdictLine
    titleName: "starlinkState"
    textName: "starlinkAdvice"
   }

   MetricTiles { objectName: "starlinkBigNumbers"; cols: content.cols === 2 ? 4 : 2; items: root.tiles }

   // Four charts of the last 15 minutes.
   GridLayout {
    columns: content.cols
    columnSpacing: 10; rowSpacing: 10
    Layout.fillWidth: true
    UnifiedChart { id: qualityChart; statsBelow: qualityChart.crowded || latencyChart.crowded; objectName: "starlinkChartQuality"; Layout.preferredWidth: 10; title: "Якість"; unit: "%"; values: root.qualityValues; lost: root.lostValues; threshold: 80; inverted: true; low: 0; high: 100; capacity: 180 }
    UnifiedChart { id: latencyChart; statsBelow: qualityChart.crowded || latencyChart.crowded; objectName: "starlinkChartLatency"; Layout.preferredWidth: 10; title: "Затримка антени"; unit: "мс"; values: root.hist.latency || []; lost: root.lostValues; threshold: 60; low: 0; capacity: 180 }
    // No threshold on the download: it is what is being received, little by nature (the video goes up).
    UnifiedChart { id: downChart; statsBelow: downChart.crowded || upChart.crowded; objectName: "starlinkChartDown"; Layout.preferredWidth: 10; title: "Швидкість вниз"; unit: "Мбіт/с"; values: root.hist.down || []; lost: root.lostValues; low: 0; decimals: 1; capacity: 180 }
    // The drone's upload carries the video: under 1 Мбіт/с the picture is weak. The PC's own dish sends only control.
    UnifiedChart { id: upChart; statsBelow: downChart.crowded || upChart.crowded; objectName: "starlinkChartUp"; Layout.preferredWidth: 10; title: "Швидкість вгору"; unit: "Мбіт/с"; values: root.hist.up || []; lost: root.lostValues; threshold: root.sideName === "антена на дроні" ? 1 : NaN; inverted: true; low: 0; decimals: 1; capacity: 180 }
   }

   GridLayout {
    columns: content.cols
    columnSpacing: 10; rowSpacing: 10
    Layout.fillWidth: true

    // The sky map: where the dish hears the satellites and where something blocks them.
    Card {
     id: skyCard
     objectName: "starlinkSkyMap"
     icon: "radar"; title: "Мапа неба"; state: root.skyState; stateLevel: root.skyLevel
     readonly property var reset: starlinkDish.skyReset || ({})
     ColumnLayout {
      id: skyBody
      objectName: "starlinkSkyBody"
      Layout.fillWidth: true
      spacing: 6
      // The map stands still (owner): the drone in the middle, nose up, and the dish turned around it.
      Item {
       id: skyMapView
       Layout.fillWidth: true
       Layout.preferredHeight: 216
       readonly property real cx: width / 2
       readonly property real cy: height / 2
      Canvas {
       id: skyCanvas
       objectName: "starlinkSkyCanvas"
       anchors.centerIn: parent
       width: 216; height: 216
       property var skyData: root.sky
       // The dish's map is turned by the mount angle (clockwise, as the angle is measured), so the drone's nose is up
       // (owner, 2026-12-02). With north up (newer firmware says so) it turns by the drone's heading. -1: not known.
       readonly property int mountAngle: root.mount.angle === undefined ? -1 : root.mount.angle
       readonly property real droneHeading: starlinkDish.droneHeading === undefined ? -1 : starlinkDish.droneHeading
       property int angle: (skyData.frame === 1) ? (droneHeading >= 0 ? Math.round(droneHeading) : -1) : mountAngle
       // Degrees clockwise from the nose where the map's own top is drawn.
       readonly property int turn: skyData.frame === 1 ? -angle : angle
       onSkyDataChanged: requestPaint()
       onAngleChanged: requestPaint()
       onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        var r = 104, cx = 108, cy = 108
        ctx.fillStyle = theme.winTile
        ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill()
        var rows = skyData.rows || 0, cols = skyData.cols || 0, cells = skyData.snr || []
        if (rows > 0 && cols > 0) {
         ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, r - 1, 0, Math.PI * 2); ctx.clip()
         ctx.translate(cx, cy)
         if (angle >= 0) ctx.rotate(turn * Math.PI / 180)
         ctx.translate(-r, -r)
         var n = 2 * r, cw = n / cols, ch = n / rows
         for (var y = 0; y < rows; y++) for (var x = 0; x < cols; x++) {
          var v = cells[y * cols + x]
          if (v === undefined || v < 0) continue
          // Clear sky green, in between amber, blocked red.
          ctx.globalAlpha = v >= 0.7 ? 0.4 : 0.9
          ctx.fillStyle = v >= 0.7 ? theme.winOkFill : (v >= 0.35 ? theme.winWarnFill : theme.winBadFill)
          ctx.fillRect(x * cw, y * ch, Math.ceil(cw), Math.ceil(ch))
         }
         ctx.restore()
        }
        ctx.globalAlpha = 1
        ctx.lineWidth = 1
        ctx.strokeStyle = theme.winBorderStrong
        ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke()
        ctx.strokeStyle = theme.winBorder
        ctx.beginPath(); ctx.arc(cx, cy, 69, 0, Math.PI * 2); ctx.stroke()
        ctx.beginPath(); ctx.arc(cx, cy, 35, 0, Math.PI * 2); ctx.stroke()
        // The drone from above, nose up: four arms with rotors, the body, the pointed nose.
        ctx.strokeStyle = theme.winText
        ctx.fillStyle = theme.winText
        ctx.lineWidth = 3
        ctx.beginPath()
        ctx.moveTo(cx - 17, cy - 15); ctx.lineTo(cx + 17, cy + 17)
        ctx.moveTo(cx + 17, cy - 15); ctx.lineTo(cx - 17, cy + 17)
        ctx.stroke()
        ctx.lineWidth = 1.5
        var rotors = [[-17, -15], [17, -15], [-17, 17], [17, 17]]
        for (var i = 0; i < rotors.length; i++) { ctx.beginPath(); ctx.arc(cx + rotors[i][0], cy + rotors[i][1], 9, 0, Math.PI * 2); ctx.stroke() }
        ctx.beginPath()
        ctx.moveTo(cx, cy - 20); ctx.lineTo(cx + 7, cy - 8); ctx.lineTo(cx + 7, cy + 13); ctx.lineTo(cx - 7, cy + 13); ctx.lineTo(cx - 7, cy - 8)
        ctx.closePath(); ctx.fill()
       }
      }
       // The dish and where it looks: turned around the drone by «Кут до носа», clockwise from the nose.
       Item {
        id: dishArrow
        objectName: "starlinkDishArrow"
        visible: root.mountTurn >= 0
        x: skyMapView.cx; y: skyMapView.cy
        rotation: root.mountTurn < 0 ? 0 : root.mountTurn
        transformOrigin: Item.TopLeft
        Rectangle { x: -13; y: -41; width: 26; height: 11; radius: 2; color: theme.winWarnFill; border.width: 1; border.color: theme.winText }
        Rectangle { x: -1.5; y: -68; width: 3; height: 27; color: theme.winWarnFill }
        Canvas {
         x: -7; y: -78; width: 14; height: 12
         onPaint: {
          var c = getContext("2d")
          c.reset()
          c.fillStyle = theme.winWarnFill
          c.beginPath(); c.moveTo(7, 0); c.lineTo(14, 12); c.lineTo(0, 12); c.closePath(); c.fill()
         }
        }
       }
       // Its name beside the arrow's tip: to the side when the arrow is upright, above it when it lies flat.
       Rectangle {
        id: dishLabel
        visible: root.mountTurn >= 0
        readonly property real rad: (root.mountTurn < 0 ? 0 : root.mountTurn) * Math.PI / 180
        readonly property real tipX: skyMapView.cx + 70 * Math.sin(rad)
        readonly property real tipY: skyMapView.cy - 70 * Math.cos(rad)
        readonly property bool flat: Math.abs(Math.sin(rad)) > 0.8
        width: dishLabelText.implicitWidth + 8; height: dishLabelText.implicitHeight + 4
        radius: 4; color: theme.winTile; opacity: 0.92
        x: Math.max(0, Math.min(skyMapView.width - width, flat ? tipX - width / 2 : (Math.sin(rad) >= -0.01 ? tipX + 10 : tipX - width - 10)))
        y: Math.max(0, Math.min(skyMapView.height - height, flat ? tipY - height - 9 : tipY - height / 2))
        PlainText {
         id: dishLabelText
         objectName: "starlinkDishLabel"
         anchors.centerIn: parent
         text: "Starlink\nдивиться сюди"
         horizontalAlignment: Text.AlignHCenter
         color: theme.winText; font.family: theme.font; font.pixelSize: 12; font.weight: Font.DemiBold
        }
       }
       // «ніс» right above the nose; the sides at the map's edges.
       PlainText { objectName: "starlinkSkyNose"; text: "ніс"; x: skyMapView.cx - width / 2; y: 6; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
       PlainText { objectName: "starlinkSkyLeft"; text: "ліво"; x: skyMapView.cx - 100; y: skyMapView.cy + 6; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
       PlainText { objectName: "starlinkSkyRight"; text: "право"; x: skyMapView.cx + 100 - width; y: skyMapView.cy + 6; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
      }
      PlainText {
       objectName: "starlinkDishWords"
       text: root.mountWords
       Layout.fillWidth: true
       horizontalAlignment: Text.AlignHCenter
       wrapMode: Text.Wrap
       color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold
      }
      ColumnLayout {
       Layout.fillWidth: true
       spacing: 4
       KeyValueGrid {
        rows: [{k: "Заповнено", v: root.skyFilled < 0 ? "—" : root.skyFilled + " %"},
               {k: "Закрито за останній час", v: root.obstructed < 0 ? "—" : root.pct(root.obstructed) + " %"},
               {k: "Перешкода зараз", v: !root.dishUp || root.st.currentlyObstructed === undefined ? "—" : (root.st.currentlyObstructed ? "є" : "немає"), level: root.st.currentlyObstructed ? "bad" : ""},
               {k: "Кут до носа", v: root.mountText, obj: "starlinkMountText"}]
       }
       Flow {
        Layout.fillWidth: true
        spacing: 6
        // «− 35° +»: the angle of the dish to the drone's nose; a typed one wins over the one the station finds.
        Rectangle {
         id: angleBox
         objectName: "starlinkMountAngle"
         readonly property int value: root.mount.angle >= 0 ? root.mount.angle : 0
         implicitWidth: angleRow.implicitWidth + 20
         implicitHeight: angleRow.implicitHeight + 8
         radius: 8; color: "transparent"; border.width: 1; border.color: theme.winBorderStrong
         Row {
          id: angleRow
          anchors.centerIn: parent
          spacing: 6
          PlainText {
           objectName: "starlinkMountMinus"; text: "−"; color: theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold
           TapHandler { onTapped: starlinkDish.setMountAngle((angleBox.value + 359) % 360) }
           HoverHandler { cursorShape: Qt.PointingHandCursor }
          }
          PlainText { text: root.mount.angle >= 0 ? root.mount.angle + "°" : "—°"; color: theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold }
          PlainText {
           objectName: "starlinkMountPlus"; text: "+"; color: theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold
           TapHandler { onTapped: starlinkDish.setMountAngle((angleBox.value + 1) % 360) }
           HoverHandler { cursorShape: Qt.PointingHandCursor }
          }
         }
        }
        WindowButton {
         objectName: "starlinkMountAuto"
         width: Math.min(implicitWidth, parent.width)
         text: "Визначати автоматично"
         enabled: root.mount.source === "manual"
         hint: "Станція знову визначає кут сама в рівному польоті."
         onClicked: starlinkDish.clearMountAngle()
        }
        StarlinkControls { mode: "sky"; width: implicitWidth }
       }
      }
     }
     // After «Скинути»: the old map is gone at once; the dish refills it, or is told to still send the old one.
     PlainText {
      objectName: "starlinkSkyResetText"
      visible: (skyCard.reset.state || "") !== ""
      text: skyCard.reset.text || ""
      color: skyCard.reset.state === "waiting" ? theme.winText : theme.winWarnText
      font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
     Flow {
      Layout.fillWidth: true
      spacing: 8
      Repeater {
       model: [["winOkFill", "чисте"], ["winWarnFill", "слабше"], ["winBadFill", "закрито"], ["winMuted", "ще не дивилась"]]
       Row {
        required property var modelData
        spacing: 3
        Rectangle { width: 8; height: 8; radius: 4; color: theme[modelData[0]]; anchors.verticalCenter: parent.verticalCenter }
        PlainText { text: modelData[1]; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
       }
      }
     }
    }

    // Where the dish is turned and where it is.
    Card {
     icon: "compass"; title: "Положення антени"; state: ""
     KeyValueGrid { objectName: "starlinkAttitude"; rows: root.attitudeRows }
     CardTitle { Layout.topMargin: 4; icon: "map-pin"; title: "Позиція"; state: root.posState.word || ""; stateLevel: root.posState.level || "ok" }
     KeyValueGrid { objectName: "starlinkPosition"; rows: root.positionRows }
    }

    Card {
     icon: "heartbeat"; title: "Стан"; state: root.stateWord; stateLevel: root.statusLevel === "ready" ? "ok" : (root.statusLevel === "problem" ? "bad" : "warn")
     KeyValueGrid { objectName: "starlinkStateRows"; rows: root.stateRows }
    }

    Card {
     icon: "bolt"; title: "Енергія і налаштування"
     KeyValueGrid { objectName: "starlinkEnergy"; rows: root.energyRows }
    }

    // The route and under it what happened: beside the tall commands, so no empty room opens between them (owner
    // 2026-12-16). Both cards are as tall as what they hold.
    ColumnLayout {
     Layout.fillWidth: true
     Layout.preferredWidth: 10
     Layout.alignment: Qt.AlignTop
     spacing: 10
     Card {
      objectName: "starlinkRouteCard"
      Layout.fillHeight: false
      Layout.preferredWidth: -1
      icon: "route"; title: "Маршрут інтернету"
      KeyValueGrid { objectName: "starlinkRoute"; rows: root.routeRows }
     }
     // What the dishes reported during the flight.
     Card {
      objectName: "starlinkEvents"
      Layout.fillHeight: false
      Layout.preferredWidth: -1
      icon: "list"; title: "Події"
      EventsList { objectName: "starlinkEventList"; rowName: "starlinkEventRow"; rows: root.eventRows; limit: 8; visible: root.eventRows.length > 0 }
      PlainText { visible: root.eventRows.length === 0; text: root.dishUp ? "Антена обривів не повідомляла." : "Антена не відповідає."; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
    }

    // The dish's commands, each asked first (StarlinkControls).
    StarlinkControls { id: controlsCard }
   }

   // Everything else the dish reports, the PC's own dish and the router's devices.
   FoldSection {
    id: diag
    objectName: "starlinkFacts"
    framed: true
    headerName: "starlinkFactsToggle"
    title: "Для діагностики"
    heading: true
    open: true
    KeyValueGrid { objectName: "starlinkDiag"; boxed: true; rows: root.diagRows }
   }
   Flow {
    Layout.fillWidth: true
    spacing: 6
    WindowButton {
     objectName: "starlinkCopyReport"
     text: copied.running ? "Скопійовано ✓" : "Скопіювати звіт"
     onClicked: { clip.text = root.reportText(); clip.selectAll(); clip.copy(); copied.restart() }
    }
   }
  }
 }
}
