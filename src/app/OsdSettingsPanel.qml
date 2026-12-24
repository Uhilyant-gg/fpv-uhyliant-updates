import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

// «Налаштування OSD» (owner 2026-12-17, like the Starlink window): a header with the preset, a status strip, then cards
// in two columns (one column when narrow, same order): «Перегляд», «Як показувати», «Вигляд», «Логотип» | «Що на екрані»,
// «Попередження». Nothing is folded. The elements come from the osd_elements registry. One component for the flight
// window (OsdSettingsPopup) and «Налаштування станції» → «OSD».
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal arrangeOnScreen()
 // Inside «Налаштування станції» → «OSD» the hub has the one ×.
 property bool inHub: false

 // What the flight screen shows, for the preview (Main.qml gives them; a test may leave them empty).
 property Item videoSource: null      // the main video item: its live picture under the preview's OSD
 property bool videoPlaying: false
 property var previewIpLink: ({})
 property var previewIpControl: ({})
 property var previewVideo: ({})

 // The opened per-element editors (reticle, horizon).
 property var openEditors: ({})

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


 // How many shown elements wait for data (their reason is set): the verdict's number.
 readonly property var shownElements: elementOptions.filter(function(e) { return station.osdEnabledElements[e.name] === true })
 readonly property int waitingCount: {
  var n = 0
  for (var i = 0; i < shownElements.length; i++) if (missingReason(shownElements[i]) !== "") n++
  return n
 }
 function plural(n, one, few, many) {
  var m10 = n % 10, m100 = n % 100
  if (m10 === 1 && m100 !== 11) return one
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few
  return many
 }
 readonly property var modeNames: ({auto: "Авто", fc: "Як на польотнику", both: "Польотник + станція", station: "Лише станція"})
 // The status strip: «OSD: Авто · польотник надсилає дані · на екрані 5 з 23 · 2 чекають даних».
 readonly property string stripText: {
  var t = "OSD: " + (modeNames[station.osdSourceMode] || station.osdSourceMode) + " · польотник " + (fcConnected ? "надсилає дані" : "не надсилає")
  var n = shownElements.length
  t += " · на екрані " + n + " з " + elementOptions.length
  if (n > 0 && waitingCount > 0) t += " · " + waitingCount + " " + plural(waitingCount, "чекає", "чекають", "чекають") + " даних"
  return t
 }
 readonly property string fontSourceText: {
  if (look.font === "auto") return fcVariant !== "" && fcNames[fcVariant] !== undefined ? "шрифт з польотника · " + fcNames[fcVariant] : "шрифт з польотника · ще невідомий"
  return "шрифт: " + (chosenFont ? chosenFont.label : look.font)
 }
 readonly property bool twoColumns: width >= 720
 readonly property bool showFc: station.osdSourceMode !== "station"
 readonly property bool showTiles: station.osdSourceMode !== "fc"
 readonly property var look: station.osdFcLook
 readonly property string fcVariant: fcScreen !== null ? (fcScreen.variant || "") : ""
 readonly property var fcNames: ({BTFL: "Betaflight", INAV: "INAV", ARDU: "ArduPilot"})
 readonly property var fonts: station.osdFcFonts
 readonly property var chosenFont: fonts.find(function(f) { return f.value === look.font }) || fonts[0]

 ColumnLayout {
  anchors.fill: parent
  spacing: 10

  // The header row (approved 2026-12-17): icon, title, the preset («Пресет: <name> ▾», +, ···), ×.
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   Icon { name: "layout-grid"; size: 22; color: theme.winText2; Layout.preferredWidth: 22 }
   PlainText {
    objectName: "osdTitle"
    text: "Налаштування OSD"
    color: theme.winText
    font.family: theme.font; font.pixelSize: 18; font.weight: Font.DemiBold
    elide: Text.ElideRight
    Layout.fillWidth: true
   }
   PlainText { text: "Пресет:"; color: theme.winText2; font.pixelSize: 14 }
   WinCombo {
    id: presetSelector
    objectName: "osdPresetSelector"
    Layout.preferredWidth: 150
    model: osdPresets.presets.map(function(p) { return p.name })
    currentIndex: Math.max(0, osdPresets.presets.findIndex(function(p) { return p.active }))
    onActivated: function(index) { osdPresets.select(osdPresets.presets[index].id) }
    HoverHint { text: "Пресет OSD: усі зміни в цьому вікні зберігаються в ньому самі. Вибраний запам’ятовується для цього пристрою." }
   }
   WindowButton { objectName: "osdPresetNew"; text: "+"; implicitWidth: 32; implicitHeight: 34; onClicked: { nameDialog.mode = "new"; presetName.text = ""; nameDialog.open() } HoverHint { text: "Новий пресет з поточного вигляду OSD." } }
   WindowButton {
    id: presetMore
    objectName: "osdPresetMore"
    text: "···"; implicitWidth: 32; implicitHeight: 34
    onClicked: presetMenu.popup(presetMore, 0, presetMore.height)
    HoverHint { text: "Перейменувати, копія, видалити, стандартний вигляд." }
    Menu {
     id: presetMenu
     // A click outside closes the list and does nothing else (owner 2.1.14).
     modal: true; dim: false
     background: Rectangle { implicitWidth: 220; color: theme.winBg; border.color: theme.winBorderStrong; radius: 8 }
     MenuItem { objectName: "osdPresetRename"; text: "Перейменувати"; onTriggered: { nameDialog.mode = "rename"; presetName.text = osdPresets.activeName; nameDialog.open() } }
     MenuItem { objectName: "osdPresetCopy"; text: "Зробити копію"; onTriggered: osdPresets.duplicate(osdPresets.activeId) }
     MenuItem { objectName: "osdPresetDelete"; text: "Видалити"; enabled: osdPresets.presets.length > 1; onTriggered: osdPresets.remove(osdPresets.activeId) }
     MenuItem { objectName: "osdResetStyle"; text: "Стандартний вигляд"; onTriggered: station.resetOSDStyle() }
    }
   }
   Item {
    objectName: "osdClose"
    visible: !root.inHub
    implicitWidth: 32; implicitHeight: 32
    Layout.rightMargin: -3
    signal clicked()
    onClicked: root.closeRequested()
    Rectangle { anchors.fill: parent; radius: 6; color: closeHover.hovered ? theme.winTile : "transparent" }
    Icon { anchors.centerIn: parent; name: "x"; size: 22; color: closeHover.hovered ? theme.winText : theme.winText2 }
    HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: parent.clicked() }
   }
  }
  PlainText {
   objectName: "osdPresetMessage"
   visible: osdPresets.message !== ""; text: osdPresets.message; color: theme.winText2; font.pixelSize: 13
   elide: Text.ElideRight; Layout.fillWidth: true
  }

  ScrollView {
   id: settingsScroll
   Layout.fillWidth: true
   Layout.fillHeight: true
   contentWidth: width - theme.scrollGutter
   ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
   clip: true
   ColumnLayout {
    id: cards
    width: settingsScroll.width - theme.scrollGutter // scroll.width, never availableWidth: the bar showing must not change the width (#656)
    spacing: 10

    // The status strip: the mode, whether the controller sends data, how many elements are on screen; the font source at the right.
    Rectangle {
     id: strip
     objectName: "osdVerdict"
     property bool waiting: root.waitingCount > 0 || root.shownElements.length === 0
     readonly property string level: waiting ? "warn" : "ok"
     Layout.fillWidth: true
     implicitHeight: stripGrid.implicitHeight + 16
     radius: 10
     color: theme.winBgOf(level)
     GridLayout {
      id: stripGrid
      anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: 11; anchors.rightMargin: 11
      columns: root.width >= 620 ? 2 : 1
      columnSpacing: 12; rowSpacing: 2
      PlainText {
       objectName: "osdVerdictText"
       text: root.stripText
       color: theme.winTextOf(strip.level)
       font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold
       wrapMode: Text.Wrap
       Layout.fillWidth: true
      }
      PlainText {
       objectName: "osdFontSource"
       text: root.fontSourceText
       color: theme.winTextOf(strip.level)
       font.family: theme.font; font.pixelSize: 13
       wrapMode: Text.Wrap
       horizontalAlignment: root.width >= 620 ? Text.AlignRight : Text.AlignLeft
       Layout.fillWidth: root.width < 620
      }
     }
    }

    GridLayout {
     Layout.fillWidth: true
     columns: root.twoColumns ? 2 : 1
     columnSpacing: 10; rowSpacing: 10

     // Left column: preview, how to show, look, logo.
     ColumnLayout {
      Layout.fillWidth: true
      Layout.preferredWidth: 10
      Layout.alignment: Qt.AlignTop
      spacing: 10

      // The real OSD (the same OsdOverlay and the controller's own OSD picture) over the last video frame,
      // or over the photo «Поле з дрона» without a drone; every switch shows at once.
      Card {
       objectName: "osdCardPreview"
       icon: "eye"; title: "Перегляд"
       Rectangle {
        id: preview
        objectName: "osdPreview"
        Layout.fillWidth: true
        // In a low window the preview gives way: the switches under it must be seen without scrolling (audit E15).
        Layout.maximumWidth: Math.max(180, settingsScroll.height * 0.55) * 16 / 9
        Layout.alignment: Qt.AlignHCenter
        Layout.preferredHeight: width * 9 / 16
        color: "black"; radius: 10; clip: true
        border.color: theme.winBorder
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
         PlainText {
          id: previewNote
          objectName: "osdPreviewNote"
          anchors.centerIn: parent
          text: preview.liveData ? "Як на екрані польоту · живі дані" : "Як на екрані польоту · зразок, дрона немає"
          color: "white"; font.pixelSize: 13
         }
        }
       }
       WindowButton {
        objectName: "osdArrangeOnScreen"
        primary: true
        text: "Розставити елементи на екрані польоту"
        Layout.alignment: Qt.AlignHCenter
        implicitHeight: 34
        hint: "Елементи ставляться перетягуванням на справжньому екрані польоту: вікно закриється, і ви їх розставите."
        onClicked: root.arrangeOnScreen()
       }
      }

      // How to show: the four modes in compact buttons, one line «Зараз».
      Card {
       id: sourceCard
       objectName: "osdCardSource"
       icon: "adjustments"; title: "Як показувати"
       readonly property var modes: [
        {value: "auto", title: "Авто (радимо)", detail: root.fcActive ? "OSD польотника на все відео — він його надсилає." : "плитки станції — польотник не надсилає свій OSD. Щойно надішле, станція покаже його сама."},
        {value: "fc", title: "Як на польотнику", detail: "екран OSD з польотника на все відео, як в окулярах. Якщо польотник його не надсилає — дані польотника плитками."},
        {value: "both", title: "Польотник + станція", detail: "екран OSD польотника на все відео і плитки станції поверх нього."},
        {value: "station", title: "Лише станція", detail: "лише плитки станції; екран OSD польотника не показується."}
       ]
       GridLayout {
        Layout.fillWidth: true
        columns: width > 560 ? 4 : 2
        columnSpacing: 8; rowSpacing: 8
        Repeater {
         model: sourceCard.modes
         delegate: Button {
          required property var modelData
          objectName: "osdSource-" + modelData.value
          Layout.fillWidth: true
          Layout.preferredWidth: 1
          implicitHeight: 38
          readonly property bool chosen: station.osdSourceMode === modelData.value
          onClicked: station.setOSDSourceMode(modelData.value)
          HoverHint { delay: 600; below: true; text: "Відео з камери не змінюється. Якщо її OSD вбудоване в зображення, прибрати його тут неможливо." }
          background: Rectangle { radius: 8; color: parent.chosen ? theme.winAccentBg : "transparent"; border.color: parent.chosen ? theme.winAccentBorder : theme.winBorderStrong; border.width: 1 }
          contentItem: PlainText { text: modelData.title; color: parent.chosen ? theme.winAccentText : theme.winText; font.weight: Font.DemiBold; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
         }
        }
       }
       PlainText {
        objectName: "osdSourceNow"
        text: {
         var modes = sourceCard.modes
         for (var i = 0; i < modes.length; i++) if (modes[i].value === station.osdSourceMode) return "Зараз: " + modes[i].detail
         return ""
        }
        color: theme.winText2; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
       }
       // Only when the pilot chose the controller's OSD and it is missing (in «Авто» the station switches by itself).
       PlainText {
        objectName: "osdFcState"
        visible: !root.fcActive && (station.osdSourceMode === "fc" || station.osdSourceMode === "both")
        text: "Польотник зараз не надсилає свій OSD. Щоб він з’явився, у польотнику має бути ввімкнений MSP DisplayPort на порту камери."
        color: theme.winWarnText; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
      }

      // The look: colour, size, style, font, outline (everything that was folded in «Більше»).
      Card {
       id: lookCard
       objectName: "osdCardLook"
       icon: "palette"; title: "Вигляд"
       readonly property string colorChosen: root.showFc ? (root.look.color === "font" ? "auto" : root.look.color) : station.osdFontColor
       RowLayout {
        Layout.fillWidth: true; spacing: 6
        PlainText { text: "Колір"; color: theme.winText; font.pixelSize: 14; Layout.preferredWidth: 90 }
        Repeater {
         model: [
          {value: "auto", label: "Авто", color: "white", hint: root.showFc ? "Кольори самого шрифту польотника: кольорові значки лишаються кольоровими." + (root.showTiles ? " Плитки станції — білі з чорним обведенням." : "") : "Білий із чорним обведенням: читається на будь-якому фоні."},
          {value: "white", label: "", color: "#ffffff", hint: "Білий"},
          {value: "yellow", label: "", color: "#ffe14d", hint: "Жовтий"},
          {value: "green", label: "", color: "#5cf08f", hint: "Зелений"},
          {value: "cyan", label: "", color: "#6fe7ff", hint: "Блакитний"}
         ]
         delegate: Button {
          required property var modelData
          objectName: "osdColor-" + modelData.value
          implicitWidth: modelData.label ? 56 : 36; implicitHeight: 38
          onClicked: { station.setOSDFontColor(modelData.value); station.setOSDFcLook("color", modelData.value === "auto" ? "font" : modelData.value); station.setOSDOutline(true) }  // tiles always outlined
          background: Rectangle { radius: 8; color: "#202a33"; border.color: lookCard.colorChosen === modelData.value ? theme.winAccentFill : theme.winBorderStrong; border.width: lookCard.colorChosen === modelData.value ? 2 : 1 }
          contentItem: PlainText { text: modelData.label || "Aa"; color: modelData.color; font.bold: true; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; style: Text.Outline; styleColor: "black" }
          HoverHint { text: modelData.hint }
         }
        }
        Item { Layout.fillWidth: true }
       }
       RowLayout {
        visible: root.showTiles
        Layout.fillWidth: true; spacing: 6
        PlainText { text: "Розмір"; color: theme.winText; font.pixelSize: 14; Layout.preferredWidth: 90 }
        WindowButton { objectName: "osdScaleMinus"; text: "−"; implicitWidth: 32; implicitHeight: 34; enabled: station.osdScale > 0.71; onClicked: station.setOSDStyle(station.osdOpacity, Math.max(0.7, Math.round((station.osdScale - 0.1) * 20) / 20)) }
        PlainText { objectName: "osdScaleValue"; text: Math.round(station.osdScale * 100) + " %"; color: theme.winText; font.pixelSize: 14; font.weight: Font.DemiBold; horizontalAlignment: Text.AlignHCenter; Layout.preferredWidth: 64 }
        WindowButton { objectName: "osdScalePlus"; text: "+"; implicitWidth: 32; implicitHeight: 34; enabled: station.osdScale < 1.99; onClicked: station.setOSDStyle(station.osdOpacity, Math.min(2.0, Math.round((station.osdScale + 0.1) * 20) / 20)) }
        PlainText { text: "плитки станції; OSD польотника завжди на все відео"; color: theme.winText2; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.leftMargin: 8 }
       }
       // The station's own elements: one click switches the whole look (owner 2026-12-11).
       RowLayout {
        visible: root.showTiles
        Layout.fillWidth: true; spacing: 6
        PlainText { text: "Стиль"; color: theme.winText; font.pixelSize: 14; Layout.preferredWidth: 90; Layout.alignment: Qt.AlignTop; Layout.topMargin: 7 }
        Flow {
         Layout.fillWidth: true; spacing: 6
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
           background: Rectangle { radius: 8; color: station.osdStyle === modelData.value ? theme.winAccentBg : "transparent"; border.color: station.osdStyle === modelData.value ? theme.winAccentBorder : theme.winBorderStrong; border.width: 1 }
           contentItem: PlainText { text: modelData.label; color: station.osdStyle === modelData.value ? theme.winAccentText : theme.winText; font.weight: Font.DemiBold; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 10; rightPadding: 10 }
           HoverHint { text: modelData.hint }
          }
         }
        }
       }
       RowLayout {
        Layout.fillWidth: true; spacing: 6
        PlainText { text: "Шрифт"; color: theme.winText; font.pixelSize: 14; Layout.preferredWidth: 90 }
        WinCombo {
         objectName: "osdFcFont"
         Layout.fillWidth: true
         model: root.fonts.map(function(f) { return f.label })
         currentIndex: Math.max(0, root.fonts.findIndex(function(f) { return f.value === root.look.font }))
         onActivated: function(index) { station.setOSDFcLook("font", root.fonts[index].value) }
         HoverHint { delay: 600; text: "Шрифт OSD польотника і плиток станції. «Як у польотника» — шрифт підключеного польотника (Betaflight, INAV чи ArduPilot), HD на HD-сітці. Шрифти: HD — з прошивки окулярів HDZero (MIT) і власний HD-шрифт INAV (GPL-3.0); аналогові «clarity» — з Betaflight, INAV і ArduPilot (GPL-3.0). Тексти ліцензій — у папці програми fonts." }
        }
       }
       PlainText {
        objectName: "osdFcFontMismatch"
        readonly property string fontFc: root.chosenFont ? (root.chosenFont.fc || "") : ""
        visible: root.showFc && fontFc !== "" && root.fcNames[root.fcVariant] !== undefined && fontFc !== root.fcVariant
        text: "Цей шрифт для " + (root.fcNames[fontFc] || fontFc) + ", а польотник — " + (root.fcNames[root.fcVariant] || root.fcVariant) + ": значки OSD польотника можуть не збігатися."
        color: theme.winWarnText; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
       RowLayout {
        visible: root.showFc
        Layout.fillWidth: true; spacing: 6
        PlainText { text: "Обведення"; color: theme.winText; font.pixelSize: 14; Layout.preferredWidth: 90 }
        WinCombo {
         objectName: "osdFcOutline"
         Layout.fillWidth: true
         readonly property var options: [
          {value: "font", label: "Звичайне"},
          {value: "thick", label: "Товще (краще видно на сонці)"},
          {value: "box", label: "Темна підкладка під текстом"}
         ]
         model: options.map(function(o) { return o.label })
         currentIndex: Math.max(0, options.findIndex(function(o) { return o.value === root.look.outline }))
         onActivated: function(index) { station.setOSDFcLook("outline", options[index].value) }
        }
       }
      }

      Card {
       objectName: "osdCardLogo"
       icon: "photo"; title: "Логотип"
       LogoRow { }
      }
     }

     // Right column: what is on the screen, the warnings.
     ColumnLayout {
      Layout.fillWidth: true
      Layout.preferredWidth: 10
      Layout.alignment: Qt.AlignTop
      spacing: 10

      // What is on the screen: equal tiles in groups; the dot says whether data arrive.
      Card {
       objectName: "osdCardElements"
       icon: "layout-grid"; title: "Що на екрані"
       Text {
        objectName: "osdLegend"
        textFormat: Text.RichText
        text: "<span style='color:" + theme.winOkFill + "'>●</span> є &nbsp;&nbsp; <span style='color:" + theme.winWarnFill + "'>●</span> не надсилає &nbsp;&nbsp; <span style='color:" + theme.winMuted + "'>●</span> вимк. &nbsp;·&nbsp; натисніть плитку, щоб показати чи сховати"
        color: theme.winText2; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
       }
       Repeater {
        model: root.groups
        delegate: ColumnLayout {
         id: groupBox
         required property var modelData
         objectName: "osdGroup-" + modelData.key
         Layout.fillWidth: true
         spacing: 6
         PlainText { text: groupBox.modelData.label; color: theme.winText2; font.weight: Font.DemiBold; font.pixelSize: 13; Layout.topMargin: 4 }
         Flow {
          Layout.fillWidth: true
          Layout.preferredWidth: 1
          spacing: 8
          readonly property int cols: Math.max(2, Math.floor((width + spacing) / (150 + spacing)))
          readonly property real cellW: (width - (cols - 1) * spacing) / cols
          Repeater {
           model: groupBox.modelData.elements
           delegate: ElementTile { required property var modelData; element: modelData }
          }
         }
         Repeater {
          model: groupBox.modelData.elements.filter(function(e) { return e.style === true || e.name === "compass" })
          delegate: Loader {
           required property var modelData
           Layout.fillWidth: true
           active: root.openEditors[modelData.name] === true
           visible: active
           sourceComponent: modelData.name === "compass" ? compassEditor : (modelData.name === "horizon" ? horizonEditor : reticleEditor)
          }
         }
        }
       }
      }

      Card {
       id: alertsCard
       objectName: "osdCardAlerts"
       icon: "bell"; title: "Попередження"
       hint: "Свої для кожного пресета OSD, тобто для кожного дрона. Поріг напруги на банку станція бере з польотника сама («з польотника»), можна вписати свій. Перемикач ховає або показує попередження, 0 у порозі теж вимикає. Біля порогу батарея і зв’язок на OSD жовтіють, за порогом — червоніють. Слабкий радіолінк і GPS станція показує сама, лише коли вони є на дроні."
       // LQ only when the controller reports it (CRSF); with control over IP there is none (owner 2026-12-10).
       readonly property bool lqShown: typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.linkQualitySeen
       readonly property var sources: station.alertSources
       readonly property var fcValues: station.fcAlertValues
       readonly property var cells: typeof flightAlerts !== "undefined" && flightAlerts && flightAlerts.cells ? flightAlerts.cells : ({count: 0, source: ""})
       // «Банок в акумуляторі» (the owner removed the field 2026-12-09: the controller tells it) is shown ONLY when the
       // controller gives no cell count AND the low-voltage warning is on; 0 = «сама» (the count the voltage shows).
       readonly property bool cellsAsked: fcValues.cellCount === undefined && cells.source !== "fc" && station.alertThresholds.cellVoltageMin > 0
       // {switch key: why this drone cannot raise that warning}: said under the switch, never a dead one in silence.
       readonly property var notes: typeof flightAlerts !== "undefined" && flightAlerts && flightAlerts.notes ? flightAlerts.notes : ({})
       KeyValueGrid {
        visible: alertsCard.fcValues.cellCount !== undefined
        rows: alertsCard.fcValues.cellCount !== undefined ? [{k: "Акумулятор", v: alertsCard.fcValues.cellCount + "S · з польотника", obj: "alertCells"}] : []
       }
       GridLayout {
        columns: 3
        Layout.fillWidth: true
        columnSpacing: 10
        PlainText { visible: alertsCard.lqShown; text: "LQ нижче, %"; color: theme.winText; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        WinSpin {
         objectName: "alertLinkQualityMin"
         visible: alertsCard.lqShown
         from: 0; to: 100; stepSize: 5; editable: true
         value: station.alertThresholds.linkQualityMin
         onValueModified: station.setAlertThreshold("linkQualityMin", value)
        }
        Item { visible: alertsCard.lqShown; width: 1 }
        // Any controller (audit 2.1.48): asked only when the controller gives no cell count; until typed, the
        // station takes the count the voltage shows, and says so.
        PlainText { visible: alertsCard.cellsAsked; text: "Банок в акумуляторі"; color: theme.winText; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        WinSpin {
         objectName: "alertCellCount"
         visible: alertsCard.cellsAsked
         from: 0; to: 16; stepSize: 1; editable: true
         value: station.alertThresholds.cellCount
         textFromValue: function(v) { return v > 0 ? v + "S" : "сама" }
         valueFromText: function(text) { return parseInt(String(text).replace(/\D/g, "")) || 0 }
         onValueModified: station.setAlertThreshold("cellCount", value)
        }
        Item { visible: alertsCard.cellsAsked; width: 1 }
        PlainText { text: "Напруга на банку нижче, В"; color: theme.winText; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        WinSpin {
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
        PlainText { text: "Далі від дому, ніж, м"; color: theme.winText; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        WinSpin {
         objectName: "alertHomeDistanceMax"
         from: 0; to: 50000; stepSize: 100; editable: true
         value: station.alertThresholds.homeDistanceMax
         textFromValue: function(v) { return String(v) }
         valueFromText: function(text) { return parseInt(String(text).replace(/\D/g, "")) || 0 }
         onValueModified: station.setAlertThreshold("homeDistanceMax", value)
        }
        Item { width: 1 }
       }
       PlainText {
        objectName: "alertCellsNote"
        visible: text !== ""
        text: alertsCard.cells.source === "guess" ? "Польотник не передає кількість банок. Станція бачить за напругою: " + alertsCard.cells.count + "S. Якщо банок інакше, впишіть вище."
          : alertsCard.cells.source === "pack" ? "Польотник не передає кількість банок: станція попереджає за його власним порогом для всього акумулятора."
          : ""
        color: theme.winText2; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
       PlainText {
        objectName: "alertNoFc"
        visible: Object.keys(alertsCard.fcValues).length === 0
        text: "Польотник ще не надіслав свої пороги — поки стоять звичайні. Щойно надішле, станція візьме їх сама."
        color: theme.winText2; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
       }
       WinCheckBox {
        // The link's tones (owner 2026-12-23); a camera with a microphone has the switch in «Звук з камери».
        objectName: "osdLinkTones"
        visible: typeof linkPanel !== "undefined" && linkPanel !== null && !(typeof cameraAudio !== "undefined" && cameraAudio !== null && cameraAudio.available)
        text: "Звуковий сигнал, коли зв’язок погіршується"
        Layout.fillWidth: true
        checked: typeof linkPanel !== "undefined" && linkPanel !== null && linkPanel.sound
        onToggled: linkPanel.setSound(checked)
        hint: "Короткий тон, коли смужка під верхньою панеллю польоту стає жовтою, і подвійний — коли червоною."
       }
       PlainText { text: "Які попередження показувати"; color: theme.winText; font.bold: true; Layout.topMargin: 6 }
       GridLayout {
        objectName: "alertSwitches"
        columns: root.twoColumns ? 1 : 2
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
          WinSwitch {
           id: alertSwitch
           objectName: "alertSwitch-" + modelData.key
           palette.dark: theme.winAccentFill  // on looked like off (Basic style, our theme's greys)
           checked: station.alertThresholds[modelData.key] !== 0
           onToggled: station.setAlertThreshold(modelData.key, checked ? 1 : 0)
          }
          ColumnLayout {
           Layout.fillWidth: true
           spacing: 0
           PlainText {
            text: modelData.label; color: alertSwitch.checked ? theme.winText : theme.winText2
            wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 14
            MouseArea { anchors.fill: parent; onClicked: alertSwitch.toggle(), alertSwitch.toggled() }
           }
           PlainText {
            objectName: "alertNote-" + modelData.key
            readonly property string why: alertsCard.notes[modelData.key] || ""
            visible: why !== ""
            text: "Не спрацює: " + why
            color: theme.winWarnText
            wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 12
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

  PlainText {
   visible: station.osdSettingsError !== ""
   text: station.osdSettingsError
   color: theme.winBadText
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
  background: Rectangle { color: theme.winBg; radius: 14; border.color: theme.winBorderStrong }
  onOpened: presetName.forceActiveFocus()
  ColumnLayout {
   width: parent.width; spacing: 10
   PlainText { text: nameDialog.mode === "new" ? "Новий пресет OSD" : "Перейменувати пресет"; color: theme.winText; font.pixelSize: 18; font.weight: Font.DemiBold }
   PlainText { visible: nameDialog.mode === "new"; text: "Буде створено з того, як OSD налаштоване зараз, і він стане активним."; color: theme.winText2; wrapMode: Text.Wrap; Layout.fillWidth: true; font.pixelSize: 14 }
   WinField { id: presetName; objectName: "osdPresetName"; Layout.fillWidth: true; placeholderText: "Наприклад, «Нічний» або «Мінімум»"; maximumLength: 40; onAccepted: okButton.clicked() }
   RowLayout {
    Layout.fillWidth: true
    Item { Layout.fillWidth: true }
    WindowButton { text: "Скасувати"; implicitHeight: 34; onClicked: nameDialog.close() }
    WindowButton { id: okButton; objectName: "osdPresetNameOk"; primary: true; implicitHeight: 34; text: nameDialog.mode === "new" ? "Створити" : "Зберегти"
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
  PlainText {
   objectName: "alertSource-" + fromFc.key
   visible: fromFc.source === "fc"
   text: "з польотника"
   color: theme.winAccentFill; font.pixelSize: 14
  }
  WindowButton {
   objectName: "alertUseFc-" + fromFc.key
   visible: fromFc.source === "manual" && fromFc.fcKnown
   implicitHeight: 30
   text: "↺ з польотника (" + fromFc.shown + ")"
   onClicked: station.useFcAlert(fromFc.key)
   HoverHint { text: "Зараз ваше значення. Натисніть, щоб знову брати поріг із польотника." }
  }
 }


 // One element as a tile: a dot (green = data arrive, yellow = none yet, grey = off), the name, a ⚙ for its own look.
 component ElementTile: Button {
  id: tile
  property var element: ({})
  readonly property string reason: root.missingReason(element)
  readonly property bool shown: station.osdEnabledElements[element.name] === true
  objectName: "osd-toggle-" + element.name
  width: parent && parent.cellW ? parent.cellW : 180
  implicitHeight: 38
  opacity: shown ? 1 : 0.55
  onClicked: station.setOSDElementEnabled(element.name, !shown)
  // What it shows, amber/red, where the data come from (owner, «Тести 2.0.49» test 14), and why the dot is yellow.
  HoverHint {
   objectName: "osd-hint-" + tile.element.name
   delay: 600
   text: tile.element.label + ". " + tile.element.hint + (tile.shown && tile.reason !== "" ? "\nЖовта крапка: " + tile.reason + "." : "")
  }
  background: Rectangle { radius: 8; color: tile.shown ? theme.winAccentBg : "transparent"; border.color: tile.shown ? theme.winAccentBorder : theme.winBorderStrong; border.width: 1 }
  contentItem: RowLayout {
   spacing: 8
   Rectangle {
    objectName: "osd-dot-" + tile.element.name
    Layout.leftMargin: 4
    width: 8; height: 8; radius: 4
    color: !tile.shown ? theme.winMuted : (tile.reason === "" ? theme.winOkFill : theme.winWarnFill)
   }
   PlainText { text: tile.element.short || tile.element.label; color: theme.winText; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true; verticalAlignment: Text.AlignVCenter }
   Button {
    objectName: "osd-style-" + tile.element.name
    visible: tile.element.style === true || tile.element.name === "compass"
    implicitWidth: 28; implicitHeight: 34
    flat: true; text: "⚙"; font.pixelSize: 17
    onClicked: { var o = Object.assign({}, root.openEditors); o[tile.element.name] = !(o[tile.element.name] === true); root.openEditors = o }
    HoverHint { text: "Вигляд: форма, колір, розмір." }
   }
  }
 }


 // What the compass strip shows: seven switches kept in the OSD preset (osd.marks.compassMarks).
 Component {
  id: compassEditor
  Flow {
   objectName: "osdCompassMarks"
   spacing: 14
   Repeater {
    model: [{key: "cardinal", label: "Сторони світу (ПН, С, Пд, З)"}, {key: "degrees", label: "Цифри курсу"}, {key: "wind", label: "Вітер"},
            {key: "home", label: "Дім"}, {key: "landing", label: "Зона посадки"}, {key: "marks", label: "Мітки з мапи"}, {key: "targets", label: "Цілі"}]
    delegate: WinCheck {
     required property var modelData
     objectName: "osdCompassMark-" + modelData.key
     text: modelData.label
     font.pixelSize: 17
     checked: ((station.osdMarks || {}).compassMarks || {})[modelData.key] !== false
     onToggled: station.setOSDMark("compassMarks", modelData.key, checked)
    }
   }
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
  objectName: "osdLogoRow"
  Layout.fillWidth: true
  spacing: 6
  RowLayout {
   Layout.fillWidth: true; spacing: 8
   PlainText {
    text: "Ваш логотип"; color: theme.winText; Layout.leftMargin: 0
    HoverHint { text: "Ваш логотип поверх відео: PNG з прозорістю або SVG. Станція сама ставить його у вільний кут — не на плитки й не на OSD польотника; перетягнути можна кнопкою «Розставити елементи на екрані польоту». Один для всієї станції, переноситься разом із «Перенесенням даних»." }
   }
   Rectangle {
    Layout.preferredWidth: 56; Layout.preferredHeight: 36
    color: "#202a36"; radius: 4; border.color: theme.winBorder
    Image {
     objectName: "osdLogoPreview"
     anchors.fill: parent; anchors.margins: 3
     source: logoRow.present ? root.logo.source : ""
     fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true
    }
    PlainText { anchors.centerIn: parent; visible: !logoRow.present; text: "немає"; color: theme.winText2; font.pixelSize: 13 }
   }
   WindowButton {
    objectName: "osdLogoChoose"
    implicitHeight: 34
    text: logoRow.present ? "Замінити" : "Додати"
    onClicked: logoDialog.open()
   }
   WindowButton {
    objectName: "osdLogoRemove"
    implicitHeight: 34
    visible: logoRow.present
    text: "Прибрати"
    onClicked: root.logo.remove()
   }
   Item { Layout.fillWidth: true }
  }
  PlainText {
   objectName: "osdLogoMessage"
   visible: text !== ""
   text: root.logo ? root.logo.message : ""
   color: theme.winWarnText; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  ColumnLayout {
   Layout.fillWidth: true; spacing: 6
   visible: logoRow.present
   RowLayout {
    Layout.fillWidth: true; spacing: 10
    PlainText { text: "Розмір"; color: theme.winText2; Layout.preferredWidth: 80 }
    WinSlider {
     objectName: "osdLogoSize"
     Layout.fillWidth: true
     from: 0.03; to: 0.4; stepSize: 0.01
     value: root.logo ? root.logo.size : 0.1
     onMoved: root.logo.setSize(value)
    }
    PlainText { text: Math.round((root.logo ? root.logo.size : 0) * 100) + "% ширини"; color: theme.winText2; Layout.preferredWidth: 80 }
   }
   RowLayout {
    Layout.fillWidth: true; spacing: 10
    PlainText { text: "Прозорість"; color: theme.winText2; Layout.preferredWidth: 80 }
    WinSlider {
     objectName: "osdLogoOpacity"
     Layout.fillWidth: true
     from: 0.1; to: 1.0; stepSize: 0.05
     value: root.logo ? root.logo.opacity : 0.8
     onMoved: root.logo.setOpacity(value)
    }
    PlainText { text: Math.round((root.logo ? root.logo.opacity : 0) * 100) + "%"; color: theme.winText2; Layout.preferredWidth: 80 }
   }
   Flow {
    Layout.fillWidth: true; spacing: 10
    WinCheck {
     objectName: "osdLogoScreen"; text: "на екрані"
     checked: root.logo ? root.logo.onScreen : false
     onToggled: root.logo.setShown("screen", checked)
    }
    WinCheck {
     objectName: "osdLogoRecording"; text: "у записі польоту"
     checked: root.logo ? root.logo.inRecording : false
     onToggled: root.logo.setShown("recording", checked)
    }
    WinCheck {
     objectName: "osdLogoBroadcast"; text: "у трансляції"
     checked: root.logo ? root.logo.inBroadcast : false
     onToggled: root.logo.setShown("broadcast", checked)
    }
   }
   WindowButton {
    objectName: "osdLogoCorner"
    implicitHeight: 34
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
  PlainText { text: "Вигляд"; color: theme.winText2; font.pixelSize: 14 }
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
     border.color: chosen ? theme.winAccentFill : theme.winBorder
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
  PlainText { text: "Колір"; color: theme.winText2; font.pixelSize: 14 }
  WinCombo { objectName: "osdMark-" + editor.element + "-color"; Layout.fillWidth: true; model: editor.colors.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.colors, editor.look.color); onActivated: function(i) { station.setOSDMark(editor.element, "color", editor.colors[i].value) } }
  // How far up the camera looks (only the pilot knows): the horizon lies where the real one is in the picture.
  PlainText { visible: editor.element === "horizon"; text: "Нахил камери вгору"; color: theme.winText2; font.pixelSize: 14 }
  WinSpin {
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
  PlainText { text: "Розмір"; color: theme.winText2; font.pixelSize: 14 }
  WinCombo { objectName: "osdMark-" + editor.element + "-size"; Layout.fillWidth: true; model: editor.sizes.map(function(k) { return k.label }); currentIndex: editor.indexOf(editor.sizes, editor.look.size); onActivated: function(i) { station.setOSDMark(editor.element, "size", editor.sizes[i].value); station.setOSDMark(editor.element, "thickness", editor.lines[i].value) } }
 }


 // Inputs in the design's look (no shared component): 12 px, ~28 high, radius 8, border winBorderStrong, accent winAccentFill.
 component WinCombo: ComboBox {
  id: wc
  implicitHeight: 34
  font.pixelSize: 14
  background: Rectangle { radius: 8; color: "transparent"; border.color: theme.winBorderStrong; border.width: 1 }
  contentItem: PlainText { leftPadding: 10; rightPadding: 24; text: wc.displayText; color: theme.winText; font.pixelSize: 14; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
  indicator: Icon { x: wc.width - width - 8; y: (wc.height - height) / 2; name: "chevron-down"; size: 14; color: theme.winText2 }
  delegate: ItemDelegate {
   width: wc.width; height: 28
   contentItem: PlainText { text: modelData; color: theme.winText; font.pixelSize: 14; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
   background: Rectangle { color: highlighted || hovered ? theme.winTile : "transparent" }
   highlighted: wc.highlightedIndex === index
  }
  popup: Popup {
   y: wc.height + 2; width: wc.width; implicitHeight: Math.min(contentItem.implicitHeight + 8, 260); padding: 4
   contentItem: ListView { clip: true; implicitHeight: contentHeight; model: wc.popup.visible ? wc.delegateModel : null; currentIndex: wc.highlightedIndex }
   background: Rectangle { radius: 8; color: theme.winBg; border.color: theme.winBorderStrong }
  }
 }
 component WinSpin: SpinBox {
  id: ws
  implicitHeight: 34
  implicitWidth: 120
  leftPadding: 24; rightPadding: 24
  font.pixelSize: 14
  contentItem: TextInput { text: ws.displayText; font: ws.font; color: theme.winText; horizontalAlignment: Qt.AlignHCenter; verticalAlignment: Qt.AlignVCenter
   readOnly: !ws.editable; validator: ws.validator; inputMethodHints: Qt.ImhFormattedNumbersOnly; selectByMouse: true }
  background: Rectangle { radius: 8; color: "transparent"; border.color: theme.winBorderStrong; border.width: 1 }
  up.indicator: PlainText { x: ws.width - width - 6; height: ws.height; text: "+"; color: theme.winText2; font.pixelSize: 15; verticalAlignment: Text.AlignVCenter }
  down.indicator: PlainText { x: 6; height: ws.height; text: "−"; color: theme.winText2; font.pixelSize: 15; verticalAlignment: Text.AlignVCenter }
 }
 component WinSwitch: Switch {
  id: sw
  implicitHeight: 30
  indicator: Rectangle {
   x: sw.leftPadding; y: (sw.height - height) / 2
   implicitWidth: 34; implicitHeight: 18; radius: 9
   color: sw.checked ? theme.winAccentFill : theme.winTile
   border.color: sw.checked ? theme.winAccentFill : theme.winBorderStrong
   Rectangle { x: sw.checked ? parent.width - width - 2 : 2; y: 2; width: 14; height: 14; radius: 7; color: "#ffffff" }
  }
 }
 component WinSlider: Slider {
  id: sl
  implicitHeight: 30
  background: Rectangle { x: sl.leftPadding; y: sl.topPadding + sl.availableHeight / 2 - 2; width: sl.availableWidth; height: 4; radius: 2; color: theme.winTile
   Rectangle { width: sl.visualPosition * parent.width; height: parent.height; radius: 2; color: theme.winAccentFill } }
  handle: Rectangle { x: sl.leftPadding + sl.visualPosition * (sl.availableWidth - width); y: sl.topPadding + sl.availableHeight / 2 - height / 2
   width: 14; height: 14; radius: 7; color: "#ffffff"; border.color: theme.winBorderStrong }
 }
 component WinCheck: CheckBox {
  id: cb
  implicitHeight: 30
  font.pixelSize: 14
  indicator: Rectangle {
   x: cb.leftPadding; y: (cb.height - height) / 2
   implicitWidth: 16; implicitHeight: 16; radius: 4
   color: cb.checked ? theme.winAccentFill : "transparent"
   border.color: cb.checked ? theme.winAccentFill : theme.winBorderStrong
   Icon { anchors.centerIn: parent; visible: cb.checked; name: "check"; size: 14; color: "#ffffff" }
  }
  contentItem: PlainText { leftPadding: cb.indicator.width + 6; text: cb.text; font: cb.font; color: theme.winText; verticalAlignment: Text.AlignVCenter }
 }
 component WinField: TextField {
  implicitHeight: 34
  font.pixelSize: 14
  color: theme.winText
  placeholderTextColor: theme.winMuted
  leftPadding: 10; rightPadding: 10
  background: Rectangle { radius: 8; color: "transparent"; border.color: parent.activeFocus ? theme.winAccentFill : theme.winBorderStrong; border.width: 1 }
 }

 // A card (as in the Starlink window): icon · title · a short state at the right, then what is put inside.
 component Card: Rectangle {
  id: card
  property string icon: ""
  property string title: ""
  property string state: ""
  property string stateName: ""
  property string hint: ""
  default property alias content: body.data
  Layout.fillWidth: true
  implicitHeight: cardColumn.implicitHeight + 20
  radius: 10
  color: "transparent"
  border.width: 1
  border.color: theme.winBorder
  ColumnLayout {
   id: cardColumn
   anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
   anchors.leftMargin: 12; anchors.rightMargin: 12; anchors.topMargin: 10
   spacing: 8
   RowLayout {
    Layout.fillWidth: true
    spacing: 6
    Icon { visible: card.icon !== ""; name: card.icon; size: 18; color: theme.winText2 }
    PlainText { text: card.title; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
    Item { Layout.fillWidth: true }
    PlainText { objectName: card.stateName; visible: card.state !== ""; text: card.state; Layout.minimumWidth: implicitWidth; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
   }
   PlainText { visible: card.hint !== ""; text: card.hint; color: theme.winText2; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   ColumnLayout { id: body; Layout.fillWidth: true; spacing: 8 }
  }
 }
}
