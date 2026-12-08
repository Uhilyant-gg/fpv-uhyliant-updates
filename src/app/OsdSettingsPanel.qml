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
  {name:"link", label:"Радіолінк пульта (LQ, RSSI)", shortLabel:"Радіолінк", hint:"Якість радіолінку між пультом і дроном: LQ — скільки відсотків пакетів дійшло, RSSI — сила сигналу. Жовтий — LQ близько до порогу з картки 7 (менше ніж на 15 вище), червоний — нижче порогу «Якість лінку (LQ)». Дані — з польотника."},
  {name:"ipLink", label:"Зв’язок по IP: пінг і втрати (⇄ — керування по IP)", shortLabel:"Зв’язок IP", hint:"Зв’язок станції з камерою через мережу: пінг (за скільки мс камера відповідає) і втрати відео. «IP⇄» — дроном керують через станцію. Жовтий — пінг від 120 мс або втрати від 1 %, червоний — пінг від 250 мс або втрати від 5 %. Дані — станція міряє сама."},
  {name:"ipControl", label:"Керування по IP: скільки мс тому камера отримала команду пульта, втрати", shortLabel:"Керування IP", hint:"Видно лише коли ввімкнено «Керування дроном через станцію». Скільки мс тому камера отримала останню команду пульта і скільки команд загубилося. Жовтий — від 100 мс або від 1 % втрат, червоний — від 300 мс, від 5 % втрат, «FAILSAFE», «зв’язку немає» або «камера не відповідає». Дані — від агента на камері, двічі на секунду."},
  {name:"arm", label:"Стан ARM", shortLabel:"ARM", hint:"Чи заармлено дрон: «активний» — мотори можуть крутитися, «вимкнений» — ні, «застаріло» — польотник давно не надсилав цих даних. Дані — з польотника."},
  {name:"mode", label:"Режим польоту", shortLabel:"Режим", hint:"Режим польоту, увімкнений зараз на польотнику (наприклад, ANGLE, ACRO, RTH). Дані — з польотника."},
  {name:"battery", label:"Акумулятор", hint:"Напруга акумулятора і скільки заряду лишилося. Жовтий — близько до порогів з картки 7 (менше ніж на 10 % або на 0,15 В на банку вище), червоний — нижче порогу «Заряд батареї» або «Напруга на банку». Дані — з польотника."},
  {name:"gps", label:"GPS і супутники", shortLabel:"GPS", hint:"Чи є GPS-фікс (дрон знає, де він) і скільки супутників видно. Дані — з польотника."},
  {name:"altitude", label:"Висота", hint:"Висота над точкою зльоту, у метрах. Дані — з польотника."},
  {name:"speed", label:"Швидкість", hint:"Швидкість над землею за GPS, км/год. Дані — з польотника."},
  {name:"heading", label:"Напрямок", hint:"Куди дивиться ніс дрона, у градусах: 0° — північ, 90° — схід. Дані — з польотника."},
  {name:"video", label:"Стан відео", shortLabel:"Відео", hint:"Чи йде відео з камери: «активне», «перевіряється» (станція чекає кадрів) або «немає». Дані — відеоплеєр станції."},
  {name:"starlink", label:"Starlink: стан", shortLabel:"Starlink", hint:"Стан антени Starlink і затримка до інтернету. Видно, коли станція бачить антену. Дані — від антени Starlink."},
  {name:"starlinkQuality", label:"Starlink: якість", shortLabel:"Starlink якість", hint:"Яку частку неба закривають перешкоди, втрати пакетів і швидкість: ↓ отримання, ↑ відправлення, Мбіт/с. Дані — від антени Starlink."},
  {name:"starlinkSignal", label:"Starlink: сигнал і GPS антени", shortLabel:"Starlink сигнал", hint:"Сила сигналу супутника («добрий», «слабкий», «довго слабкий») і скільки GPS-супутників бачить сама антена. Дані — від антени Starlink."},
  {name:"homeDistance", label:"Відстань до точки повернення", shortLabel:"Відстань додому", hint:"Скільки метрів до точки повернення (звідки злетів дрон) і стрілка — у який бік до неї летіти. Дані — з польотника."},
  {name:"reticle", label:"Приціл", hint:"Позначка в центрі картинки: туди дивиться камера. Вигляд — у картці 6. Даних не потребує."},
  {name:"horizon", label:"Лінія горизонту", shortLabel:"Горизонт", hint:"Лінія штучного горизонту: нахиляється разом із дроном, показує крен і тангаж. Вигляд — у картці 6. Дані — з польотника."}
 ]
 property var layoutOptions: [
  {value:"corners", label:"По кутах (рекомендовано)"},
  {value:"top-left", label:"Стовпчиком зліва вгорі"},
  {value:"top-right", label:"Стовпчиком справа вгорі"},
  {value:"bottom-left", label:"Стовпчиком зліва внизу"},
  {value:"bottom-right", label:"Стовпчиком справа внизу"}
 ]
 function layoutIndex(value) {
  for (var i = 0; i < layoutOptions.length; i++) if (layoutOptions[i].value === value) return i
  return 0
 }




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
         background: Rectangle { radius: theme.radius; color: parent.checked ? theme.hover : theme.surface; border.color: parent.checked ? theme.accent : theme.line; border.width: parent.checked ? 2 : 1 }
         contentItem: ColumnLayout {
          id: sourceText
          spacing: 2
          Text { text: (parent.parent.checked ? "● " : "○ ") + modelData.title; color: theme.text; font.bold: true; font.pixelSize: 14 }
          Text { visible: parent.parent.checked; text: modelData.detail; color: theme.textDim; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true }
         }
        }
       }
       Text {
        objectName: "osdFcState"
        text: typeof fcOsd !== "undefined" && fcOsd !== null && fcOsd.active ? "Польотник надсилає свій OSD." : "Польотник зараз не надсилає свій OSD. Щоб він з’явився, у польотнику має бути ввімкнений MSP DisplayPort на порту камери."
        color: theme.textDim; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
       Text { text: "Відео з камери не змінюється. Якщо її OSD вбудоване в зображення, прибрати його тут неможливо."; color: theme.textDim; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true }
      }

      Card {
       id: fcLookCard
       objectName: "osdCardFcLook"
       title: "3 · OSD польотника: шрифт і колір"
       hint: "Як станція малює екран OSD з польотника: справжніми шрифтами OSD, як окуляри (кожна клітинка — значок з номером, який надіслав польотник). Діє в усіх варіантах «Що показувати», на другому дисплеї і в записі з OSD."
       readonly property var look: station.osdFcLook
       readonly property var fonts: station.osdFcFonts
       readonly property var chosen: fonts.find(function(f) { return f.value === look.font }) || fonts[0]
       readonly property string fcVariant: typeof fcOsd !== "undefined" && fcOsd !== null ? (fcOsd.variant || "") : ""
       readonly property var fcNames: ({BTFL: "Betaflight", INAV: "INAV", ARDU: "ArduPilot"})
       property string importText: ""
       RowLayout {
        Layout.fillWidth: true; spacing: 10
        Text { text: "Шрифт"; color: theme.text; Layout.preferredWidth: 110 }
        ComboBox {
         id: fcFontBox
         objectName: "osdFcFont"
         Layout.fillWidth: true
         model: fcLookCard.fonts.map(function(o) { return o.label })
         currentIndex: Math.max(0, fcLookCard.fonts.findIndex(function(o) { return o.value === fcLookCard.look.font }))
         onActivated: function(index) { station.setOSDFcLook("font", fcLookCard.fonts[index].value) }
         HoverHint { text: "«Автоматично» бере шрифт саме того польотника, що підключений (Betaflight, INAV чи ArduPilot), і HD-шрифт, коли польотник малює HD-сітку. Вбудовані: HD-шрифти окулярів HDZero і аналогові шрифти самих Betaflight, INAV, ArduPilot." }
        }
       }
       Text {
        objectName: "osdFcFontMismatch"
        readonly property string fontFc: fcLookCard.chosen ? (fcLookCard.chosen.fc || "") : ""
        visible: fontFc !== "" && fcLookCard.fcVariant !== "" && fcLookCard.fcNames[fcLookCard.fcVariant] !== undefined && fontFc !== fcLookCard.fcVariant
        text: "Цей шрифт для " + (fcLookCard.fcNames[fontFc] || fontFc) + ", а польотник — " + (fcLookCard.fcNames[fcLookCard.fcVariant] || fcLookCard.fcVariant) + ": значки можуть не збігатися."
        color: theme.warn; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
       RowLayout {
        Layout.fillWidth: true; spacing: 8
        Item { Layout.preferredWidth: 110 }
        Button {
         objectName: "osdFcImport"
         text: "Завантажити шрифт з окулярів…"
         onClicked: fcFontDialog.open()
         HoverHint { text: "Шрифт OSD з карти пам’яті окулярів: папка userfont Walksnail (виберіть font_update.ini — додадуться всі шрифти з неї), PNG для DJI/WTFOS, BMP HDZero або аналоговий .mcm. Станція копіює його у свою папку даних." }
        }
        Button {
         objectName: "osdFcRemove"
         visible: fcLookCard.chosen !== undefined && fcLookCard.chosen.own === true
         text: "Прибрати цей шрифт"
         onClicked: station.removeOSDFcFont(fcLookCard.look.font)
        }
        Item { Layout.fillWidth: true }
        FileDialog {
         id: fcFontDialog
         objectName: "osdFcFontDialog"
         title: "Шрифт OSD з окулярів"
         fileMode: FileDialog.OpenFiles
         nameFilters: ["Шрифти OSD (*.ini *.png *.bmp *.mcm)", "Усі файли (*)"]
         onAccepted: fcLookCard.importText = station.importOSDFcFonts(selectedFiles).text
        }
       }
       Text {
        objectName: "osdFcImportResult"
        visible: fcLookCard.importText !== ""
        text: fcLookCard.importText
        color: theme.textDim; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
       RowLayout {
        Layout.fillWidth: true; spacing: 6
        Text { text: "Колір"; color: theme.text; Layout.preferredWidth: 110 }
        Button {
         objectName: "osdFcColor-font"
         implicitWidth: 108; implicitHeight: 34
         onClicked: station.setOSDFcLook("color", "font")
         background: Rectangle { radius: 8; color: "#202a33"; border.color: fcLookCard.look.color === "font" ? theme.accent : theme.line; border.width: fcLookCard.look.color === "font" ? 3 : 1 }
         contentItem: Text { text: "Як у шрифті"; color: theme.text; font.bold: true; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
         HoverHint { text: "Кольори самого шрифту (кольорові значки батареї, GPS тощо лишаються кольоровими)." }
        }
        Repeater {
         model: [
          {value: "white", color: "#ffffff", hint: "Білий"},
          {value: "green", color: "#5cf08f", hint: "Зелений"},
          {value: "yellow", color: "#ffe14d", hint: "Жовтий"},
          {value: "cyan", color: "#6fe7ff", hint: "Блакитний"},
          {value: "red", color: "#ff4d4d", hint: "Червоний"}
         ]
         delegate: Button {
          required property var modelData
          objectName: "osdFcColor-" + modelData.value
          implicitWidth: 40; implicitHeight: 34
          onClicked: station.setOSDFcLook("color", modelData.value)
          background: Rectangle { radius: 8; color: "#202a33"; border.color: fcLookCard.look.color === modelData.value ? theme.accent : theme.line; border.width: fcLookCard.look.color === modelData.value ? 3 : 1 }
          contentItem: Text { text: "Aa"; color: modelData.color; font.bold: true; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; style: Text.Outline; styleColor: "black" }
          HoverHint { text: modelData.hint }
         }
        }
        Button {
         objectName: "osdFcColor-custom"
         implicitWidth: 64; implicitHeight: 34
         onClicked: { fcColorDialog.selectedColor = fcLookCard.look.custom || "#ff9f1a"; fcColorDialog.open() }
         background: Rectangle { radius: 8; color: "#202a33"; border.color: fcLookCard.look.color === "custom" ? theme.accent : theme.line; border.width: fcLookCard.look.color === "custom" ? 3 : 1 }
         contentItem: Text { text: "Свій"; color: fcLookCard.look.custom || "#ff9f1a"; font.bold: true; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; style: Text.Outline; styleColor: "black" }
         HoverHint { text: "Вибрати будь-який колір." }
        }
        Item { Layout.fillWidth: true }
        ColorDialog {
         id: fcColorDialog
         objectName: "osdFcColorDialog"
         title: "Колір OSD польотника"
         onAccepted: {
          var c = selectedColor
          var hex = "#" + [c.r, c.g, c.b].map(function(v) { var h = Math.round(v * 255).toString(16); return h.length < 2 ? "0" + h : h }).join("")
          station.setOSDFcLook("custom", hex)
          station.setOSDFcLook("color", "custom")
         }
        }
       }
       RowLayout {
        Layout.fillWidth: true; spacing: 10
        Text { text: "Обведення"; color: theme.text; Layout.preferredWidth: 110 }
        ComboBox {
         objectName: "osdFcOutline"
         Layout.fillWidth: true
         readonly property var options: [
          {value: "font", label: "Як у шрифті"},
          {value: "thick", label: "Товща чорна обводка"},
          {value: "shadow", label: "М’яка тінь"},
          {value: "box", label: "Темна підкладка під текстом"}
         ]
         model: options.map(function(o) { return o.label })
         currentIndex: Math.max(0, options.findIndex(function(o) { return o.value === fcLookCard.look.outline }))
         onActivated: function(index) { station.setOSDFcLook("outline", options[index].value) }
        }
       }
       RowLayout {
        Layout.fillWidth: true; spacing: 10
        Text { text: "Непрозорість " + Math.round((fcLookCard.look.opacity !== undefined ? fcLookCard.look.opacity : 1) * 100) + "%"; color: theme.text; Layout.preferredWidth: 110; wrapMode: Text.WordWrap }
        Slider {
         objectName: "osdFcOpacity"
         Layout.fillWidth: true
         from: 0.3; to: 1.0; stepSize: 0.05
         value: fcLookCard.look.opacity !== undefined ? fcLookCard.look.opacity : 1.0
         onMoved: station.setOSDFcLook("opacity", value)
        }
       }
       Text {
        objectName: "osdFcFontLicences"
        text: "Вбудовані шрифти: HD — з прошивки окулярів HDZero (ліцензія MIT); аналогові — з Betaflight, INAV і ArduPilot (GPL-3.0). Тексти ліцензій — у папці програми fonts."
        color: theme.textDim; font.pixelSize: 10; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
      }

      Card {
       objectName: "osdCardLook"
       title: "4 · Вигляд плиток станції"
       RowLayout {
        Layout.fillWidth: true; spacing: 10
        Text { text: "Розмір " + Math.round(station.osdScale * 100) + "%"; color: theme.text; Layout.preferredWidth: 110 }
        Slider {
         id: scaleSlider
         objectName: "osdScaleSlider"
         Layout.fillWidth: true
         from: 0.7; to: 2.0; stepSize: 0.05
         value: station.osdScale
         onMoved: station.setOSDStyle(station.osdOpacity, value)  // the elements have no background: only the size
        }
       }
       RowLayout {
        Layout.fillWidth: true; spacing: 6
        Text { text: "Колір"; color: theme.text; Layout.preferredWidth: 110 }
        Repeater {
         model: [
          {value: "auto", label: "Авто", color: "white"},
          {value: "white", label: "", color: "white"},
          {value: "yellow", label: "", color: "#ffe14d"},
          {value: "green", label: "", color: "#5cf08f"},
          {value: "cyan", label: "", color: "#6fe7ff"}
         ]
         delegate: Button {
          required property var modelData
          objectName: "osdColor-" + modelData.value
          implicitWidth: modelData.label ? 60 : 40; implicitHeight: 34
          onClicked: station.setOSDFontColor(modelData.value)
          background: Rectangle { radius: 8; color: "#202a33"; border.color: station.osdFontColor === modelData.value ? theme.accent : theme.line; border.width: station.osdFontColor === modelData.value ? 3 : 1 }
          contentItem: Text { text: modelData.label || "Aa"; color: modelData.color; font.bold: true; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; style: Text.Outline; styleColor: "black" }
          HoverHint { text: modelData.value === "auto" ? "Білий із чорним обведенням: читається на будь-якому фоні." : "Колір цифр і підписів OSD." }
         }
        }
        Item { Layout.fillWidth: true }
       }
       Switch {
        objectName: "videoSharpen"
        text: "Чіткість відео (на відеокарті ПК)"
        Layout.fillWidth: true
        checked: station.videoSharpen === true
        onToggled: station.setVideoSharpen(checked)
        HoverHint { text: "Станція підкреслює дрібні деталі відео на відеокарті: затримки не додає, камеру не змінює. На запису «усе як на екрані» теж." }
       }
       Switch { objectName: "osdOutline"; text: "Обведення літер (краще видно на сонці)"; Layout.fillWidth: true; checked: station.osdOutline || station.osdFontColor === "auto"; enabled: station.osdFontColor !== "auto"; onToggled: station.setOSDOutline(checked) }
       RowLayout {
        Layout.fillWidth: true; spacing: 10
        Text { text: "Де стоять спочатку"; color: theme.text; Layout.preferredWidth: 110; wrapMode: Text.WordWrap }
        ComboBox {
         objectName: "osdLayoutSelector"
         Layout.fillWidth: true
         model: root.layoutOptions.map(function(option) { return option.label })
         currentIndex: root.layoutIndex(station.osdPosition)
         onActivated: function(index) { station.setOSDPosition(root.layoutOptions[index].value) }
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
       title: "5 · Елементи на екрані"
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
       title: "6 · Горизонт і приціл"
       hint: "Завжди в центрі картинки. Показати чи сховати — галочками «Приціл» і «Горизонт» у картці 5."
       Text { objectName: "osdMarksTitle"; visible: false; text: "Горизонт і приціл" }
       MarkEditor {
        element: "reticle"; title: "Приціл"; kindKey: "shape"
        kinds: [{value: "cross", label: "Хрестик"}, {value: "dot", label: "Крапка"}, {value: "circle", label: "Коло з крапкою"}, {value: "brackets", label: "Кутові дужки"}, {value: "fpm", label: "«Пташка»"},
                {value: "tee", label: "Т-подібний"}, {value: "chevron", label: "Шеврон «^»"}, {value: "diamond", label: "Ромб з крапкою"}]
       }
       MarkEditor {
        element: "horizon"; title: "Лінія горизонту"; kindKey: "type"
        kinds: [{value: "wings", label: "Лінія з «крилами»"}, {value: "ladder", label: "Зі шкалою нахилу"}, {value: "rollarc", label: "Зі шкалою крену (дуга)"},
                {value: "dotted", label: "Пунктирна (як у Betaflight)"}, {value: "sidebars", label: "З бічними рамками (як в INAV)"}]
       }
      }

      Card {
       objectName: "osdCardAlerts"
       title: "7 · Попередження в польоті"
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
        Text { text: "Банок в акумуляторі (0 — не задано)"; color: theme.text; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        SpinBox {
         objectName: "alertCellCount"
         from: 0; to: 12; editable: true
         value: station.alertThresholds.cellCount
         onValueModified: station.setAlertThreshold("cellCount", value)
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
        else if (kind === "ladder") markPainter.horizon(ctx, kind, width / 2 - 6, height / 2, width * 0.7, height * 2.6, 12, 0, true, ink, 1.5, 7)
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
  Text { text: "Розмір"; color: theme.textDim }
  ComboBox { objectName: "osdMark-" + editor.element + "-size"; Layout.fillWidth: true; model: editor.sizes.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.sizes, editor.look.size); onActivated: function(i) { station.setOSDMark(editor.element, "size", editor.sizes[i].value) } }
  Text { text: "Товщина"; color: theme.textDim }
  ComboBox { objectName: "osdMark-" + editor.element + "-thickness"; Layout.fillWidth: true; model: editor.lines.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.lines, editor.look.thickness); onActivated: function(i) { station.setOSDMark(editor.element, "thickness", editor.lines[i].value) } }
  Text { text: "Прозорість"; color: theme.textDim }
  Slider { objectName: "osdMark-" + editor.element + "-opacity"; Layout.fillWidth: true; from: 0.1; to: 1.0; stepSize: 0.05; value: editor.look.opacity === undefined ? 0.9 : editor.look.opacity; onMoved: station.setOSDMark(editor.element, "opacity", value) }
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
