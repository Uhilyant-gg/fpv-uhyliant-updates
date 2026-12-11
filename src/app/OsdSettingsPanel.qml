import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

// «Налаштування OSD» (owner 2026-12-10, 5 points): a live preview of the real OSD, four cards («Що показувати»,
// «Вигляд», «Елементи», «Попередження»), the preset in the header, the battery warnings from the flight controller
// by itself, the elements in groups (osd_elements registry) and greyed while they have no data, with the reason.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal arrangeOnScreen()

 // What the flight screen shows, for the preview (Main.qml gives them; a test may leave them empty).
 property Item videoSource: null      // the main video item: its live picture under the preview's OSD
 property bool videoPlaying: false
 property var previewIpLink: ({})
 property var previewIpControl: ({})
 property var previewVideo: ({})

 // The context's objects (null in a test that does not set them).
 readonly property var fcScreen: typeof fcOsd !== "undefined" ? fcOsd : null
 readonly property bool fcActive: fcScreen !== null && fcScreen.active === true
 readonly property var live: typeof telemetryRuntime !== "undefined" && telemetryRuntime !== null ? telemetryRuntime.fields : null
 readonly property bool fcConnected: live !== null && live.connected === true
 readonly property var sample: typeof setupScreen !== "undefined" && setupScreen !== null ? setupScreen.sample : ({})
 readonly property var dish: typeof starlinkDish !== "undefined" ? starlinkDish : null
 readonly property var agent: typeof cameraAgent !== "undefined" ? cameraAgent : null
 readonly property var doctor: typeof linkDoctor !== "undefined" ? linkDoctor : null
 readonly property var logo: typeof osdLogo !== "undefined" ? osdLogo : null

 // The elements in their groups, from the registry (osd_elements.catalogue): a new element is listed by itself.
 readonly property var groups: station.osdElementCatalog
 readonly property var elementOptions: {
  var all = []
  for (var g = 0; g < groups.length; g++) all = all.concat(groups[g].elements)
  return all
 }

 function known(v) { return v !== undefined && v !== null && v !== "" }
 // Why an element has nothing to show right now ("" = its data are there): its hint says it, the row is grey.
 function missingReason(element) {
  var needs = element.needs || ""
  if (needs === "") return ""
  var l = root.live
  var fc = root.fcConnected
  if (needs === "fc") return fc ? "" : element.reason
  if (needs === "gps") return !fc ? "польотник не надсилає дані" : (known(l.gpsFix) && Number(l.gpsFix) >= 2 ? "" : element.reason)
  if (needs === "home") return !fc ? "польотник не надсилає дані" : (known(l.homeDistance) ? "" : element.reason)
  if (needs === "attitude") return fc && known(l.roll) && known(l.pitch) ? "" : element.reason
  if (needs === "linkQuality") return fc && known(l.linkQuality) ? "" : element.reason
  if (needs === "starlink") return root.dish !== null && root.dish.available === true ? "" : element.reason
  if (needs === "ip") {
   var d = root.doctor !== null ? (root.doctor.details || {}) : {}
   return d.hasStream === true || Number(root.previewIpLink.pingMs) >= 0 ? "" : element.reason
  }
  if (needs === "control") return root.agent !== null && root.agent.enabled === true ? "" : element.reason
  return ""
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  // The header: the title, the preset (point 2: a small list with ＋ and ⋯), «Закрити».
  RowLayout {
   Layout.fillWidth: true
   spacing: 6
   Text {
    text: "Налаштування OSD"
    color: theme.text
    font.pixelSize: 20
    font.bold: true
    Layout.rightMargin: 12
   }
   Text { text: "Пресет"; color: theme.textDim; font.pixelSize: 13 }
   ComboBox {
    id: presetSelector
    objectName: "osdPresetSelector"
    Layout.preferredWidth: 200
    model: osdPresets.presets.map(function(p) { return p.name })
    currentIndex: Math.max(0, osdPresets.presets.findIndex(function(p) { return p.active }))
    onActivated: function(index) { osdPresets.select(osdPresets.presets[index].id) }
    HoverHint { text: "Пресет OSD: усі зміни в цьому вікні зберігаються в ньому самі. Вибраний запам’ятовується для цього пристрою." }
   }
   Button { objectName: "osdPresetNew"; text: "＋"; implicitWidth: 40; onClicked: { nameDialog.mode = "new"; presetName.text = ""; nameDialog.open() } HoverHint { text: "Новий пресет з поточного вигляду OSD." } }
   Button {
    id: presetMore
    objectName: "osdPresetMore"
    text: "⋯"; implicitWidth: 40
    onClicked: presetMenu.popup(presetMore, 0, presetMore.height)
    HoverHint { text: "Перейменувати, копія, видалити." }
    Menu {
     id: presetMenu
     // A click outside closes the list and does nothing else (owner 2.1.14).
     modal: true; dim: false
     background: Rectangle { implicitWidth: 200; color: theme.glass; border.color: theme.lineStrong; radius: 8 }
     MenuItem { objectName: "osdPresetRename"; text: "Перейменувати"; onTriggered: { nameDialog.mode = "rename"; presetName.text = osdPresets.activeName; nameDialog.open() } }
     MenuItem { objectName: "osdPresetCopy"; text: "Зробити копію"; onTriggered: osdPresets.duplicate(osdPresets.activeId) }
     MenuItem { objectName: "osdPresetDelete"; text: "Видалити"; enabled: osdPresets.presets.length > 1; onTriggered: osdPresets.remove(osdPresets.activeId) }
    }
   }
   Text {
    objectName: "osdPresetMessage"
    visible: osdPresets.message !== ""; text: osdPresets.message; color: theme.textDim; font.pixelSize: 12
    elide: Text.ElideRight; Layout.fillWidth: true; Layout.leftMargin: 8
   }
   Item { Layout.fillWidth: osdPresets.message === "" }
   Button { text: "Закрити"; onClicked: root.closeRequested() }
  }

  ScrollView {
   id: settingsScroll
   Layout.fillWidth: true
   Layout.fillHeight: true
   contentWidth: availableWidth
   ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
   clip: true
   GridLayout {
    id: cards
    width: settingsScroll.availableWidth - theme.scrollGutter
    columns: width > 880 ? 2 : 1
    columnSpacing: 14; rowSpacing: 14

    // Left: the preview with the arranging button, then what is shown and how it looks.
    ColumnLayout {
     Layout.fillWidth: true; Layout.alignment: Qt.AlignTop; Layout.preferredWidth: 1
     spacing: 14

     // Point 1: the real OSD (the same OsdOverlay and the controller's own OSD picture) over the last video frame,
     // or over the photo «Поле з дрона» without a drone; every switch shows at once.
     Rectangle {
      id: preview
      objectName: "osdPreview"
      Layout.fillWidth: true
      Layout.preferredHeight: width * 9 / 16
      color: "black"; radius: 6; clip: true
      border.color: theme.line
      readonly property bool liveData: root.fcConnected
      Item {
       id: stage
       // The flight screen's own size, scaled down: the tiles keep their proportions to the picture.
       width: 960; height: 540
       scale: preview.width / width
       transformOrigin: Item.TopLeft
       Image {
        id: previewPhoto
        objectName: "osdPreviewPhoto"
        anchors.fill: parent
        visible: !previewVideo.visible
        source: "setup-field.jpg"
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
       }
       ShaderEffectSource {
        id: previewVideo
        objectName: "osdPreviewVideo"
        anchors.fill: parent
        visible: root.videoPlaying && root.videoSource !== null
        sourceItem: visible ? root.videoSource : null
        live: true
        hideSource: false
       }
       OsdOverlay {
        id: previewOsd
        objectName: "osdPreviewOverlay"
        anchors.fill: parent
        editing: false
        source: station.osdSourceMode
        fontColor: station.osdFontColor
        osdStyle: station.osdStyle || "classic"
        outline: station.osdOutline || station.osdFontColor === "auto"
        thresholds: station.alertThresholds
        fcActive: root.fcActive
        fcScreen: root.fcScreen
        fcFrame: root.fcScreen !== null ? root.fcScreen.frame : 0
        fcColumns: root.fcScreen !== null && root.fcScreen.columns ? root.fcScreen.columns : 30
        fcRows: root.fcScreen !== null && root.fcScreen.rows ? root.fcScreen.rows : 16
        fcLook: station.osdFcLook
        videoItem: previewVideo.visible ? previewVideo : previewPhoto
        positions: station.osdElements
        enabledElements: station.osdEnabledElements
        corner: station.osdPosition
        marks: station.osdMarks
        opacityValue: station.osdOpacity
        scaleFactor: station.osdScale
        // No drone: the setup screen's still sample numbers, so every element shows how it looks.
        telemetry: preview.liveData ? root.live : root.sample
        video: preview.liveData || root.videoPlaying ? root.previewVideo : ({state: "playing", streamId: "setup"})
        starlinkAvailable: root.dish !== null && root.dish.available === true
        starlinkStatus: root.dish !== null ? root.dish.status : ({})
        starlinkSafety: root.dish !== null ? root.dish.safety : ({})
        ipLink: root.previewIpLink
        ipControl: root.previewIpControl
       }
      }
      Rectangle {
       anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 6
       radius: 4; color: "#a0000000"
       width: previewNote.implicitWidth + 12; height: previewNote.implicitHeight + 6
       Text {
        id: previewNote
        objectName: "osdPreviewNote"
        anchors.centerIn: parent
        text: preview.liveData ? "Як на екрані польоту · живі дані" : "Як на екрані польоту · зразок, дрона немає"
        color: "white"; font.pixelSize: 11
       }
      }
     }

     PrimaryButton {
      objectName: "osdArrangeOnScreen"
      big: false
      text: "Розставити елементи на екрані польоту"
      Layout.fillWidth: true
      onClicked: root.arrangeOnScreen()
     }

     Card {
      objectName: "osdCardSource"
      title: "Що показувати"
      Repeater {
       model: [
        {value: "auto", title: "Авто", detail: root.fcActive ? "Зараз: OSD польотника на все відео — він його надсилає." : "Зараз: плитки станції — польотник не надсилає свій OSD. Щойно надішле, станція покаже його сама."},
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
         Text { text: (parent.parent.checked ? "● " : "○ ") + modelData.title + (modelData.value === "auto" ? " (радимо)" : ""); color: theme.text; font.bold: true; font.pixelSize: 14 }
         Text { visible: parent.parent.checked; text: modelData.detail; color: theme.textDim; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true }
        }
       }
      }
      // Only when the pilot chose the controller's OSD and it is missing (in «Авто» the station switches by itself).
      Text {
       objectName: "osdFcState"
       visible: !root.fcActive && (station.osdSourceMode === "fc" || station.osdSourceMode === "both")
       text: "Польотник зараз не надсилає свій OSD. Щоб він з’явився, у польотнику має бути ввімкнений MSP DisplayPort на порту камери."
       color: theme.warn; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
      }
     }

     // How the OSD looks: only what «Що показувати» shows — the controller's OSD, the station's tiles or both.
     Card {
      id: lookCard
      objectName: "osdCardLook"
      readonly property bool showFc: station.osdSourceMode !== "station"
      readonly property bool showTiles: station.osdSourceMode !== "fc"
      title: showFc && showTiles ? "Вигляд" : (showFc ? "Вигляд OSD польотника" : "Вигляд плиток станції")
      readonly property var look: station.osdFcLook
      readonly property string colorChosen: showFc ? (look.color === "font" ? "auto" : look.color) : station.osdFontColor
      readonly property string fcVariant: root.fcScreen !== null ? (root.fcScreen.variant || "") : ""
      readonly property var fcNames: ({BTFL: "Betaflight", INAV: "INAV", ARDU: "ArduPilot"})
      readonly property var fonts: station.osdFcFonts
      readonly property var chosenFont: fonts.find(function(f) { return f.value === look.font }) || fonts[0]
      // The station's own elements: one click switches the whole look (owner 2026-12-11).
      RowLayout {
       visible: lookCard.showTiles
       Layout.fillWidth: true; spacing: 6
       Text { text: "Стиль"; color: theme.text; Layout.preferredWidth: 110 }
       Repeater {
        model: [
         {value: "corners", label: "Кутки", hint: "Значки й цифри по кутах, як в окулярах DJI: батарея, що тоншає, смужки зв’язку, стрілка додому, що повертається. Центр чистий."},
         {value: "hud", label: "HUD", hint: "Як у винищувача: швидкість і висота на шкалах, що рухаються, ліворуч і праворуч від центру; решта — малими значками в кутах."},
         {value: "rings", label: "Кільця", hint: "Кільцеві шкали внизу (заряд, затримка, скільки ще летіти), стрілка додому в маленькій розі вітрів."},
         {value: "classic", label: "Класичний", hint: "Рядки тексту шрифтом OSD, як було раніше."}
        ]
        delegate: Button {
         required property var modelData
         objectName: "osdStyle-" + modelData.value
         implicitHeight: 34
         onClicked: station.chooseOSDStyle(modelData.value)
         background: Rectangle { radius: 8; color: "#202a33"; border.color: station.osdStyle === modelData.value ? theme.accent : theme.line; border.width: station.osdStyle === modelData.value ? 3 : 1 }
         contentItem: Text { text: modelData.label; color: theme.text; font.bold: station.osdStyle === modelData.value; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 10; rightPadding: 10 }
         HoverHint { text: modelData.hint }
        }
       }
       Item { Layout.fillWidth: true }
      }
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

    // Right: the elements in their groups (with the centre marks and the logo on their own rows), the warnings.
    ColumnLayout {
     Layout.fillWidth: true; Layout.alignment: Qt.AlignTop; Layout.preferredWidth: 1
     spacing: 14

     Card {
      objectName: "osdCardElements"
      title: "Елементи"
      hint: "Позначте, що показувати. Перетягуються вони прямо на екрані польоту. Сірі зараз не мають даних — чому, видно під мишкою."
      Repeater {
       model: root.groups
       delegate: ColumnLayout {
        id: groupBox
        required property var modelData
        objectName: "osdGroup-" + modelData.key
        Layout.fillWidth: true
        spacing: 0
        Text { text: groupBox.modelData.label; color: theme.textDim; font.bold: true; font.pixelSize: 12; Layout.topMargin: 4 }
        Repeater {
         model: groupBox.modelData.elements
         delegate: ElementRow { required property var modelData; element: modelData }
        }
        // The logo is the camera group's last row: one picture for the station, in a free corner by itself.
        LogoRow { visible: groupBox.modelData.key === "camera" }
       }
      }
     }

     Card {
      id: alertsCard
      objectName: "osdCardAlerts"
      title: "Попередження"
      hint: "Свої для кожного пресета OSD, тобто для кожного дрона. Поріг напруги на банку станція бере з польотника сама («з польотника»), можна вписати свій. Перемикач ховає або показує попередження, 0 у порозі теж вимикає. Біля порогу батарея і зв’язок на OSD жовтіють, за порогом — червоніють. Слабкий радіолінк і GPS станція показує сама, лише коли вони є на дроні."
      // LQ only when the controller reports it (CRSF); with control over IP there is none (owner 2026-12-10).
      readonly property bool lqShown: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.linkQualitySeen
      readonly property var sources: station.alertSources
      readonly property var fcValues: station.fcAlertValues
      Text {
       objectName: "alertCells"
       visible: alertsCard.fcValues.cellCount !== undefined
       text: "Акумулятор: " + alertsCard.fcValues.cellCount + "S · з польотника"
       color: theme.textDim; font.pixelSize: 12
      }
      GridLayout {
       columns: 3
       Layout.fillWidth: true
       columnSpacing: 10
       Text { visible: alertsCard.lqShown; text: "Якість лінку (LQ) нижче, %"; color: theme.text; Layout.fillWidth: true; wrapMode: Text.WordWrap }
       SpinBox {
        objectName: "alertLinkQualityMin"
        visible: alertsCard.lqShown
        from: 0; to: 100; stepSize: 5; editable: true
        value: station.alertThresholds.linkQualityMin
        onValueModified: station.setAlertThreshold("linkQualityMin", value)
       }
       Item { visible: alertsCard.lqShown; width: 1 }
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
       FromFc { key: "cellVoltageMin"; shown: Number(alertsCard.fcValues.cellVoltageMin || 0).toFixed(2).replace(".", ",") + " В" }
       Text { text: "Далі від дому, ніж, м"; color: theme.text; Layout.fillWidth: true; wrapMode: Text.WordWrap }
       SpinBox {
        objectName: "alertHomeDistanceMax"
        from: 0; to: 50000; stepSize: 100; editable: true
        value: station.alertThresholds.homeDistanceMax
        textFromValue: function(v) { return String(v) }
        valueFromText: function(text) { return parseInt(String(text).replace(/\D/g, "")) || 0 }
        onValueModified: station.setAlertThreshold("homeDistanceMax", value)
       }
       Item { width: 1 }
      }
      Text {
       objectName: "alertNoFc"
       visible: Object.keys(alertsCard.fcValues).length === 0
       text: "Польотник ще не надіслав свої пороги — поки стоять звичайні. Щойно надішле, станція візьме їх сама."
       color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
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
  // A click outside or Esc closes it (owner 2.1.14), not with a name typed: only «Створити / Скасувати» then.
  focus: true
  closePolicy: presetName.text.trim() !== "" ? Popup.NoAutoClose : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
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

 FileDialog {
  id: logoDialog
  title: "Вибрати логотип"
  fileMode: FileDialog.OpenFile
  nameFilters: ["Логотип (*.png *.svg)"]
  onAccepted: root.logo.choose(selectedFile.toString())
 }

 MarkPainter { id: markPainter }

 // Where a battery threshold comes from (point 3): «з польотника» while it is the controller's; the pilot's own
 // value with a way back to the controller's.
 component FromFc: RowLayout {
  id: fromFc
  property string key: ""
  property string shown: ""
  readonly property string source: (alertsCard.sources || {})[key] || "default"
  readonly property bool fcKnown: (alertsCard.fcValues || {})[key] !== undefined
  spacing: 4
  Text {
   objectName: "alertSource-" + fromFc.key
   visible: fromFc.source === "fc"
   text: "з польотника"
   color: theme.accent; font.pixelSize: 12
  }
  Button {
   objectName: "alertUseFc-" + fromFc.key
   visible: fromFc.source === "manual" && fromFc.fcKnown
   flat: true; font.pixelSize: 12
   text: "↺ з польотника (" + fromFc.shown + ")"
   onClicked: station.useFcAlert(fromFc.key)
   HoverHint { text: "Зараз ваше значення. Натисніть, щоб знову брати поріг із польотника." }
  }
 }

 // One element: its switch, greyed with the reason while it has no data; the centre marks open their look here.
 component ElementRow: ColumnLayout {
  id: row
  property var element: ({})
  readonly property string reason: root.missingReason(element)
  property bool open: false
  Layout.fillWidth: true
  spacing: 0
  RowLayout {
   Layout.fillWidth: true
   spacing: 4
   CheckBox {
    objectName: "osd-toggle-" + row.element.name
    Layout.fillWidth: true
    text: row.element.short || row.element.label
    implicitHeight: 30; topPadding: 0; bottomPadding: 0
    opacity: row.reason === "" ? 1 : 0.45
    checked: station.osdEnabledElements[row.element.name] === true
    onToggled: station.setOSDElementEnabled(row.element.name, checked)
    // What it shows, amber/red, where the data come from (owner, «Тести 2.0.49» test 14), and why it is grey.
    HoverHint {
     objectName: "osd-hint-" + row.element.name
     delay: 600
     text: row.element.label + ". " + row.element.hint + (row.reason !== "" ? "\nЗараз сірий: " + row.reason + "." : "")
    }
   }
   Text {
    objectName: "osd-reason-" + row.element.name
    visible: row.reason !== ""
    text: row.reason
    color: theme.textDim; font.pixelSize: 11
    elide: Text.ElideRight; Layout.maximumWidth: 200
   }
   Button {
    objectName: "osd-style-" + row.element.name
    visible: row.element.style === true
    implicitHeight: 28
    flat: true; text: row.open ? "▾ Вигляд" : "▸ Вигляд"
    onClicked: row.open = !row.open
   }
  }
  Loader {
   Layout.fillWidth: true
   Layout.leftMargin: 28
   active: row.element.style === true
   visible: row.open
   sourceComponent: row.element.name === "horizon" ? horizonEditor : reticleEditor
  }
 }

 Component {
  id: reticleEditor
  MarkEditor {
   element: "reticle"; kindKey: "shape"
   kinds: [{value: "cross", label: "Хрестик з просвітом: центр відкритий, ціль видно"}, {value: "dot", label: "Точка: найменше закриває"}, {value: "circle", label: "Коло з точкою (як коліматор): ціль у колі"},
           {value: "brackets", label: "Кутові дужки: рамка навколо цілі"}, {value: "fpm", label: "«Пташка» (як у HUD літака)"}, {value: "ticks", label: "Хрестик зі шкалою: оцінити розмір і відстань"}]
  }
 }
 Component {
  id: horizonEditor
  MarkEditor {
   element: "horizon"; kindKey: "type"
   kinds: [{value: "wings", label: "Лінія з «крилами»"}, {value: "ladder", label: "Шкала тангажу (як у HUD винищувача)"}, {value: "rollarc", label: "Зі шкалою крену (дуга)"},
           {value: "hud", label: "Повний HUD: лінія на весь екран, шкала тангажу і крену"}, {value: "sidebars", label: "З бічними шкалами (як в INAV)"}]
  }
 }

 // The station's logo over the video (osd_logo.py): a row of «Камера»; its size, opacity and where inside it.
 component LogoRow: ColumnLayout {
  id: logoRow
  readonly property bool present: root.logo !== null && root.logo.present
  property bool open: false
  objectName: "osdLogoRow"
  Layout.fillWidth: true
  spacing: 6
  RowLayout {
   Layout.fillWidth: true; spacing: 8
   Text {
    text: "Логотип"; color: theme.text; Layout.leftMargin: 6
    HoverHint { text: "Ваш логотип поверх відео: PNG з прозорістю або SVG. Станція сама ставить його у вільний кут — не на плитки й не на OSD польотника; перетягнути можна кнопкою «Розставити елементи на екрані польоту». Один для всієї станції, переноситься разом із «Перенесенням даних»." }
   }
   Rectangle {
    Layout.preferredWidth: 56; Layout.preferredHeight: 30
    color: "#202a36"; radius: 4; border.color: theme.line
    Image {
     objectName: "osdLogoPreview"
     anchors.fill: parent; anchors.margins: 3
     source: logoRow.present ? root.logo.source : ""
     fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true
    }
    Text { anchors.centerIn: parent; visible: !logoRow.present; text: "немає"; color: theme.textDim; font.pixelSize: 11 }
   }
   Button {
    objectName: "osdLogoChoose"
    text: logoRow.present ? "Замінити" : "Додати"
    onClicked: logoDialog.open()
   }
   Button {
    objectName: "osdLogoRemove"
    visible: logoRow.present
    text: "Прибрати"
    onClicked: root.logo.remove()
   }
   Item { Layout.fillWidth: true }
   Button {
    objectName: "osdLogoMore"
    visible: logoRow.present
    flat: true; text: logoRow.open ? "▾ Вигляд" : "▸ Вигляд"
    onClicked: logoRow.open = !logoRow.open
   }
  }
  Text {
   objectName: "osdLogoMessage"
   visible: text !== ""
   text: root.logo ? root.logo.message : ""
   color: theme.warn; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  ColumnLayout {
   Layout.fillWidth: true; Layout.leftMargin: 28; spacing: 6
   visible: logoRow.present && logoRow.open
   RowLayout {
    Layout.fillWidth: true; spacing: 10
    Text { text: "Розмір"; color: theme.textDim; Layout.preferredWidth: 80 }
    Slider {
     objectName: "osdLogoSize"
     Layout.fillWidth: true
     from: 0.03; to: 0.4; stepSize: 0.01
     value: root.logo ? root.logo.size : 0.1
     onMoved: root.logo.setSize(value)
    }
    Text { text: Math.round((root.logo ? root.logo.size : 0) * 100) + "% ширини"; color: theme.textDim; Layout.preferredWidth: 80 }
   }
   RowLayout {
    Layout.fillWidth: true; spacing: 10
    Text { text: "Прозорість"; color: theme.textDim; Layout.preferredWidth: 80 }
    Slider {
     objectName: "osdLogoOpacity"
     Layout.fillWidth: true
     from: 0.1; to: 1.0; stepSize: 0.05
     value: root.logo ? root.logo.opacity : 0.8
     onMoved: root.logo.setOpacity(value)
    }
    Text { text: Math.round((root.logo ? root.logo.opacity : 0) * 100) + "%"; color: theme.textDim; Layout.preferredWidth: 80 }
   }
   Flow {
    Layout.fillWidth: true; spacing: 10
    CheckBox {
     objectName: "osdLogoScreen"; text: "на екрані"
     checked: root.logo ? root.logo.onScreen : false
     onToggled: root.logo.setShown("screen", checked)
    }
    CheckBox {
     objectName: "osdLogoRecording"; text: "у записі польоту"
     checked: root.logo ? root.logo.inRecording : false
     onToggled: root.logo.setShown("recording", checked)
    }
    CheckBox {
     objectName: "osdLogoBroadcast"; text: "у трансляції"
     checked: root.logo ? root.logo.inBroadcast : false
     onToggled: root.logo.setShown("broadcast", checked)
    }
   }
   Button {
    objectName: "osdLogoCorner"
    visible: root.logo !== null && root.logo.position !== null && root.logo.position !== undefined
    text: "Повернути у вільний кут"
    onClicked: root.logo.resetPosition()
   }
  }
 }

 // One of the two centre marks: its kind (drawn as it shows over the video), colour and size (kept in the preset).
 component MarkEditor: GridLayout {
  id: editor
  property string element: ""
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
  Text { text: "Вигляд"; color: theme.textDim }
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

 // A card: a title, a line of explanation, then its settings.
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
