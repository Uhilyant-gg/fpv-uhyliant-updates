import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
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
  {name:"horizon", label:"Штучний горизонт", shortLabel:"Горизонт"}
 ]
 property var aspectRatios: [16 / 9, 4 / 3, 1, 9 / 16]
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

 function elementLabel(name) {
  for (var i = 0; i < elementOptions.length; i++) {
   if (elementOptions[i].name === name) return elementOptions[i].label
  }
  return name
 }

 function layoutIssueText(issue) {
  if (issue.kind === "safe-area") return elementLabel(issue.name) + " виходить за безпечну область"
  return elementLabel(issue.first) + " перекриває " + elementLabel(issue.second)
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
    Layout.preferredWidth: 360
    Layout.fillHeight: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    clip: true
    ColumnLayout {
     width: settingsScroll.availableWidth - 12
     spacing: 10

     // --- presets -------------------------------------------------------------
     Text { text: "Пресет OSD"; color: theme.text; font.bold: true; font.pixelSize: 15 }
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
      onMoved: station.setOSDStyle(1 - opacitySlider.value, value)
     }
     Text { text: "Прозорість підкладки: " + Math.round((1 - station.osdOpacity) * 100) + "%"; color: theme.text; font.bold: true }
     Slider {
      id: opacitySlider
      objectName: "osdTransparencySlider"
      Layout.fillWidth: true
      from: 0
      to: 1
      stepSize: 0.05
      value: 1 - station.osdOpacity
      onMoved: station.setOSDStyle(1 - value, scaleSlider.value)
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
     Text { text: "Елементи можна перетягнути на попередньому перегляді або прямо на екрані польоту кнопкою «OSD» на лівій панелі. Вони прилипають до сусідніх елементів і країв."; color: theme.textDim; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12 }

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

   ColumnLayout {
    Layout.fillWidth: true
    Layout.fillHeight: true
    spacing: 6
    Text { text: "Попередній перегляд · екран польоту"; color: theme.text; font.bold: true }
     RowLayout {
     Layout.fillWidth: true
      Text { text: "Формат перевірки"; color: theme.text }
      ComboBox {
       id: aspectSelector
       objectName: "osdPreviewAspectSelector"
       Layout.preferredWidth: 220
       model: ["Широкий 16:9", "Класичний 4:3", "Квадрат 1:1", "Вертикальний 9:16"]
     }
      Item { Layout.fillWidth: true }
     }
     Item {
      id: previewHost
      objectName: "osdPreviewHost"
      Layout.fillWidth: true
      Layout.fillHeight: true
      Layout.minimumHeight: 150

      Rectangle {
       id: preview
       objectName: "osdPreviewViewport"
       property real aspectRatio: root.aspectRatios[aspectSelector.currentIndex]
       width: Math.min(previewHost.width, previewHost.height * aspectRatio)
       height: Math.min(previewHost.height, previewHost.width / aspectRatio)
       anchors.centerIn: parent
       gradient: Gradient {
        GradientStop { position: 0; color: theme.line }
        GradientStop { position: 0.55; color: "#9db4b1" }
        GradientStop { position: 0.56; color: "#465c45" }
        GradientStop { position: 1; color: theme.okTint }
       }
       border.color: theme.line
       clip: true
       Rectangle {
        anchors.fill: parent
        anchors.leftMargin: previewOsd.safeMarginX
        anchors.rightMargin: previewOsd.safeMarginX
        anchors.topMargin: previewOsd.safeMarginY
        anchors.bottomMargin: previewOsd.safeMarginY
        color: "transparent"
        border.color: "#a9e3f2"
        border.width: 1
        z: 1
       }
       OsdOverlay {
        id: previewOsd
        objectName: "osdPreviewOverlay"
        anchors.fill: parent
        editing: true
        source: station.osdSourceMode
        fontColor: station.osdFontColor
        outline: station.osdOutline || station.osdFontColor === "auto"
        thresholds: station.alertThresholds
        positions: station.osdElements
        enabledElements: station.osdEnabledElements
        corner: station.osdPosition
        telemetry: ({connected:true, provider:"MAVLink", armed:false, flightMode:"STABILIZE", batteryVoltage:15.8, batteryRemaining:82, linkQuality:96, gpsFix:3, satellites:12, altitude:124, groundSpeed:12.4, heading:348, roll:7, pitch:-3, yaw:348, homeDistance:86})
        video: ({streamId:"preview", state:"playing"})
        opacityValue: station.osdOpacity
        scaleFactor: station.osdScale
        starlinkAvailable: true
        starlinkStatus: ({stateText: "на зв’язку", latencyMs: 42, dropPct: 0.1, downMbps: 120, upMbps: 12, obstructedPct: 0.3})
        starlinkSafety: ({blocked: false, text: "", progress: 0})
        onPositionChanged: function(name, x, y) { station.setOSDElementPosition(name, x, y) }
       }
     }
     }
     Text {
      objectName: "osd-layout-warning"
      visible: previewOsd.layoutIssues.length > 0
      text: {
       var messages = []
       for (var i = 0; i < previewOsd.layoutIssues.length; i++) messages.push(root.layoutIssueText(previewOsd.layoutIssues[i]))
       return messages.join(" · ") + ". Перетягніть позначені елементи на вільне місце."
      }
      color: theme.warn
      wrapMode: Text.WordWrap
      Layout.fillWidth: true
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

  Text {
   text: "Попередній перегляд показує лише розкладку з прикладами значень. Зміни зберігаються в активний пресет автоматично."
   color: theme.textDim
   font.pixelSize: 13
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
}
