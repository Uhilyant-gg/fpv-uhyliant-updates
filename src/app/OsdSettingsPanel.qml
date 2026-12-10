import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal arrangeOnScreen()
 property var elementOptions: [
  {name:"link", label:"Радіолінк пульта (LQ, RSSI)", shortLabel:"Радіолінк", hint:"Якість радіолінку між пультом і дроном: LQ — скільки відсотків пакетів дійшло, RSSI — сила сигналу. Жовтий — LQ близько до порогу з картки 6 (менше ніж на 15 вище), червоний — нижче порогу «Якість лінку (LQ)». Дані — з польотника."},
  {name:"ipLink", label:"Зв’язок по IP: пінг і втрати (⇄ — керування по IP)", shortLabel:"Зв’язок IP", hint:"Зв’язок станції з камерою через мережу: пінг (за скільки мс камера відповідає) і втрати відео. «IP⇄» — дроном керують через станцію. Жовтий — пінг від 120 мс або втрати від 1 %, червоний — пінг від 250 мс або втрати від 5 %. Дані — станція міряє сама."},
  {name:"ipControl", label:"Керування по IP: скільки мс тому камера отримала команду пульта, втрати", shortLabel:"Керування IP", hint:"Видно лише коли ввімкнено «Керування дроном через станцію». Скільки мс тому камера отримала останню команду пульта і скільки команд загубилося. Жовтий — від 100 мс або від 1 % втрат, червоний — від 300 мс, від 5 % втрат, «FAILSAFE», «зв’язку немає» або «камера не відповідає». Дані — від агента на камері, двічі на секунду."},
  {name:"arm", label:"Стан ARM", shortLabel:"ARM", hint:"Чи заармлено дрон: «активний» — мотори можуть крутитися, «вимкнений» — ні, «застаріло» — польотник давно не надсилав цих даних. Дані — з польотника."},
  {name:"mode", label:"Режим польоту", shortLabel:"Режим", hint:"Режим польоту, увімкнений зараз на польотнику (наприклад, ANGLE, ACRO, RTH). Дані — з польотника."},
  {name:"battery", label:"Акумулятор", hint:"Напруга акумулятора і скільки заряду лишилося. Жовтий — близько до порогів з картки 6 (менше ніж на 10 % або на 0,15 В на банку вище), червоний — нижче порогу «Заряд батареї» або «Напруга на банку». Дані — з польотника."},
  {name:"gps", label:"GPS і супутники", shortLabel:"GPS", hint:"Чи є GPS-фікс (дрон знає, де він) і скільки супутників видно. Дані — з польотника."},
  {name:"altitude", label:"Висота", hint:"Висота над точкою зльоту, у метрах. Дані — з польотника."},
  {name:"speed", label:"Швидкість", hint:"Швидкість над землею за GPS, км/год. Дані — з польотника."},
  {name:"heading", label:"Напрямок", hint:"Куди дивиться ніс дрона, у градусах: 0° — північ, 90° — схід. Дані — з польотника."},
  {name:"video", label:"Стан відео", shortLabel:"Відео", hint:"Чи йде відео з камери: «активне», «перевіряється» (станція чекає кадрів) або «немає». Дані — відеоплеєр станції."},
  {name:"starlink", label:"Starlink: стан", shortLabel:"Starlink", hint:"Стан антени Starlink і затримка до інтернету. Видно, коли станція бачить антену. Дані — від антени Starlink."},
  {name:"starlinkQuality", label:"Starlink: якість", shortLabel:"Starlink якість", hint:"Яку частку неба закривають перешкоди, втрати пакетів і швидкість: ↓ отримання, ↑ відправлення, Мбіт/с. Дані — від антени Starlink."},
  {name:"starlinkSignal", label:"Starlink: сигнал і GPS антени", shortLabel:"Starlink сигнал", hint:"Сила сигналу супутника («добрий», «слабкий», «довго слабкий») і скільки GPS-супутників бачить сама антена. Дані — від антени Starlink."},
  {name:"homeDistance", label:"Відстань до точки повернення", shortLabel:"Відстань додому", hint:"Скільки метрів до точки повернення (звідки злетів дрон) і стрілка — у який бік до неї летіти. Дані — з польотника."},
  {name:"reticle", label:"Приціл", hint:"Позначка в центрі картинки: туди дивиться камера. Вигляд — у картці 5. Даних не потребує."},
  {name:"horizon", label:"Лінія горизонту", shortLabel:"Горизонт", hint:"Лінія штучного горизонту: нахиляється разом із дроном, показує крен і тангаж. Вигляд — у картці 5. Дані — з польотника."},
  {name:"timeLeft", group:"Живлення", label:"Скільки ще летіти", shortLabel:"Час польоту", defaultX:5, defaultY:95, hint:"Скільки хвилин і секунд ще можна летіти, перш ніж повертати додому: що лишилось в акумуляторі (до порогів з картки 6), мінус дорога додому зі швидкістю польоту і запасом. Точно — з датчиком струму польотника; без нього — за відсотком заряду; без обох — за напругою (грубо, «≈»). Жовтий — менше 2 хв, червоний — менше 45 с. Наведіть мишку на значення в польоті — побачите, на чому оцінка. Дані — з польотника."},
  {name:"compass", group:"Політ", label:"Компас зі стрічкою і мітками мапи", shortLabel:"Компас", defaultX:50, defaultY:6, hint:"Стрічка компаса вгорі: куди дивиться ніс дрона, а на ній — дім і ваші точки з мапи з відстанню до них; точка поза стрічкою — стрілкою на краю, у бік повороту. Без напрямку чи GPS стрічка сіра і пише чому. Дані — з польотника (напрямок, GPS) і мапи станції."}
 ]
 Rectangle {
  anchors.fill: parent
  color: "transparent"
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 14

  RowLayout {
   Layout.fillWidth: true
   Text {
    text: "Налаштування OSD"
    color: theme.text
    font.pixelSize: 20
    font.bold: true
    Layout.fillWidth: true
   }
   Button { text: "Закрити"; onClicked: root.closeRequested() }
  }

  // The one main action: arranging is done right on the flight screen.
  PrimaryButton {
   objectName: "osdArrangeOnScreen"
   big: false
   text: "Розставити елементи на екрані польоту"
   Layout.fillWidth: true
   onClicked: root.arrangeOnScreen()
  }

  RowLayout {
   Layout.fillWidth: true
   Layout.fillHeight: true
   spacing: 18

   ScrollView {
    id: settingsScroll
    Layout.fillWidth: true
    Layout.fillHeight: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    clip: true
    // Six numbered cards in two columns (one on a narrow window): what a pilot sets, in the order they
    // think of it — the preset, what is shown, how text looks, which elements, the centre marks, warnings.
    GridLayout {
     id: cards
     width: settingsScroll.availableWidth - theme.scrollGutter
     columns: width > 880 ? 2 : 1
     columnSpacing: 14; rowSpacing: 14

     ColumnLayout {
      Layout.fillWidth: true; Layout.alignment: Qt.AlignTop; Layout.preferredWidth: 1
      spacing: 14

      Card {
       objectName: "osdCardPreset"
       title: "1 · Пресет OSD"
       hint: "Усі зміни нижче зберігаються в ньому самі. Вибраний пресет запам’ятовується для цього пристрою."
       RowLayout {
        Layout.fillWidth: true; spacing: 6
        ComboBox {
         id: presetSelector
         objectName: "osdPresetSelector"
         Layout.fillWidth: true
         model: osdPresets.presets.map(function(p) { return p.name })
         currentIndex: Math.max(0, osdPresets.presets.findIndex(function(p) { return p.active }))
         onActivated: function(index) { osdPresets.select(osdPresets.presets[index].id) }
         HoverHint { text: "Вибраний пресет залишається активним і після перезапуску станції." }
        }
        Button { objectName: "osdPresetNew"; text: "＋ Новий"; onClicked: { nameDialog.mode = "new"; presetName.text = ""; nameDialog.open() } HoverHint { text: "Новий пресет з поточного вигляду OSD." } }
        Button {
         id: presetMore
         objectName: "osdPresetMore"
         text: "⋯"; implicitWidth: 40
         onClicked: presetMenu.popup(presetMore, 0, presetMore.height)
         HoverHint { text: "Перейменувати, копія, видалити." }
         Menu {
          id: presetMenu
          background: Rectangle { implicitWidth: 200; color: theme.glass; border.color: theme.lineStrong; radius: 8 }
          MenuItem { objectName: "osdPresetRename"; text: "Перейменувати"; onTriggered: { nameDialog.mode = "rename"; presetName.text = osdPresets.activeName; nameDialog.open() } }
          MenuItem { objectName: "osdPresetCopy"; text: "Зробити копію"; onTriggered: osdPresets.duplicate(osdPresets.activeId) }
          MenuItem { objectName: "osdPresetDelete"; text: "Видалити"; enabled: osdPresets.presets.length > 1; onTriggered: osdPresets.remove(osdPresets.activeId) }
         }
        }
       }
       Text { visible: osdPresets.message !== ""; text: osdPresets.message; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
      }

      Card {
       objectName: "osdCardSource"
       title: "2 · Що показувати"
       Repeater {
        model: [
         {value: "fc", title: "OSD як на польотнику", detail: "Як в окулярах: екран OSD з польотника на все відео. Якщо польотник його не надсилає — дані польотника плитками."},
         {value: "both", title: "OSD польотника + OSD станції", detail: "Екран OSD польотника на все відео і плитки станції поверх нього."},
         {value: "station", title: "Тільки OSD станції", detail: "Лише плитки станції. Екран OSD польотника не показується."}
        ]
        delegate: Button {
         required property var modelData
         objectName: "osdSource-" + modelData.value
         Layout.fillWidth: true
         implicitHeight: sourceText.implicitHeight + 16
         checkable: true
         checked: station.osdSourceMode === modelData.value
         onClicked: station.setOSDSourceMode(modelData.value)
         HoverHint { delay: 600; below: true; text: "Відео з камери не змінюється. Якщо її OSD вбудоване в зображення, прибрати його тут неможливо." }
         background: Rectangle { radius: theme.radius; color: parent.checked ? theme.hover : theme.surface; border.color: parent.checked ? theme.accent : theme.line; border.width: parent.checked ? 2 : 1 }
         contentItem: ColumnLayout {
          id: sourceText
          spacing: 2
          Text { text: (parent.parent.checked ? "● " : "○ ") + modelData.title; color: theme.text; font.bold: true; font.pixelSize: 14 }
          Text { visible: parent.parent.checked; text: modelData.detail; color: theme.textDim; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true }
         }
        }
       }
       // Only when something is missing: a working FC OSD needs no words (maximum automation).
       Text {
        objectName: "osdFcState"
        visible: !(typeof fcOsd !== "undefined" && fcOsd !== null && fcOsd.active) && station.osdSourceMode !== "station"
        text: "Польотник зараз не надсилає свій OSD. Щоб він з’явився, у польотнику має бути ввімкнений MSP DisplayPort на порту камери."
        color: theme.warn; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
      }

      // How the OSD looks (owner 2026-12-09: «оптимізувати вікно»; «від вибору в пункті 2 має мінятися
      // налаштування в 3»): only what card 2's choice shows — the controller's OSD, the station's tiles or both.
      // The font is the controller's own, picked by the station (osd_fonts.resolve); one colour for both.
      Card {
       id: lookCard
       objectName: "osdCardLook"
       readonly property bool showFc: station.osdSourceMode !== "station"
       readonly property bool showTiles: station.osdSourceMode !== "fc"
       title: showFc && showTiles ? "3 · Вигляд OSD" : (showFc ? "3 · Вигляд OSD польотника" : "3 · Вигляд плиток станції")
       readonly property var look: station.osdFcLook
       // The chosen colour as card 2 shows it: the controller's OSD («font» = «Авто») or, without it, the tiles'.
       readonly property string colorChosen: showFc ? (look.color === "font" ? "auto" : look.color) : station.osdFontColor
       readonly property string fcVariant: typeof fcOsd !== "undefined" && fcOsd !== null ? (fcOsd.variant || "") : ""
       readonly property var fcNames: ({BTFL: "Betaflight", INAV: "INAV", ARDU: "ArduPilot"})
       // The pilot chooses the font (owner 2026-12-09: «шрифт обирає не станція, а користувач»): for the controller's
       // OSD and the station's tiles alike; «Як у польотника» = the controller's own (HD on an HD grid).
       readonly property var fonts: station.osdFcFonts
       readonly property var chosenFont: fonts.find(function(f) { return f.value === look.font }) || fonts[0]
       RowLayout {
        Layout.fillWidth: true; spacing: 10
        Text { text: "Шрифт"; color: theme.text; Layout.preferredWidth: 110 }
        ComboBox {
         objectName: "osdFcFont"
         Layout.fillWidth: true
         model: lookCard.fonts.map(function(f) { return f.label })
         currentIndex: Math.max(0, lookCard.fonts.findIndex(function(f) { return f.value === lookCard.look.font }))
         onActivated: function(index) { station.setOSDFcLook("font", lookCard.fonts[index].value) }
         HoverHint { delay: 600; text: "Шрифт OSD польотника і плиток станції. «Як у польотника» — шрифт підключеного польотника (Betaflight, INAV чи ArduPilot), HD на HD-сітці. Шрифти: HD — з прошивки окулярів HDZero (MIT) і власний HD-шрифт INAV (GPL-3.0); аналогові «clarity» — з Betaflight, INAV і ArduPilot (GPL-3.0). Тексти ліцензій — у папці програми fonts." }
        }
       }
       Text {
        objectName: "osdFcFontMismatch"
        readonly property string fontFc: lookCard.chosenFont ? (lookCard.chosenFont.fc || "") : ""
        visible: lookCard.showFc && fontFc !== "" && lookCard.fcNames[lookCard.fcVariant] !== undefined && fontFc !== lookCard.fcVariant
        text: "Цей шрифт для " + (lookCard.fcNames[fontFc] || fontFc) + ", а польотник — " + (lookCard.fcNames[lookCard.fcVariant] || lookCard.fcVariant) + ": значки OSD польотника можуть не збігатися."
        color: theme.warn; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
       RowLayout {
        Layout.fillWidth: true; spacing: 6
        Text { text: "Колір"; color: theme.text; Layout.preferredWidth: 110 }
        Repeater {
         model: [
          {value: "auto", label: "Авто", color: "white", hint: lookCard.showFc ? "Кольори самого шрифту польотника: кольорові значки лишаються кольоровими." + (lookCard.showTiles ? " Плитки станції — білі з чорним обведенням." : "") : "Білий із чорним обведенням: читається на будь-якому фоні."},
          {value: "white", label: "", color: "#ffffff", hint: "Білий"},
          {value: "yellow", label: "", color: "#ffe14d", hint: "Жовтий"},
          {value: "green", label: "", color: "#5cf08f", hint: "Зелений"},
          {value: "cyan", label: "", color: "#6fe7ff", hint: "Блакитний"}
         ]
         delegate: Button {
          required property var modelData
          objectName: "osdColor-" + modelData.value
          implicitWidth: modelData.label ? 60 : 40; implicitHeight: 34
          onClicked: { station.setOSDFontColor(modelData.value); station.setOSDFcLook("color", modelData.value === "auto" ? "font" : modelData.value); station.setOSDOutline(true) }  // tiles always outlined
          background: Rectangle { radius: 8; color: "#202a33"; border.color: lookCard.colorChosen === modelData.value ? theme.accent : theme.line; border.width: lookCard.colorChosen === modelData.value ? 3 : 1 }
          contentItem: Text { text: modelData.label || "Aa"; color: modelData.color; font.bold: true; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; style: Text.Outline; styleColor: "black" }
          HoverHint { text: modelData.hint }
         }
        }
        Item { Layout.fillWidth: true }
       }
       RowLayout {
        visible: lookCard.showFc
        Layout.fillWidth: true; spacing: 10
        Text { text: "Обведення"; color: theme.text; Layout.preferredWidth: 110 }
        ComboBox {
         objectName: "osdFcOutline"
         Layout.fillWidth: true
         readonly property var options: [
          {value: "font", label: "Звичайне"},
          {value: "thick", label: "Товще (краще видно на сонці)"},
          {value: "box", label: "Темна підкладка під текстом"}
         ]
         model: options.map(function(o) { return o.label })
         currentIndex: Math.max(0, options.findIndex(function(o) { return o.value === lookCard.look.outline }))
         onActivated: function(index) { station.setOSDFcLook("outline", options[index].value) }
        }
       }
       RowLayout {
        visible: lookCard.showTiles
        Layout.fillWidth: true; spacing: 10
        Text { text: "Розмір плиток " + Math.round(station.osdScale * 100) + "%"; color: theme.text; Layout.preferredWidth: 110; wrapMode: Text.WordWrap }
        Slider {
         id: scaleSlider
         objectName: "osdScaleSlider"
         Layout.fillWidth: true
         from: 0.7; to: 2.0; stepSize: 0.05
         value: station.osdScale
         onMoved: station.setOSDStyle(station.osdOpacity, value)  // the elements have no background: only the size
         HoverHint { text: "Розмір плиток станції. OSD польотника завжди на все відео." }
        }
       }
       Button {
        objectName: "osdResetStyle"
        text: "Стандартний вигляд OSD"; flat: true
        onClicked: station.resetOSDStyle()
        HoverHint { text: "Повернути розмір, колір, розміщення й елементи, як було спочатку." }
       }
      }
     }

     ColumnLayout {
      Layout.fillWidth: true; Layout.alignment: Qt.AlignTop; Layout.preferredWidth: 1
      spacing: 14

      Card {
       objectName: "osdCardElements"
       title: "4 · Елементи на екрані"
       hint: "Позначте, що показувати. Перетягуються вони прямо на екрані польоту й стають рівно по сітці."
       GridLayout {
        columns: 3
        columnSpacing: 4
        rowSpacing: 0
        Layout.fillWidth: true
        Repeater {
         model: root.elementOptions
         CheckBox {
          required property var modelData
          objectName: "osd-toggle-" + modelData.name
          Layout.fillWidth: true
          Layout.preferredWidth: 1
          text: modelData.shortLabel || modelData.label
          checked: station.osdEnabledElements[modelData.name] === true
          onToggled: station.setOSDElementEnabled(modelData.name, checked)
          // What it shows, amber/red, where the data come from (owner, «Тести 2.0.49» test 14: every element).
          HoverHint { objectName: "osd-hint-" + modelData.name; delay: 600; text: modelData.hint }
         }
        }
       }
      }

      Card {
       objectName: "osdCardMarks"
       title: "5 · Горизонт і приціл"
       hint: "Завжди в центрі картинки. Показати чи сховати — галочками «Приціл» і «Горизонт» у картці 4."
       Text { objectName: "osdMarksTitle"; visible: false; text: "Горизонт і приціл" }
       MarkEditor {
        element: "reticle"; title: "Приціл"; kindKey: "shape"
        kinds: [{value: "cross", label: "Хрестик з просвітом: центр відкритий, ціль видно"}, {value: "dot", label: "Точка: найменше закриває"}, {value: "circle", label: "Коло з точкою (як коліматор): ціль у колі"},
                {value: "brackets", label: "Кутові дужки: рамка навколо цілі"}, {value: "fpm", label: "«Пташка» (як у HUD літака)"}, {value: "ticks", label: "Хрестик зі шкалою: оцінити розмір і відстань"}]
       }
       MarkEditor {
        element: "horizon"; title: "Лінія горизонту"; kindKey: "type"
        kinds: [{value: "wings", label: "Лінія з «крилами»"}, {value: "ladder", label: "Шкала тангажу (як у HUD винищувача)"}, {value: "rollarc", label: "Зі шкалою крену (дуга)"},
                {value: "hud", label: "Повний HUD: лінія на весь екран, шкала тангажу і крену"}, {value: "sidebars", label: "З бічними шкалами (як в INAV)"}]
       }
      }

      Card {
       objectName: "osdCardAlerts"
       title: "6 · Попередження в польоті"
       hint: "Свої для кожного пресета OSD, тобто для кожного дрона. Перемикач ховає або показує попередження, 0 у порозі теж вимикає. Біля порогу батарея і зв’язок на OSD жовтіють, за порогом — червоніють. Лише зі свіжих даних."
       GridLayout {
        columns: 2
        Layout.fillWidth: true
        columnSpacing: 10
        Text { text: "Якість лінку (LQ) нижче, %"; color: theme.text; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        SpinBox {
         objectName: "alertLinkQualityMin"
         from: 0; to: 100; stepSize: 5; editable: true
         value: station.alertThresholds.linkQualityMin
         onValueModified: station.setAlertThreshold("linkQualityMin", value)
        }
        Text { text: "Заряд батареї нижче, %"; color: theme.text; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        SpinBox {
         objectName: "alertBatteryRemainingMin"
         from: 0; to: 100; stepSize: 5; editable: true
         value: station.alertThresholds.batteryRemainingMin
         onValueModified: station.setAlertThreshold("batteryRemainingMin", value)
        }
        Text { text: "Напруга на банку нижче, В"; color: theme.text; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        SpinBox {
         objectName: "alertCellVoltageMin"
         from: 0; to: 420; stepSize: 5; editable: true
         value: Math.round(station.alertThresholds.cellVoltageMin * 100)
         // Comma or dot, both typed (owner, 2.0.43 tests: the dot was refused).
         validator: RegularExpressionValidator { regularExpression: /^\d?([.,]\d{0,2})?$/ }
         textFromValue: function(v) { return (v / 100).toFixed(2).replace(".", ",") }
         valueFromText: function(text) { return Math.round(Number(String(text).replace(",", ".")) * 100) }
         onValueModified: station.setAlertThreshold("cellVoltageMin", value / 100)
        }
        Text { text: "Далі від дому, ніж, м"; color: theme.text; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        SpinBox {
         objectName: "alertHomeDistanceMax"
         from: 0; to: 50000; stepSize: 100; editable: true
         value: station.alertThresholds.homeDistanceMax
         textFromValue: function(v) { return String(v) }
         valueFromText: function(text) { return parseInt(String(text).replace(/\D/g, "")) || 0 }
         onValueModified: station.setAlertThreshold("homeDistanceMax", value)
        }
       }
       Text { text: "Які попередження показувати"; color: theme.text; font.bold: true; Layout.topMargin: 8 }
       GridLayout {
        objectName: "alertSwitches"
        columns: 2
        Layout.fillWidth: true
        columnSpacing: 10
        rowSpacing: 0
        Repeater {
         model: typeof flightAlerts !== "undefined" && flightAlerts ? flightAlerts.switches : []
         delegate: RowLayout {
          required property var modelData
          Layout.fillWidth: true
          Layout.preferredWidth: 1
          spacing: 4
          Switch {
           id: alertSwitch
           objectName: "alertSwitch-" + modelData.key
           palette.dark: theme.accent  // on looked like off (Basic style, our theme's greys)
           checked: station.alertThresholds[modelData.key] !== 0
           onToggled: station.setAlertThreshold(modelData.key, checked ? 1 : 0)
          }
          Text {
           text: modelData.label; color: alertSwitch.checked ? theme.text : theme.textDim
           wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 13
           MouseArea { anchors.fill: parent; onClicked: alertSwitch.toggle(), alertSwitch.toggled() }
          }
         }
        }
       }
       Button {
        text: "Стандартні пороги"; flat: true
        onClicked: station.resetAlertThresholds()
       }
      }

      // The station's logo over the video (owner 2026-12-09, osd_logo.py): one picture for the station, in a free
      // corner by itself, dragged with «Розставити елементи»; where it shows is the pilot's choice.
      Card {
       id: logoCard
       objectName: "osdCardLogo"
       title: "7 · Логотип"
       hint: "Ваш логотип поверх відео: PNG з прозорістю або SVG. Станція сама ставить його у вільний кут — не на плитки й не на OSD польотника; перетягнути можна кнопкою «Розставити елементи на екрані польоту». Один для всієї станції, переноситься разом із «Перенесенням даних»."
       readonly property var logo: typeof osdLogo !== "undefined" ? osdLogo : null
       RowLayout {
        Layout.fillWidth: true; spacing: 10
        Rectangle {
         Layout.preferredWidth: 96; Layout.preferredHeight: 54
         color: "#202a36"; radius: 4; border.color: theme.line
         Image {
          objectName: "osdLogoPreview"
          anchors.fill: parent; anchors.margins: 4
          source: logoCard.logo && logoCard.logo.present ? logoCard.logo.source : ""
          fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true
         }
         Text { anchors.centerIn: parent; visible: !(logoCard.logo && logoCard.logo.present); text: "немає"; color: theme.textDim; font.pixelSize: 12 }
        }
        Button {
         objectName: "osdLogoChoose"
         text: logoCard.logo && logoCard.logo.present ? "Замінити логотип" : "Додати логотип"
         onClicked: logoDialog.open()
        }
        Button {
         objectName: "osdLogoRemove"
         visible: logoCard.logo !== null && logoCard.logo.present
         text: "Прибрати"
         onClicked: logoCard.logo.remove()
        }
        Item { Layout.fillWidth: true }
       }
       Text {
        objectName: "osdLogoMessage"
        visible: text !== ""
        text: logoCard.logo ? logoCard.logo.message : ""
        color: theme.warn; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
       ColumnLayout {
        Layout.fillWidth: true; spacing: 8
        visible: logoCard.logo !== null && logoCard.logo.present
        RowLayout {
         Layout.fillWidth: true; spacing: 10
         Text { text: "Розмір"; color: theme.text; Layout.preferredWidth: 110 }
         Slider {
          objectName: "osdLogoSize"
          Layout.fillWidth: true
          from: 0.03; to: 0.4; stepSize: 0.01
          value: logoCard.logo ? logoCard.logo.size : 0.1
          onMoved: logoCard.logo.setSize(value)
         }
         Text { text: Math.round((logoCard.logo ? logoCard.logo.size : 0) * 100) + "% ширини"; color: theme.textDim; Layout.preferredWidth: 90 }
        }
        RowLayout {
         Layout.fillWidth: true; spacing: 10
         Text { text: "Прозорість"; color: theme.text; Layout.preferredWidth: 110 }
         Slider {
          objectName: "osdLogoOpacity"
          Layout.fillWidth: true
          from: 0.1; to: 1.0; stepSize: 0.05
          value: logoCard.logo ? logoCard.logo.opacity : 0.8
          onMoved: logoCard.logo.setOpacity(value)
         }
         Text { text: Math.round((logoCard.logo ? logoCard.logo.opacity : 0) * 100) + "%"; color: theme.textDim; Layout.preferredWidth: 90 }
        }
        RowLayout {
         Layout.fillWidth: true; spacing: 14
         Text { text: "Показувати"; color: theme.text; Layout.preferredWidth: 110 }
         CheckBox {
          objectName: "osdLogoScreen"; text: "на екрані"
          checked: logoCard.logo ? logoCard.logo.onScreen : false
          onToggled: logoCard.logo.setShown("screen", checked)
         }
         CheckBox {
          objectName: "osdLogoRecording"; text: "у записі польоту"
          checked: logoCard.logo ? logoCard.logo.inRecording : false
          onToggled: logoCard.logo.setShown("recording", checked)
         }
         CheckBox {
          objectName: "osdLogoBroadcast"; text: "у трансляції"
          checked: logoCard.logo ? logoCard.logo.inBroadcast : false
          onToggled: logoCard.logo.setShown("broadcast", checked)
         }
         Item { Layout.fillWidth: true }
        }
        Button {
         objectName: "osdLogoCorner"
         visible: logoCard.logo !== null && logoCard.logo.position !== null && logoCard.logo.position !== undefined
         text: "Повернути у вільний кут"
         onClicked: logoCard.logo.resetPosition()
        }
       }
       FileDialog {
        id: logoDialog
        title: "Вибрати логотип"
        fileMode: FileDialog.OpenFile
        nameFilters: ["Логотип (*.png *.svg)"]
        onAccepted: logoCard.logo.choose(selectedFile.toString())
       }
      }
     }
    }
   }

  }

  Text {
   visible: station.osdSettingsError !== ""
   text: station.osdSettingsError
   color: theme.bad
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }

 }
 Popup {
  id: nameDialog
  objectName: "osdPresetNameDialog"
  property string mode: "new"
  anchors.centerIn: parent; modal: true; width: Math.min(420, root.width - 40); padding: 18
  background: Rectangle { color: theme.glass; radius: 14; border.color: theme.lineStrong }
  onOpened: presetName.forceActiveFocus()
  ColumnLayout {
   width: parent.width; spacing: 10
   Text { text: nameDialog.mode === "new" ? "Новий пресет OSD" : "Перейменувати пресет"; color: theme.text; font.pixelSize: 18; font.bold: true }
   Text { visible: nameDialog.mode === "new"; text: "Буде створено з того, як OSD налаштоване зараз, і він стане активним."; color: theme.textDim; wrapMode: Text.Wrap; Layout.fillWidth: true; font.pixelSize: 12 }
   TextField { id: presetName; objectName: "osdPresetName"; Layout.fillWidth: true; placeholderText: "Наприклад, «Нічний» або «Мінімум»"; maximumLength: 40; onAccepted: okButton.clicked() }
   RowLayout {
    Layout.fillWidth: true
    Item { Layout.fillWidth: true }
    Button { text: "Скасувати"; flat: true; onClicked: nameDialog.close() }
    Button { id: okButton; objectName: "osdPresetNameOk"; text: nameDialog.mode === "new" ? "Створити" : "Зберегти"; font.bold: true
     onClicked: { if (nameDialog.mode === "new") osdPresets.create(presetName.text); else osdPresets.rename(osdPresets.activeId, presetName.text); nameDialog.close() } }
   }
  }
 }

 // One of the two centre marks: its kind, colour, size, line and opacity (kept in the OSD preset).
 MarkPainter { id: markPainter }

 component MarkEditor: GridLayout {
  id: editor
  property string element: ""
  property string title: ""
  property string kindKey: "shape"
  property var kinds: []
  readonly property var look: (station.osdMarks || {})[element] || ({})
  readonly property var colors: [{value: "white", label: "Білий"}, {value: "green", label: "Зелений"}, {value: "yellow", label: "Жовтий"}, {value: "text", label: "Як текст OSD"}]
  readonly property var sizes: [{value: "small", label: "Малий"}, {value: "medium", label: "Середній"}, {value: "large", label: "Великий"}]
  readonly property var lines: [{value: "thin", label: "Тонка"}, {value: "normal", label: "Звичайна"}, {value: "thick", label: "Товста"}]
  function indexOf(list, value) { for (var i = 0; i < list.length; i++) if (list[i].value === value) return i; return 0 }
  function inkFor(name) { return name === "green" ? "#4cff7a" : (name === "yellow" ? "#ffd23f" : "#f4f7fb") }
  Layout.fillWidth: true
  columns: 2; columnSpacing: 10; rowSpacing: 4
  Text { text: editor.title; color: theme.text; font.bold: true; Layout.columnSpan: 2; Layout.topMargin: 4 }
  Text { text: "Вигляд"; color: theme.textDim }
  // Pictures instead of names (owner, 2026-12-02): each kind drawn as it shows over the video; the
  // name appears under the mouse. The horizon is drawn banked a little, so its look is clear.
  Flow {
   objectName: "osdMark-" + editor.element + "-kind"
   Layout.fillWidth: true
   spacing: 6
   Repeater {
    model: editor.kinds
    Rectangle {
     id: tile
     required property var modelData
     readonly property bool chosen: (editor.look[editor.kindKey] || editor.kinds[0].value) === modelData.value
     objectName: "osdMark-" + editor.element + "-kind-" + modelData.value
     width: editor.element === "horizon" ? 92 : 56; height: theme.target + 8
     radius: 8
     color: "#0b1420"
     border.color: chosen ? theme.accent : theme.line
     border.width: chosen ? 2 : 1
     Accessible.name: modelData.label
     Canvas {
      anchors.fill: parent; anchors.margins: 3
      property string kind: tile.modelData.value
      property color ink: editor.inkFor(editor.look.color)
      onInkChanged: requestPaint()
      onPaint: {
       var ctx = getContext("2d")
       ctx.reset()
       ctx.save(); ctx.beginPath(); ctx.rect(0, 0, width, height); ctx.clip()
       if (editor.element === "horizon") {
        if (kind === "rollarc") markPainter.horizon(ctx, kind, width / 2, height - 9, width * 0.62, height * 0.7, 12, 0, true, ink, 1.5, 7)
        else if (kind === "ladder" || kind === "hud") markPainter.horizon(ctx, kind, width / 2 - 6, height / 2, width * 0.7, height * 2.6, 12, 0, true, ink, 1.5, 7)
        else markPainter.horizon(ctx, kind, width / 2, height / 2 + 4, width * 0.78, height * 0.7, 12, 0, true, ink, 1.5, 7)
       } else {
        var side = Math.min(width, height) - 6
        ctx.translate((width - side) / 2, (height - side) / 2)
        markPainter.reticle(ctx, kind, side, ink, 1.5)
       }
       ctx.restore()
      }
     }
     MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: station.setOSDMark(editor.element, editor.kindKey, tile.modelData.value) }
     HoverHint { text: tile.modelData.label; delay: 400 }
    }
   }
  }
  Text { text: "Колір"; color: theme.textDim }
  ComboBox { objectName: "osdMark-" + editor.element + "-color"; Layout.fillWidth: true; model: editor.colors.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.colors, editor.look.color); onActivated: function(i) { station.setOSDMark(editor.element, "color", editor.colors[i].value) } }
  // How far up the camera looks (only the pilot knows): the horizon lies where the real one is in the picture.
  Text { visible: editor.element === "horizon"; text: "Нахил камери вгору"; color: theme.textDim }
  SpinBox {
   objectName: "osdMark-" + editor.element + "-tilt"
   visible: editor.element === "horizon"
   Layout.fillWidth: true
   from: 0; to: 60; stepSize: 5; editable: true
   value: Number(editor.look.tilt) || 0
   textFromValue: function(v) { return v + "°" }
   valueFromText: function(t) { return parseInt(t) || 0 }
   onValueModified: station.setOSDMark("horizon", "tilt", value)
   HoverHint { delay: 400; text: "На скільки градусів камера дивиться вгору від корпусу дрона (видно на рамі). Тоді лінія горизонту лягає на справжній горизонт на відео." }
  }
  Text { text: "Розмір"; color: theme.textDim }
  ComboBox { objectName: "osdMark-" + editor.element + "-size"; Layout.fillWidth: true; model: editor.sizes.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.sizes, editor.look.size); onActivated: function(i) { station.setOSDMark(editor.element, "size", editor.sizes[i].value); station.setOSDMark(editor.element, "thickness", editor.lines[i].value) } }
 }

 // A numbered card: a title, a line of explanation, then its settings.
 component Card: Rectangle {
  id: card
  property string title: ""
  property string hint: ""
  default property alias content: body.data
  Layout.fillWidth: true
  implicitHeight: cardColumn.implicitHeight + 24
  radius: theme.radius
  color: theme.surface2
  border.color: theme.line
  ColumnLayout {
   id: cardColumn
   anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
   anchors.margins: 12
   spacing: 8
   Text { text: card.title; color: theme.text; font.bold: true; font.pixelSize: 15 }
   Text { visible: card.hint !== ""; text: card.hint; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   ColumnLayout { id: body; Layout.fillWidth: true; spacing: 8 }
  }
 }
}
