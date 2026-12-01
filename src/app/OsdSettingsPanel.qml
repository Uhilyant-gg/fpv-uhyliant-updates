import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal arrangeOnScreen()
 property var elementOptions: [
  {name:"link", label:"Стан зв’язку", shortLabel:"Зв’язок"},
  {name:"arm", label:"Стан ARM", shortLabel:"ARM"},
  {name:"mode", label:"Режим польоту", shortLabel:"Режим"},
  {name:"battery", label:"Акумулятор"},
  {name:"gps", label:"GPS і супутники", shortLabel:"GPS"},
  {name:"altitude", label:"Висота"},
  {name:"speed", label:"Швидкість"},
  {name:"heading", label:"Напрямок"},
  {name:"video", label:"Стан відео", shortLabel:"Відео"},
  {name:"starlink", label:"Starlink: стан", shortLabel:"Starlink"},
  {name:"starlinkQuality", label:"Starlink: якість", shortLabel:"Starlink якість"},
  {name:"homeDistance", label:"Відстань до точки повернення", shortLabel:"Відстань додому"},
  {name:"reticle", label:"Приціл"},
  {name:"horizon", label:"Лінія горизонту", shortLabel:"Горизонт"}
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

  Text {
   text: "Вибраний пресет OSD діє, доки не оберете інший; усі зміни зберігаються в ньому самі. Відео з камери не змінюється."
   color: theme.textDim
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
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
    ColumnLayout {
     width: settingsScroll.availableWidth - 12
     spacing: 10

     // Arranging is done right on the flight screen.
     Button {
      objectName: "osdArrangeOnScreen"
      text: "Розставити елементи на екрані польоту"
      font.bold: true
      Layout.fillWidth: true
      Layout.preferredHeight: theme.target
      onClicked: root.arrangeOnScreen()
     }
     // --- presets -------------------------------------------------------------
     Text { text: "Пресет OSD"; color: theme.text; font.bold: true; font.pixelSize: 15 }
     Text { text: "Вибраний пресет запам’ятовується для цього пристрою і вмикається сам наступного разу."; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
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
     }
     RowLayout {
      Layout.fillWidth: true; spacing: 4
      Button { text: "Перейменувати"; flat: true; onClicked: { nameDialog.mode = "rename"; presetName.text = osdPresets.activeName; nameDialog.open() } }
      Button { text: "Копія"; flat: true; onClicked: osdPresets.duplicate(osdPresets.activeId) }
      Item { Layout.fillWidth: true }
      Button { objectName: "osdPresetDelete"; text: "Видалити"; flat: true; enabled: osdPresets.presets.length > 1; onClicked: osdPresets.remove(osdPresets.activeId); HoverHint { text: "Останній пресет видалити не можна." } }
     }
     Text { visible: osdPresets.message !== ""; text: osdPresets.message; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }

     // --- source --------------------------------------------------------------
     Text { text: "Що показувати"; color: theme.text; font.bold: true; font.pixelSize: 15; Layout.topMargin: 6 }
     Repeater {
      model: [
       {value: "fc", title: "OSD польотника", detail: "Як в окулярах: екран OSD з польотника (MSP DisplayPort). Якщо польотник його не надсилає — дані польотника плитками."},
       {value: "video", title: "Лише OSD у відео", detail: "Станція нічого не домальовує: видно тільки те, що камера вже вбудувала в зображення."},
       {value: "both", title: "Польотника і плитки станції", detail: "Екран OSD польотника разом із плитками станції."}
      ]
      delegate: Button {
       required property var modelData
       objectName: "osdSource-" + modelData.value
       Layout.fillWidth: true
       implicitHeight: sourceText.implicitHeight + 18
       checkable: true
       checked: station.osdSourceMode === modelData.value
       onClicked: station.setOSDSourceMode(modelData.value)
       background: Rectangle { radius: theme.radius; color: parent.checked ? theme.hover : theme.surface2; border.color: parent.checked ? theme.accent : theme.line; border.width: parent.checked ? 2 : 1 }
       contentItem: ColumnLayout {
        id: sourceText
        spacing: 2
        Text { text: modelData.title; color: theme.text; font.bold: true; font.pixelSize: 14 }
        Text { text: modelData.detail; color: theme.textDim; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true }
       }
      }
     }
     Text {
      objectName: "osdFcState"
      text: typeof fcOsd !== "undefined" && fcOsd !== null && fcOsd.active ? "Польотник надсилає свій OSD." : "Польотник зараз не надсилає свій OSD. Щоб він з’явився, у польотнику має бути ввімкнений MSP DisplayPort на порту камери."
      color: theme.textDim; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
     }
     Text {
      text: "Відео з камери не змінюється. Якщо її OSD вбудоване в зображення, прибрати його тут неможливо."
      color: theme.textDim
      wrapMode: Text.WordWrap
      Layout.fillWidth: true
      font.pixelSize: 11
     }

     // --- look ----------------------------------------------------------------
     Text { text: "Розмір: " + Math.round(station.osdScale * 100) + "%"; color: theme.text; font.bold: true; Layout.topMargin: 6 }
     Slider {
      id: scaleSlider
      objectName: "osdScaleSlider"
      Layout.fillWidth: true
      from: 0.7
      to: 2.0
      stepSize: 0.05
      value: station.osdScale
      onMoved: station.setOSDStyle(station.osdOpacity, value)  // the elements have no background: only the size
     }
     Text { text: "Колір шрифту"; color: theme.text; font.bold: true }
     RowLayout {
      Layout.fillWidth: true; spacing: 6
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
        implicitWidth: modelData.label ? 64 : 44; implicitHeight: 36
        onClicked: station.setOSDFontColor(modelData.value)
        background: Rectangle { radius: 8; color: "#202a33"; border.color: station.osdFontColor === modelData.value ? theme.accent : theme.line; border.width: station.osdFontColor === modelData.value ? 3 : 1 }
        contentItem: Text { text: modelData.label || "Aa"; color: modelData.color; font.bold: true; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; style: Text.Outline; styleColor: "black" }
        HoverHint { text: modelData.value === "auto" ? "Білий із чорним обведенням: читається на будь-якому фоні." : "Колір цифр і підписів OSD." }
       }
      }
     }
     Switch { objectName: "osdOutline"; text: "Обведення літер (краще видно на сонці)"; Layout.fillWidth: true; checked: station.osdOutline || station.osdFontColor === "auto"; enabled: station.osdFontColor !== "auto"; onToggled: station.setOSDOutline(checked) }

     Text { text: "Початкове розміщення"; color: theme.text; font.bold: true }
     ComboBox {
      objectName: "osdLayoutSelector"
      Layout.fillWidth: true
      model: root.layoutOptions.map(function(option) { return option.label })
      currentIndex: root.layoutIndex(station.osdPosition)
      onActivated: function(index) { station.setOSDPosition(root.layoutOptions[index].value) }
     }
     Text { text: "Елементи перетягуються прямо на екрані польоту плиткою з рукою на лівій панелі. Вони стають рівно по дрібній сітці."; color: theme.textDim; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12 }

     Text { text: "Елементи"; color: theme.text; font.bold: true; font.pixelSize: 15 }
     GridLayout {
      columns: 2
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
       }
      }
     }
     // --- the reticle and the horizon line: always in the centre, their look here -----------
     Text { objectName: "osdMarksTitle"; text: "Горизонт і приціл"; color: theme.text; font.bold: true; font.pixelSize: 15; Layout.topMargin: 8 }
     Text { text: "Завжди в центрі картинки. Показати чи сховати — галочками «Приціл» і «Горизонт» вище."; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     MarkEditor {
      element: "reticle"; title: "Приціл"; kindKey: "shape"
      kinds: [{value: "cross", label: "Хрестик"}, {value: "dot", label: "Крапка"}, {value: "circle", label: "Коло з крапкою"}, {value: "brackets", label: "Кутові дужки"}, {value: "fpm", label: "«Пташка»"}]
     }
     MarkEditor {
      element: "horizon"; title: "Лінія горизонту"; kindKey: "type"
      kinds: [{value: "wings", label: "Лінія з «крилами»"}, {value: "ladder", label: "Зі шкалою нахилу"}, {value: "skyground", label: "Небо й земля"}]
     }
     Button {
      text: "Стандартні налаштування"
      Layout.fillWidth: true
      onClicked: station.resetOSDStyle()
     }

     Text { text: "Попередження в польоті"; color: theme.text; font.bold: true; font.pixelSize: 15; Layout.topMargin: 8 }
     Text {
      text: "Значення 0 вимикає попередження. Спрацьовують лише свіжі дані телеметрії. Біля порогу батарея і зв’язок на OSD жовтіють, за порогом — червоніють."
      color: theme.textDim; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 11
     }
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
      Text { text: "Кількість банок акумулятора (0 — не задано)"; color: theme.text; Layout.fillWidth: true; wrapMode: Text.WordWrap }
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
       textFromValue: function(v) { return (v / 100).toFixed(2) }
       valueFromText: function(text) { return Math.round(Number(String(text).replace(",", ".")) * 100) }
       onValueModified: station.setAlertThreshold("cellVoltageMin", value / 100)
      }
     }
     Button {
      text: "Стандартні пороги попереджень"
      Layout.fillWidth: true
      onClicked: station.resetAlertThresholds()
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
  background: Rectangle { color: theme.surface; radius: 14; border.color: theme.lineStrong }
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
  Layout.fillWidth: true
  columns: 2; columnSpacing: 10; rowSpacing: 4
  Text { text: editor.title; color: theme.text; font.bold: true; Layout.columnSpan: 2; Layout.topMargin: 4 }
  Text { text: "Вигляд"; color: theme.textDim }
  ComboBox { objectName: "osdMark-" + editor.element + "-kind"; Layout.fillWidth: true; model: editor.kinds.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.kinds, editor.look[editor.kindKey]); onActivated: function(i) { station.setOSDMark(editor.element, editor.kindKey, editor.kinds[i].value) } }
  Text { text: "Колір"; color: theme.textDim }
  ComboBox { objectName: "osdMark-" + editor.element + "-color"; Layout.fillWidth: true; model: editor.colors.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.colors, editor.look.color); onActivated: function(i) { station.setOSDMark(editor.element, "color", editor.colors[i].value) } }
  Text { text: "Розмір"; color: theme.textDim }
  ComboBox { objectName: "osdMark-" + editor.element + "-size"; Layout.fillWidth: true; model: editor.sizes.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.sizes, editor.look.size); onActivated: function(i) { station.setOSDMark(editor.element, "size", editor.sizes[i].value) } }
  Text { text: "Товщина"; color: theme.textDim }
  ComboBox { objectName: "osdMark-" + editor.element + "-thickness"; Layout.fillWidth: true; model: editor.lines.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.lines, editor.look.thickness); onActivated: function(i) { station.setOSDMark(editor.element, "thickness", editor.lines[i].value) } }
  Text { text: "Прозорість"; color: theme.textDim }
  Slider { objectName: "osdMark-" + editor.element + "-opacity"; Layout.fillWidth: true; from: 0.1; to: 1.0; stepSize: 0.05; value: editor.look.opacity === undefined ? 0.9 : editor.look.opacity; onMoved: station.setOSDMark(editor.element, "opacity", value) }
 }
}
