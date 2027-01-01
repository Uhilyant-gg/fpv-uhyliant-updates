import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Інструкції» from the home menu (owner, 2026-12-03; reworked 2026-12-15, «максимальна автоматизація»): each step is
// ONE action, its details sit behind «?», a small drawn schematic may stand under it. A step marked `live` has a `done`
// bound to the station's own state: the station puts ✓ on it and marks the first unfinished live step as the current one.
// «Перед польотом» is the field checklist: what the station verified ticks itself, the rest is for the pilot's hands.
// w.openInstructions(key, step) opens a guide and jumps to a step.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 readonly property bool known: typeof radioSetup !== "undefined" && radioSetup !== null
 // How the main video comes now (LowLatencyPlayer.transport): "udp", "tcp" or "" (no video) — for the UDP guide.
 property string transport: ""
 // The flight bar's inputs (videoRuntime.diagnostics, telemetryRuntime.fields): the station's own verdicts for the checklist.
 property var video: ({})
 property var telemetry: ({})
 HardwareCheck { id: hw; video: root.video; telemetry: root.telemetry }

 readonly property bool actionsKnown: typeof controllerActions !== "undefined" && controllerActions !== null
 // While the window is open: the radio as a drive is looked for, and its port is tried again sooner (steps 4 and 5).
 Component.onCompleted: { if (known) radioSetup.setWatching(true); if (actionsKnown) controllerActions.setWatching(true) }
 Component.onDestruction: { if (known) radioSetup.setWatching(false); if (actionsKnown) controllerActions.setWatching(false) }

 // What the station knows by itself (each one is false when it is not known: never a guess).
 readonly property bool dishKnown: typeof starlinkDish !== "undefined" && starlinkDish !== null
 readonly property bool agentKnown: typeof cameraAgent !== "undefined" && cameraAgent !== null
 readonly property bool radioAll: actionsKnown && controllerActions.via === "script"
 // Our script of today answers from the radio (an older one sends no sticks and has to be written anew).
 readonly property bool scriptRuns: radioAll && controllerActions.sticksKnown === true
 readonly property bool scriptThere: scriptRuns || (known && radioSetup.installed)
 readonly property bool radioSeen: typeof controllerRuntime !== "undefined" && controllerRuntime !== null && controllerRuntime.controllerName !== ""
   && !(actionsKnown && controllerActions.via === "joystick") // a gamepad is not the radio on «USB Serial»
 // Why the station did not set the radio up itself ("" = it did, or does it as soon as the radio is here as a drive):
 // only then the pilot gets the two steps on the radio, and the guide has 5 steps instead of 2.
 readonly property string radioReason: known && !radioAll ? radioSetup.settingsReason : ""
 readonly property bool radioByHand: radioReason !== ""
 readonly property bool radioStep1: scriptThere && (scriptRuns || radioByHand || radioSetup.settingsReady)
 readonly property bool cameraOk: hw.camera.level === "ok"
 readonly property bool fcOk: hw.fc.level === "ok"
 readonly property bool controlOk: agentKnown && (cameraAgent.state || ({})).level === "ok"
 readonly property bool dishOk: dishKnown && starlinkDish.available === true
 readonly property var mount: dishKnown ? (starlinkDish.mount || ({})) : ({})
 readonly property bool angleOk: mount.angle !== undefined && mount.angle >= 0
 readonly property bool powerOk: hw.power.level === "ok"
 readonly property bool recordingOk: typeof dvrRuntime !== "undefined" && dvrRuntime !== null && dvrRuntime.recording === true
 readonly property bool pcOk: typeof pcPower !== "undefined" && pcPower !== null && pcPower.level === "ok"
 // The sky map is «clear» when it has been filled and almost none of the seen cells is poor (≥ 90 % of them clear).
 readonly property bool skyOk: {
  if (!dishKnown) return false
  var cells = (starlinkDish.skyMap || ({})).snr || []
  var seen = 0, poor = 0
  for (var i = 0; i < cells.length; i++) {
   if (cells[i] >= 0) { seen++; if (cells[i] < 0.3) poor++ }
  }
  return seen >= 20 && poor <= seen * 0.1
 }
 readonly property bool pilotRole: agentKnown && cameraAgent.controlRole !== ""
 readonly property int preflightDone: (cameraOk ? 1 : 0) + (fcOk ? 1 : 0) + (radioAll ? 1 : 0) + (controlOk ? 1 : 0) + (dishOk ? 1 : 0)
   + (skyOk ? 1 : 0) + (angleOk ? 1 : 0) + (powerOk ? 1 : 0) + (recordingOk ? 1 : 0) + (pcOk ? 1 : 0)
 readonly property int preflightTotal: 10

 // The guide that is open and the step to jump to (0 = none): set by w.openInstructions(key, step).
 property string openKey: ""
 property int openStep: 0
 function openGuide(key, step) { openStep = step || 0; openKey = key }
 function scrollToItem(item) { scrollTimer.item = item; scrollTimer.restart() }
 // After the layout has folded one guide and unfolded the other.
 Timer {
  id: scrollTimer
  property Item item: null
  interval: 60
  onTriggered: {
   if (!item) return
   var flick = scroll.contentItem
   var y = item.mapToItem(flick.contentItem, 0, 0).y
   flick.contentY = Math.max(0, Math.min(y - 24, flick.contentHeight - flick.height))
  }
 }

 component Step: RowLayout {
  id: step
  property int number: 0
  property string title: ""
  property string hint: ""
  property bool done: false
  property bool live: false
  // A step the station cannot see (props, strap, area): drawn as an empty box, the pilot checks it by hand.
  property bool manual: false
  property string pic: ""
  // «Відкрити ›»: another instruction (key:step) for the step that is not done yet.
  property string goKey: ""
  property int goStep: 0
  property string goText: ""
  property bool hintOpen: false
  readonly property bool current: live && !done && parent && parent.currentNumber === number
  readonly property bool focused: parent && parent.focusNumber !== undefined && parent.focusNumber === number
  default property alias extra: extraColumn.data
  Layout.fillWidth: true
  spacing: 12
  onFocusedChanged: if (focused) { hintOpen = hint !== ""; root.scrollToItem(step) }
  Component.onCompleted: if (focused) { hintOpen = hint !== ""; root.scrollToItem(step) }
  Rectangle {
   Layout.alignment: Qt.AlignTop
   Layout.preferredWidth: 30; Layout.preferredHeight: 30; radius: step.manual ? 6 : 15
   color: step.done ? theme.ok : (step.current ? theme.accent : theme.surface2)
   border.color: step.current || step.focused ? theme.accent : theme.line; border.width: step.current || step.focused ? 2 : 1
   PlainText {
    anchors.centerIn: parent
    text: step.done ? "✓" : (step.manual ? "" : step.number)
    color: step.done || step.current ? theme.onAccent : theme.text; font.pixelSize: 15; font.bold: true
   }
  }
  ColumnLayout {
   id: extraColumn
   Layout.fillWidth: true
   spacing: 4
   RowLayout {
    Layout.fillWidth: true
    spacing: 8
    PlainText { text: step.title; color: step.done ? theme.textDim : theme.text; font.pixelSize: 15; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Button {
     visible: step.hint !== ""
     text: "?"
     checkable: true
     checked: step.hintOpen
     onClicked: step.hintOpen = !step.hintOpen
     implicitWidth: 30; implicitHeight: 30
     font.pixelSize: 15
     Accessible.name: "Подробиці"
    }
   }
   Text { visible: step.hint !== "" && step.hintOpen; text: step.hint; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true; textFormat: Text.StyledText }
   InstructionDiagram { visible: kind !== ""; kind: step.pic; Layout.preferredWidth: 380; Layout.preferredHeight: implicitHeight }
   Button {
    visible: step.goKey !== "" && !step.done
    text: step.goText !== "" ? step.goText : "Відкрити інструкцію ›"
    flat: true
    font.pixelSize: 14
    contentItem: PlainText { text: parent.text; font: parent.font; color: theme.accent; verticalAlignment: Text.AlignVCenter }
    onClicked: root.openGuide(step.goKey, step.goStep)
   }
  }
 }

 // One instruction (owner, 2026-12-03: there will be several): its title folds, a click opens it.
 component Guide: ColumnLayout {
  id: guide
  property string key: ""
  property string title: ""
  property string summary: ""
  property color summaryColor: theme.textDim
  readonly property bool open: root.openKey === key
  // Opened with no step to jump to: its title comes into view (it may stand below the window's edge).
  onOpenChanged: if (open && root.openStep === 0) root.scrollToItem(guide)
  Component.onCompleted: if (open && root.openStep === 0) root.scrollToItem(guide)
  default property alias content: guideBody.data
  Layout.fillWidth: true
  spacing: 10
  Button {
   objectName: "instructionsGuide_" + guide.key
   Layout.fillWidth: true
   onClicked: { root.openStep = 0; root.openKey = guide.open ? "" : guide.key }
   background: Rectangle { radius: 8; color: guide.open || parent.hovered ? theme.surface2 : "transparent"; border.color: guide.open ? theme.lineStrong : theme.line }
   contentItem: RowLayout {
    spacing: 10
    ColumnLayout {
     spacing: 2
     Layout.fillWidth: true
     PlainText { text: guide.title; color: theme.text; font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     PlainText { visible: text !== ""; text: guide.summary; color: guide.summaryColor; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
    PlainText { text: guide.open ? "▾" : "›"; color: theme.textDim; font.pixelSize: 18 }
   }
   padding: 12
  }
  ColumnLayout {
   id: guideBody
   objectName: "instructionsBody_" + guide.key
   visible: guide.open
   Layout.fillWidth: true
   Layout.leftMargin: 12; Layout.rightMargin: 4
   spacing: 14
   // The first live step that is not done yet: it is drawn as the current one.
   readonly property int focusNumber: guide.open ? root.openStep : 0
   readonly property int currentNumber: {
    var kids = guideBody.children
    for (var i = 0; i < kids.length; i++) {
     if (kids[i].live === true && kids[i].done === false) return kids[i].number
    }
    return 0
   }
  }
 }

 component Intro: Text {
  color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true; textFormat: Text.StyledText
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   PlainText { text: "ІНСТРУКЦІЇ"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   CloseButton { onClicked: root.closeRequested() }
  }

  ScrollView {
   id: scroll
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   contentWidth: availableWidth

   ColumnLayout {
    width: scroll.availableWidth - theme.scrollGutter
    spacing: 14

    PlainText { text: "Натисніть на інструкцію, щоб її розгорнути. Галочка ✓ — станція сама це перевірила; «?» — подробиці."; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }

    // ── Перед польотом: the most important one ──
    Guide {
    key: "preflight"
    title: "Перед польотом: що перевірити"
    summary: "Станція перевірила " + root.preflightDone + " з " + root.preflightTotal + ". Решта — ваша: пропелери, кріплення, фейлсейв дрона, місце."
    summaryColor: root.preflightDone === root.preflightTotal ? theme.ok : theme.textDim
    Intro { text: "Усе, що станція бачить сама, вона відмічає ✓. Незавершене — або ще не ввімкнене, або треба виправити. Нижче — те, чого станція побачити не може: це перевіряєте ви." }
    Step { objectName: "preflightCamera"; number: 1; live: true; done: root.cameraOk; title: "Камера дає відео"; hint: "Картка камери на головному екрані → «Політ». Немає відео — «Зв’язок» покаже, чому." }
    Step { objectName: "preflightFc"; number: 2; live: true; done: root.fcOk; title: "Польотник знайдено й шле дані"; hint: "Камера сама шукає польотник на своїх портах під час ввімкнення. Не знайдено — перевірте дроти (інструкція «Камера ↔ польотник») і перезапустіть камеру."; goKey: "wiring"; goStep: 4 }
    Step { objectName: "preflightRadio"; number: 3; live: true; done: root.radioAll; title: "Пульт віддає всі канали"; hint: "Пульт увімкнено, USB-кабель у ПК, на пульті «USB Serial (VCP)»."; goKey: "radio"; goStep: root.radioByHand ? 5 : 2 }
    Step { objectName: "preflightControl"; number: 4; live: true; done: root.controlOk; title: "Керування з пульта готове"; hint: "Верхня панель → «Пульт»: рядок «Керування з пульта» має бути «працює». Станція вмикає його сама, коли бачить пульт, камеру й польотник." }
    Step { objectName: "preflightDish"; number: 5; live: true; done: root.dishOk; title: "Starlink на зв’язку"; hint: "Антена увімкнена й відповідає станції: вікно «Starlink»."; goKey: "starlink"; goStep: 1 }
    Step { objectName: "preflightSky"; number: 6; live: true; done: root.skyOk; title: "Мапа неба чиста"; hint: "Вікно «Starlink» → мапа неба: темні сектори — перешкоди над антеною. Мапа наповнюється, поки антена працює; змінили кріплення — «Скинути мапу неба»."; goKey: "starlink"; goStep: 5 }
    Step { objectName: "preflightAngle"; number: 7; live: true; done: root.angleOk; title: "Кут антени до носа відомий"; hint: "Станція визначає його сама за ~2 хв рівного польоту, або введіть вручну у вікні «Starlink»."; goKey: "starlink"; goStep: 4 }
    Step { objectName: "preflightPower"; number: 8; live: true; done: root.powerOk; title: "Батарея заряджена"; hint: "Станція бачить напругу з польотника: нижче 3,5 В на банку або 20 % — не ✓." }
    Step { objectName: "preflightRecording"; number: 9; live: true; done: root.recordingOk; title: "Запис польоту йде"; hint: "Кнопка запису на верхній панелі. Мало місця на диску — станція попередить." }
    Step { objectName: "preflightPc"; number: 10; live: true; done: root.pcOk; title: "ПК не засне під час польоту"; hint: "Станція забороняє Windows сон на час польоту. На головному екрані це ще не ввімкнено — ✓ з’явиться на екрані польоту." }
    PlainText { text: "Це перевіряєте ви:"; color: theme.text; font.pixelSize: 15; font.bold: true }
    Step { number: 11; manual: true; title: "Пропелери цілі й стоять правильно" }
    Step { number: 12; manual: true; title: "Акумулятор і антена Starlink надійно закріплені" }
    Step { number: 13; manual: true; title: "Фейлсейв дрона перевірено (без пропелерів)"; hint: "Вимкніть пульт або Starlink на столі: дрон має зробити те, що ви вибрали у «Пульт» → «Якщо зв’язок зник» («Без сигналу» чи «Тримати»)." }
    Step { number: 14; manual: true; title: "Місце злету вільне, люди далеко" }
    }

    // ── Камера ↔ польотник ──
    Guide {
    key: "wiring"
    title: "Камера ↔ польотник: які дроти куди"
    summary: root.fcOk ? "✓ Станція бачить польотник" : "5 кроків, один раз"
    summaryColor: root.fcOk ? theme.ok : theme.textDim
    Intro { text: "Камера бере з польотника дані (напруга, GPS, режим) і передає йому команди пульта. Для цього — два UART камери й земля." }
    Step { number: 1; title: "З’єднайте землю: GND камери — GND польотника"; pic: "uart" }
    Step { number: 2; title: "TX камери → RX вільного UART польотника, RX камери ← TX того UART"; hint: "Це канал даних. На цьому UART польотника має бути вмикнений протокол MSP (Betaflight, INAV) або MAVLink (ArduPilot, PX4). Камера сама перебере порти й швидкості." }
    Step { number: 3; title: "Для керування з пульта: другий UART камери (TX) → вхід приймача польотника"; hint: "Польотник працює в режимі приймача CRSF: станція шле йому канали пульта так, як це робив би приймач. Свій приймач від цього входу відключіть: станція вмикає керування, лише поки не чує власного приймача." }
    Step { number: 4; live: true; done: root.fcOk; title: "Увімкніть живлення — камера сама знайде польотник"; hint: "Вона перевіряє свої порти на звичних швидкостях і запам’ятовує знайдене; наступного разу це займає менше секунди. Результат: «Обладнання» → «Польотник». Підключили інший польотник — перезапустіть камеру." }
    Step { number: 5; live: true; done: root.controlOk; title: "Перевірте: «Пульт» → «Керування з пульта» = «працює»"; hint: "Якщо польотник «не бере канали», станція пише причину й підказку у цьому ж рядку."; goKey: "radio"; goStep: root.radioByHand ? 4 : 2 }
    }

    // ── Starlink на дроні ──
    Guide {
    key: "starlink"
    title: "Starlink на дроні: живлення, кріплення, кут"
    summary: root.dishOk ? (root.angleOk ? "✓ Антена на зв’язку, кут відомий" : "✓ Антена на зв’язку, кут ще не відомий") : "5 кроків"
    summaryColor: root.dishOk ? theme.ok : theme.textDim
    Intro { text: "Антена на дроні дає інтернет у польоті. Станція сама бере з неї дані й сама вчить, як вона повернута." }
    Step { number: 1; live: true; done: root.dishOk; title: "Увімкніть живлення антени й зачекайте"; hint: "Антена живиться від свого джерела, за вимогами самої антени. Станція покаже її у вікні «Starlink», щойно вона відповість." }
    Step { number: 2; manual: true; title: "Закріпіть антену плоско, дивитися вгору"; pic: "dish"; hint: "Пропелери, рама й батарея не мають її затуляти. Антена тримається міцно: вона не має хитатися в польоті." }
    Step { number: 3; manual: true; title: "Пам’ятайте, куди дивиться антена відносно носа дрона"; hint: "Якщо ви це знаєте точно — введіть кут вручну (крок 4). Ні — станція визначить сама." }
    Step { number: 4; live: true; done: root.angleOk; title: "Перший політ: летіть рівно й прямо близько 2 хвилин"; hint: "Станція порівнює напрямок антени з напрямком руху за GPS (потрібно швидше за 5 м/с, нахил не більший за 25°). Назбирала досить зразків — кут збережено для цієї камери. Вручну: вікно «Starlink» → «Задати вручну». Введене вручну головніше." }
    Step { number: 5; live: true; done: root.skyOk; title: "Подивіться мапу неба"; hint: "Вікно «Starlink»: темні сектори — перешкоди. Змінили місце антени — «Скинути мапу неба», вона наповниться заново." }
    }

    // ── Політ удвох ──
    Guide {
    key: "pair"
    title: "Політ удвох через інтернет"
    summary: root.pilotRole ? "✓ Станція на одній камері з групою" : "Запросити другого пілота, передати керування"
    summaryColor: root.pilotRole ? theme.ok : theme.textDim
    Intro { text: "Дроном керує одна станція, друга лише дивиться. Передають керування явно; якщо пілот зник — другий може забрати." }
    Step { number: 1; manual: true; title: "Власник сервера: копіює код запрошення"; hint: "Головний екран → «Сервери» → «Копіювати код запрошення» і надсилає його другому пілоту." }
    Step { number: 2; manual: true; title: "Другий пілот: «Доєднатися до сервера» і вставляє код"; hint: "Код починається з «W…». Станція сама з’єднається з групою." }
    Step { number: 3; live: true; done: root.pilotRole; title: "Обидва відкривають політ на тій самій камері"; pic: "handover"; hint: "Тут керує одна станція («Ви керуєте»), інша — «Лише перегляд». Відео поки йде лише станції, що керує." }
    Step { number: 4; manual: true; title: "Передати: око вгорі → «Передати» → та станція натискає «Прийняти»"; hint: "Без відповіді 15 с усе лишається як було. Після «Прийняти» дрон слухає пульт тієї станції одразу, тож пульт має бути ввімкнений і в руках." }
    Step { number: 5; manual: true; title: "Пілот мовчить 20 с — друга станція натискає «Забрати керування»"; hint: "Час рахує сама камера. Так само, коли станція пілота на зв’язку, але команд від неї немає 20 с. Потрібен підключений пульт. Станція, що повернулася, лише дивиться." }
    }

    // ── Якщо в польоті щось сталося ──
    Guide {
    key: "trouble"
    title: "Якщо в польоті щось сталося"
    summary: "Що дрон і станція роблять самі, і що робите ви"
    Intro { text: "<b>Зник сигнал від пульта (станція не віддає канали).</b> Дрон робить те, що ви вибрали в «Пульт» → «Якщо зв’язок зник»: «Без сигналу» (рекомендовано — спрацює фейлсейв дрона) або «Тримати» (останні положення стіків, від 0,5 до 600 с, далі — фейлсейв дрона). Ви: перевірте пульт і USB-кабель." }
    Intro { text: "<b>Зникло відео.</b> Камера сама знижує якість крок за кроком, коли відео не доходить, а станція одночасно пробує UDP і TCP і бере те, що першим дасть картинку; на екрані заставка «Немає сигналу з дрона». Ви: керуйте за OSD і телеметрією, якщо вони є; нічого не перезапускайте." }
    Intro { text: "<b>Зникли дані польотника.</b> Станція показує, що даних нема, і не вигадує їх. Ви: літайте за видимістю й повертайтеся." }
    Step { number: 1; title: "Не панікуйте й не перезапускайте станцію"; hint: "Після зміни мережі зв’язок повертається сам, зазвичай за секунди. Станція, що закрилася з увімкненим керуванням, після запуску бере його назад сама." }
    Step { number: 2; title: "Дивіться верхню панель: «Зв’язок», «Обладнання», «Пульт»"; hint: "Червоний блок називає причину. Натисніть його — побачите подробиці й хід відновлення." }
    Step { number: 3; title: "Зв’язок повернувся — завершіть політ за своїм планом" }
    }

    // ── Radio (TX16S) ──
    Guide {
    key: "radio"
    title: "Пульт RadioMaster TX16S (EdgeTX): усі канали на станцію"
    summary: root.radioAll ? "✓ Станція отримує всі канали пульта" : (root.radioStep1 ? "✓ Крок 1 зроблено · далі " + (root.radioByHand ? "кроки 2–5" : "крок 2") : "2 кроки, один раз, близько хвилини")
    summaryColor: root.radioAll || root.radioStep1 ? theme.ok : theme.textDim
    Intro { text: "Станція бачитиме кожен канал пульта так, як його видає сам пульт. Для цього на пульт ставиться наш маленький скрипт; станція сама записує його й вмикає на пульті." }
    Step {
     objectName: "instructionsStep1"
     number: 1
     live: true
     done: root.radioStep1
     title: "Підключіть пульт USB-кабелем і виберіть на пульті «USB Storage (SD)»"
     pic: "usb"
     hint: "Станція сама знайде пульт, збереже на комп’ютері копію його налаштувань, запише скрипт і ввімкне його: «USB-VCP» = «LUA» і функція <b>uhpult</b>. Решту налаштувань вона не змінює."
     PlainText {
      objectName: "instructionsCard"
      // Without the drive the station only knows what it did itself: which radio is plugged in now, it cannot tell.
      text: !root.known ? "" : radioSetup.card !== "" ? (radioSetup.installed ? "✓ Скрипт уже на пульті (" + radioSetup.card + ")" : "Пульт знайдено: " + radioSetup.card)
            : root.scriptRuns ? "✓ Скрипт на пульті працює"
            : radioSetup.installed ? "✓ Скрипт є на пульті, який ви підключали як флешку. Інший пульт підключіть так само."
            : "Пульт як флешку поки не видно…"
      color: root.scriptThere ? theme.ok : theme.text; font.pixelSize: 14; font.bold: true
      wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     // No «Записати скрипт» / «Зберегти скрипт…» (owner 2026-12-10): the station writes it as soon as it sees the radio.
     // The one button (owner 2026-12-28): the radio's settings as they were before the station.
     Button {
      objectName: "instructionsRadioUndo"
      visible: root.known && radioSetup.canUndo
      text: "Повернути налаштування пульта"
      onClicked: radioSetup.undoSettings()
     }
    }
    PlainText {
     objectName: "instructionsRadioReason"
     visible: root.radioByHand
     text: "Кроки 2 і 3 зробіть на пульті самі: " + root.radioReason + "."
     color: theme.warn; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    // −1: a step that is not shown is never the one to jump to.
    Step {
     objectName: "instructionsStep2"
     visible: root.radioByHand
     number: root.radioByHand ? 2 : -1
     manual: true
     title: "Відключіть USB. На пульті: SYS → «Hardware» → «USB-VCP» = «LUA»"
    }
    Step {
     objectName: "instructionsStep3"
     visible: root.radioByHand
     number: root.radioByHand ? 3 : -1
     manual: true
     title: "SYS → «Global Functions»: нова функція"
     hint: "Перемикач <b>ON</b>, дія <b>Lua Script</b>, скрипт <b>uhpult</b>. Так скрипт працює в кожній моделі пульта."
    }
    Step {
     objectName: "instructionsStep4"
     number: root.radioByHand ? 4 : 2
     live: true
     // The last step of two: done = the channels come. Of five: the next one tells it.
     done: root.radioByHand ? root.radioSeen : root.radioAll
     title: (root.radioByHand ? "Підключіть USB знову" : "Відключіть USB, підключіть знову") + " і виберіть «USB Serial (VCP)»"
     hint: (root.radioByHand ? "" : "Верхня панель → «Пульт» покаже «усі канали з пульта». Там же призначте тумблери (шторка, потоки, пресет, запис, зум) і один раз налаштуйте стіки. ") + "Щоб пульт не питав щоразу: SYS → «Hardware» → «USB Mode» = «USB Serial (VCP)»."
    }
    Step {
     objectName: "instructionsStep5"
     visible: root.radioByHand
     number: root.radioByHand ? 5 : -1
     live: true
     done: root.radioAll
     title: "Перевірте: верхня панель → «Пульт» показує «усі канали з пульта»"
     hint: "Поворушіть стіки й тумблери — кожен канал рухається так само, як у моніторі каналів пульта. Далі там же призначте тумблери (шторка, потоки, пресет, запис, зум) і один раз налаштуйте стіки."
    }
    }

    // ── UDP: the station configures most of it itself ──
    Guide {
    key: "udp"
    title: "Відео по UDP: найменша затримка"
    summary: root.transport === "udp" ? "✓ Зараз відео йде по UDP" : (root.transport === "tcp" ? "⚠ Зараз відео йде по TCP — дивіться кроки нижче" : "Що робити, якщо в рядку камери жовте «TCP»")
    summaryColor: root.transport === "udp" ? theme.ok : (root.transport === "tcp" ? theme.warn : theme.textDim)
    Intro { text: "Станція бере відео по <b>UDP</b>; якщо воно не доходить, сама вмикає запасний <b>TCP</b> (затримка більша; в рядку камери жовте «TCP»). Майже все станція робить сама, вам лишається дві дії." }
    Step {
     objectName: "instructionsUdpStep1"
     number: 1
     live: true
     done: root.transport === "udp"
     title: "Перевірте, як іде відео зараз"
     hint: "Польотна панель: біля «Кам 1» немає жовтого «TCP» — усе добре. Або «Зв’язок» → «Спосіб відео»."
     PlainText {
      objectName: "instructionsUdpNow"
      text: root.transport === "udp" ? "✓ Зараз: UDP" : (root.transport === "tcp" ? "Зараз: TCP (запасний) — UDP не доходить" : "Зараз відео немає — перевірте після підключення до камери")
      color: root.transport === "udp" ? theme.ok : (root.transport === "tcp" ? theme.warn : theme.textDim)
      font.pixelSize: 14; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
    }
    Step {
     objectName: "instructionsUdpStep3"
     number: 2
     live: true
     readonly property bool fwKnown: typeof videoFirewall !== "undefined" && videoFirewall !== null
     done: fwKnown && videoFirewall.state === "ok"
     title: "Дозвольте станції UDP у брандмауері Windows: кнопка нижче"
     hint: "Станція сама додасть правило (Windows один раз спитає дозвіл — «Так»). Вручну: Пуск → «Брандмауер Захисника Windows» → «Дозволити взаємодію з програмою» → «Змінити параметри» → FPV-Uhyliant → обидві галочки («Приватні» й «Загальнодоступні»). Антивірус зі своїм брандмауером: так само дозвольте FPV-Uhyliant.exe."
     PlainText {
      objectName: "instructionsUdpFirewall"
      visible: parent.parent.fwKnown && text !== ""
      text: parent.parent.fwKnown ? videoFirewall.text : ""
      color: parent.parent.fwKnown && videoFirewall.state === "ok" ? theme.ok : theme.text
      font.pixelSize: 14; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     Button {
      objectName: "instructionsAllowUdp"
      visible: parent.parent.fwKnown && videoFirewall.needed
      text: "Дозволити UDP"
      onClicked: videoFirewall.allow()
     }
    }
    Step {
     number: 3
     manual: true
     title: "Все ще TCP: виберіть на картці камери «Через WireGuard»"
     hint: "Відео йде всередині захищеного каналу до ПК групи (камери з прошивкою Uhiles) і проходить навіть там, де UDP блокують: готельний чи офісний Wi-Fi, частина мобільних операторів, VPN. Альтернативи: «Адреса станції» (станція сама відкриє порт на роутері; не вдалося — відкрийте UDP-порт на роутері вручну й направте на цей ПК) або «IPv6»."
    }
    Step {
     objectName: "instructionsUdpStep6"
     number: 4
     live: true
     done: root.transport === "udp"
     title: "Нічого перезапускати не треба"
     hint: "Поки відео йде по TCP, станція раз на 30 секунд перевіряє UDP і, щойно він проходить, переводить відео на нього без перерви."
    }
    }

    PlainText { objectName: "instructionsMessage"; visible: text !== ""
     // The script answers from the radio: a write that failed or was not confirmed is no news any more.
     text: root.known && !(root.scriptRuns && radioSetup.card === "") ? radioSetup.message : ""; color: theme.warn; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   }
  }
 }
}
