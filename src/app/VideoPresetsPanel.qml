import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The station's video presets (owner 2026-12-10 redesign): «Авто» as the main mode in a big card on top (what it chose
// now and why; its limits under ⚙), then the eight presets by hand with a «якість» and a «плавність» bar (the quality
// bench), «канал не витягне» / «радимо» from the station's measurement of the link (never a switch by itself), and for
// the chosen one what really comes in. A click on a preset opens its settings under it.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 // Inside «Налаштування станції» → «Відеопотоки»: the hub has the one ×, and the cameras' presets stand on top.
 property bool inHub: false
 // The stream whose card is marked (2: opened from camera 2's menu on the flight bar).
 property int focusStream: 0
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color red: theme.bad
 property color line: theme.line
 property string editKey: ""

 function mbps(kbps) { return (Math.round(kbps / 102.4) / 10).toString().replace(".", ",") }
 // «Захист від втрат» (owner, 2026-12-05): spare packets for the video, in every preset.
 readonly property var fecList: videoPresets.fecChoices
 function fecLabel(value) {
  for (var i = 0; i < fecList.length; i++) if (fecList[i].value === value) return fecList[i].label
  return "Авто"
 }
 function fecIndex(value) {
  for (var i = 0; i < fecList.length; i++) if (fecList[i].value === value) return i
  return 0
 }
 property var editSlot: ({})
 function startEdit(slot) { editSlot = slot; editKey = slot.key }
 readonly property var sizeList: videoPresets.sizes
 readonly property var fpsList: videoPresets.fpsChoices

 readonly property var ranges: videoPresets.autoRanges
 // Bitrate and frames go together (owner 2026-12-09): while one limit is dragged its pair moves with it, as it is
 // saved (videoPresets.linkedLimits = the station's and the camera's own table).
 property string dragKey: ""
 property real dragValue: 0
 readonly property var linked: dragKey !== "" ? videoPresets.linkedLimits(dragKey, dragValue) : videoPresets.autoLimits
 function rate(kbps) { return kbps >= 1024 ? mbps(kbps) + " Мбіт/с" : kbps + " кбіт/с" }
 // «2,2 Мбіт/с · 30 к/с» (+ the size when not 720p, + the loss protection when not «Авто»).
 function brief(slot) {
  return rate(slot.bitrateKbps) + " · " + slot.fps + " к/с" + (slot.size !== "1280x720" ? " · " + slot.size.replace("x", "×") : "") + (slot.fec && slot.fec !== "auto" ? " · захист: " + fecLabel(slot.fec).toLowerCase() : "")
 }
 // The bitrate grid: 10 kbit/s below 1 Mbit/s, 64 above.
 function roundKbps(v) { return v < 1024 ? Math.round(v / 10) * 10 : Math.round(v / 64) * 64 }
 // One limit of «AUTO»: a slider (saved when let go; the bitrate on a log scale, the low end matters most)
 // and the value, which may be typed too (owner, 2026-12-03): only a value within the limits is taken.
 component LimitSlider: RowLayout {
  id: limit
  property string key: ""
  property string title: ""
  property string hint: ""
  property string unit: ""
  property bool log: false
  property real from: 0
  property real to: 100
  property real step: 1
  readonly property real saved: Number(videoPresets.autoLimits[key] || 0)
  readonly property real linkedValue: Number(root.linked[key] || saved)
  readonly property real shown: slider.pressed ? valueOf(slider.value) : linkedValue
  function valueOf(pos) {
   if (log) return Math.min(to, Math.max(from, root.roundKbps(from * Math.pow(to / from, pos))))
   return Math.round((from + (to - from) * pos) / step) * step
  }
  function posOf(v) { return log ? Math.log(v / from) / Math.log(to / from) : (v - from) / (to - from) }
  function number(v) { return unit === "kbps" && v >= 1024 ? root.mbps(v) : String(v) }
  function unitText(v) {
   if (unit === "kbps") return v >= 1024 ? "Мбіт/с" : "кбіт/с"
   return unit === "fps" ? "к/с" : "мс"
  }
  // What was typed, as the value to keep; NaN when it is not allowed. The bitrate: up to 12 means
  // Mbit/s («6», «0,5»), from 100 kbit/s («512»).
  function parse(t) {
   var x = Number(String(t).trim().replace(",", "."))
   if (!isFinite(x) || String(t).trim() === "") return NaN
   if (unit === "kbps") x = x <= to / 1024 ? Math.round(x * 1024) : Math.round(x)
   else if (Math.round(x / step) * step !== x) return NaN
   return x >= from && x <= to ? x : NaN
  }
  function save(v) {
   videoPresets.setAutoLimit(limit.key, v)
   root.dragKey = ""
   // Back to the saved value (dragging cut the binding; a limit may also move its pair along).
   slider.value = Qt.binding(function() { return limit.posOf(limit.linkedValue) })
  }
  Layout.fillWidth: true
  spacing: 10
  ColumnLayout {
   spacing: 0; Layout.preferredWidth: 190
   Text { text: limit.title; color: root.fg; font.pixelSize: 13; font.bold: true }
   Text { text: limit.hint; color: root.sub; font.pixelSize: 11; elide: Text.ElideRight; Layout.fillWidth: true }
  }
  Slider {
   id: slider
   objectName: limit.objectName + "Slider"
   Layout.fillWidth: true
   from: 0; to: 1
   value: limit.posOf(limit.linkedValue)
   onValueChanged: if (pressed) { root.dragKey = limit.key; root.dragValue = limit.valueOf(value) }
   onPressedChanged: if (!pressed) limit.save(limit.valueOf(value))
  }
  TextField {
   id: field
   objectName: limit.objectName + "Field"
   readonly property bool bad: activeFocus && text !== "" && isNaN(limit.parse(text))
   text: limit.number(limit.shown)
   Layout.preferredWidth: 64
   horizontalAlignment: Text.AlignRight
   font.pixelSize: 12; font.family: theme.mono
   color: bad ? root.red : root.fg
   selectByMouse: true
   background: Rectangle { radius: 6; color: theme.surface2; border.color: field.bad ? root.red : (field.activeFocus ? theme.accent : root.line) }
   onActiveFocusChanged: if (activeFocus) selectAll(); else text = Qt.binding(function() { return limit.number(limit.shown) })
   onAccepted: {
    var v = limit.parse(text)
    if (!isNaN(v)) limit.save(v)
    text = Qt.binding(function() { return limit.number(limit.shown) })
    focus = false
   }
   HoverHint { delay: 400; text: limit.unit === "kbps" ? "Можна ввести: до 12 — у Мбіт/с (6, 0,5), від 100 — у кбіт/с. Межі: 100 кбіт/с … 12 Мбіт/с. Enter — зберегти" : "Можна ввести від " + limit.from + " до " + limit.to + ". Enter — зберегти" }
  }
  Text { text: limit.unitText(limit.shown); color: root.sub; font.pixelSize: 12; Layout.preferredWidth: 48 }
 }

 // One bar of a row: «якість» / «плавність», 0…100.
 component Meter: Item {
  property real value: 0
  property color tint: theme.accent
  implicitWidth: 72; implicitHeight: 8
  Rectangle { anchors.fill: parent; radius: 4; color: theme.surface2; border.color: root.line }
  Rectangle { width: Math.max(4, parent.width * Math.min(100, parent.value) / 100); height: parent.height; radius: 4; color: parent.tint }
 }

 // The title and «Закрити» stand still; only the content under them scrolls (owner 2.1.14).
 RowLayout {
  id: header
  objectName: "videoPresetsHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  Text { text: root.inHub ? "Відеопотоки" : "ПРЕСЕТИ ВІДЕО"; color: root.fg; font.pixelSize: 20; font.bold: true }
  Text {
   text: "ⓘ"; color: root.sub; font.pixelSize: 16
   HoverHint { delay: 300; text: "«Авто 1» і «Авто 2» (клавіші 1 і 2) — камера сама підбирає бітрейт і кадри/с за каналом, кожне у своїх межах. Або один із 8 пресетів (клавіші 3…9, 0): кожен наступний — чіткіша картинка й ≈1,7–2 рази більше каналу. Пресети однакові для всіх камер; станція пам’ятає, який пресет кожна камера мала останнім. Станція позначає, що канал не витягне і що радить, але сама нічого не перемикає." }
  }
  Item { Layout.fillWidth: true }
  // «Скинути» asks first, then the station's 9 presets come back (owner 2026-12-11: the ⚙ with one item went).
  Button {
   id: presetsReset
   objectName: "videoPresetsReset"
   flat: true; text: "Скинути"
   onClicked: resetConfirm.open()
   HoverHint { text: "Повернути стандартні 8 пресетів" }
   Popup {
    id: resetConfirm
    objectName: "videoPresetsResetConfirm"
    // A click outside closes it and does nothing else.
    modal: true; dim: false
    y: presetsReset.height
    x: presetsReset.width - width
    padding: 12
    background: Rectangle { color: theme.surface; border.color: theme.accent; radius: 8 }
    ColumnLayout {
     spacing: 10
     Text { text: "Повернути стандартні 8 пресетів?\nВаші зміни пресетів зникнуть."; color: root.fg; font.pixelSize: 13 }
     RowLayout {
      Layout.alignment: Qt.AlignRight
      Button { objectName: "videoPresetsResetNo"; flat: true; text: "Ні"; onClicked: resetConfirm.close() }
      Button { objectName: "videoPresetsResetYes"; highlighted: true; text: "Так"; onClicked: { resetConfirm.close(); root.editKey = ""; videoPresets.rebuildLadder() } }
     }
    }
   }
  }
  Button { objectName: "closeVideoPresets"; visible: !root.inHub; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
 }
 ScrollView {
  id: scroll
  objectName: "videoPresetsScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 10
  contentWidth: availableWidth
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
 ColumnLayout {
  width: scroll.availableWidth - theme.scrollGutter
  spacing: 10

  Loader {
   Layout.fillWidth: true
   active: root.inHub
   visible: active
   sourceComponent: Component { StreamCameras { focusStream: root.focusStream } }
  }

  // A good news line fades by itself after 3 s (videoPresets clears it); an error stays until the next action.
  Text {
   objectName: "videoPresetsMessage"
   visible: videoPresets.message !== "" && root.editKey === ""
   text: videoPresets.message
   color: videoPresets.messageOk ? root.green : root.red
   wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  // «AUTO» — the main mode (owner 2026-12-10): a big card on top, what it chose now and why; its limits under ⚙.
  Rectangle {
   objectName: "videoPresetsAutoCard"
   readonly property var card: videoPresets.autoCard
   Layout.fillWidth: true
   implicitHeight: autoCardCol.implicitHeight + 24
   radius: 10
   color: card.on ? theme.okTint : theme.surface2
   border.color: card.on ? root.green : root.line
   border.width: card.on ? 2 : 1
   ColumnLayout {
    id: autoCardCol
    anchors.fill: parent; anchors.margins: 12
    spacing: 4
    RowLayout {
     Layout.fillWidth: true
     spacing: 10
     Text { text: String(videoPresets.autoMode); color: root.sub; font.pixelSize: 15; font.bold: true }
     Text { text: "AUTO " + videoPresets.autoMode; color: root.fg; font.pixelSize: 15; font.bold: true }
     Text { text: "головний режим"; color: root.sub; font.pixelSize: 12 }
     Item { Layout.fillWidth: true }
     Button {
      objectName: "videoPresetsAutoOn"
      visible: !parent.parent.parent.card.on && !root.inHub  // in the hub the cameras' chips do it
      text: "Увімкнути Авто " + videoPresets.autoMode
      onClicked: videoPresets.choose(String(videoPresets.autoMode))
     }
     Text { visible: parent.parent.parent.card.on; text: "увімкнено"; color: root.green; font.pixelSize: 12; font.bold: true }
     Button {
      objectName: "videoPresetsAutoTitle"
      flat: true; text: "⚙"; font.pixelSize: 16
      onClicked: root.editKey = root.editKey === "auto" ? "" : "auto"
      HoverHint { text: "Межі «Авто»: найбільший і найменший бітрейт, пінг, як швидко реагує, захист від втрат" }
     }
    }
    Text {
     objectName: "videoPresetsAutoHead"
     // «Відеопотоки» with no camera connected: this card holds the limits, one set for all the cameras.
     text: root.inHub && !devicesModel.activeName ? "Межі «Авто» — одні для всіх камер" : parent.parent.card.head
     color: root.fg; font.pixelSize: 18; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     objectName: "videoPresetsAutoWhy"
     visible: text !== ""
     text: parent.parent.card.why
     color: root.fg; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     text: "Межі: " + parent.parent.card.limits
     color: root.sub; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }
  Rectangle {
   objectName: "videoPresetsAutoLimits"
   visible: root.editKey === "auto"
   Layout.fillWidth: true
   implicitHeight: autoCol.implicitHeight + 20
   radius: 8; color: theme.surface2; border.color: root.line
  ColumnLayout {
   id: autoCol
   anchors.fill: parent; anchors.margins: 10
   spacing: 8
   Text {
    text: "Бітрейт і кадри підлаштовуються під канал для кожної камери, щоб пінг до дрона не перевищував заданий. Розмір картинки не змінюється. Межі однакові для всіх камер. Тут — межі «Авто 1»; «Авто 2» має свої найменший і найбільший бітрейт (у картці камери вгорі), решту бере звідси."
    color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   LimitSlider { objectName: "autoMaxKbps"; key: "maxKbps"; title: "Найбільший бітрейт"; hint: "Камера ніколи не перевищує"; log: true; from: root.ranges.kbps[0]; to: root.ranges.kbps[1]; unit: "kbps" }
   LimitSlider { objectName: "autoMinKbps"; key: "minKbps"; title: "Найменший бітрейт"; hint: "Кадри/с стають самі: 100 кбіт/с — 10 к/с"; log: true; from: root.ranges.kbps[0]; to: root.ranges.kbps[1]; unit: "kbps" }
   Text {
    objectName: "autoFpsRule"
    text: "Бітрейт і кадри/с пов’язані: до 200 кбіт/с — 10 к/с, до 400 — 15, до 4 Мбіт/с — 30, від 4 Мбіт/с — 60. Кадри/с «Авто» бере за бітрейтом сам; так само «Авто» працює на камері."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   LimitSlider { objectName: "autoMaxDelay"; key: "maxDelayMs"; title: "Пінг до дрона"; hint: "Більший — поганий канал: якість знижується"; from: root.ranges.delayMs[0]; to: root.ranges.delayMs[1]; step: 10; unit: "ms" }
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    ColumnLayout {
     spacing: 0; Layout.preferredWidth: 190
     Text { text: "Підлаштування"; color: root.fg; font.pixelSize: 13; font.bold: true }
     Text { text: "Як швидко реагує на канал"; color: root.sub; font.pixelSize: 11; elide: Text.ElideRight; Layout.fillWidth: true }
    }
    Repeater {
     model: [["slow", "Повільно"], ["normal", "Звичайно"], ["fast", "Швидко"]]
     Button {
      required property var modelData
      objectName: "autoReaction_" + modelData[0]
      readonly property bool current: videoPresets.autoLimits.reaction === modelData[0]
      text: modelData[1]
      flat: true
      onClicked: videoPresets.setAutoLimit("reaction", modelData[0])
      background: Rectangle { radius: 6; color: parent.current ? theme.surface : "transparent"; border.color: parent.current ? root.green : root.line }
     }
    }
    Item { Layout.fillWidth: true }
   }
   // «Захист від втрат» in «Авто» too (owner, «Тести 2.0.51»): the same three choices as in every preset.
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    ColumnLayout {
     spacing: 0; Layout.preferredWidth: 190
     Text { text: "Захист від втрат"; color: root.fg; font.pixelSize: 13; font.bold: true }
     Text { text: "Запасні пакети для відео"; color: root.sub; font.pixelSize: 11; elide: Text.ElideRight; Layout.fillWidth: true }
    }
    Repeater {
     model: root.fecList
     Button {
      required property var modelData
      objectName: "autoFec_" + modelData.value
      readonly property bool current: (videoPresets.autoLimits.fec || "auto") === modelData.value
      text: modelData.label
      flat: true
      onClicked: videoPresets.setAutoLimit("fec", modelData.value)
      background: Rectangle { radius: 6; color: parent.current ? theme.surface : "transparent"; border.color: parent.current ? root.green : root.line }
      HoverHint { text: "Запасні пакети для відео: камера додає їх після кожного кадру, станція відновлює з них загублені пакети, і картинка не сиплеться. Загальний бітрейт не росте: на запас іде частина бітрейту. «Авто» (радимо): запас лише при поодиноких втратах. «Увімкнено»: при будь-яких втратах. «Вимкнено»: без запасу." }
     }
    }
    Item { Layout.fillWidth: true }
   }
  }
  }

  // The nine presets by hand: «якість» and «плавність» from the quality bench, the link's marks from the station's
  // measurement (never a switch by itself), the chosen one shows what really comes in.
  RowLayout {
   Layout.fillWidth: true
   Layout.topMargin: 6
   spacing: 10
   Text {
    text: "ПРЕСЕТИ ВРУЧНУ · клавіші 3…9, 0 · клік — змінити"; color: root.sub; font.pixelSize: 12; font.bold: true; Layout.fillWidth: true
    HoverHint { text: "Пресети належать станції, а не камері: будь-яку камеру можна перемкнути на будь-який пресет. Станція пам’ятає, який пресет кожна камера мала останнім, і після підключення сама повертає його в камеру." }
   }
   Text { text: "якість"; color: root.sub; font.pixelSize: 11; Layout.preferredWidth: 72; HoverHint { text: "Наскільки чиста картинка в русі: виміряно на стенді на справжніх FPV-відео з кодером, як у камері" } }
   Text { text: "плавність"; color: root.sub; font.pixelSize: 11; Layout.preferredWidth: 72; HoverHint { text: "Як часто приходить новий кадр: 10 к/с — раз на 100 мс, 30 — раз на 33 мс, 60 — раз на 17 мс" } }
   Item { Layout.preferredWidth: 128 }
  }
  Text {
   objectName: "videoPresetsLink"
   text: videoPresets.linkNow.fresh ? "Зараз " + videoPresets.linkNow.text : "Канал ще не виміряно: позначки «радимо» і «канал не витягне» з’являться, коли піде відео"
   color: root.sub; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  Repeater {
   model: videoPresets.slots
   delegate: ColumnLayout {
    id: slotItem
    required property var modelData
    Layout.fillWidth: true
    spacing: 4
    Button {
     id: rowButton
     objectName: "videoPresetEdit"
     Layout.fillWidth: true
     implicitHeight: rowCol.implicitHeight + 12
     readonly property bool current: modelData.key === videoPresets.activeKey && !videoPresets.auto
     readonly property bool open: modelData.key === root.editKey
     readonly property string fit: modelData.fit || ""
     onClicked: open ? root.editKey = "" : root.startEdit(modelData)
     background: Rectangle { radius: 6; color: rowButton.open || rowButton.hovered ? theme.surface2 : "transparent"; border.color: rowButton.current ? root.green : (rowButton.open ? theme.lineStrong : "transparent"); border.width: rowButton.current ? 2 : 1 }
     contentItem: ColumnLayout {
      id: rowCol
      spacing: 2
      RowLayout {
       spacing: 10
       Text { text: modelData.key; color: root.fg; font.pixelSize: 15; font.bold: true; Layout.preferredWidth: 16; Layout.leftMargin: 6 }
       Text { text: modelData.empty ? "—" : modelData.name; color: root.fg; font.pixelSize: 13; font.bold: true; Layout.preferredWidth: 150; elide: Text.ElideRight }
       Text { text: modelData.empty ? "порожній" : root.brief(modelData); color: root.sub; font.pixelSize: 12; font.family: theme.mono; elide: Text.ElideRight; Layout.fillWidth: true }
       Meter { objectName: "videoPresetQuality"; visible: !modelData.empty; value: modelData.quality || 0; tint: theme.accent }
       Meter { objectName: "videoPresetSmooth"; visible: !modelData.empty; value: modelData.smooth || 0; tint: theme.ok }
       Text {
        objectName: "videoPresetFit"
        Layout.preferredWidth: 128
        horizontalAlignment: Text.AlignRight
        text: rowButton.current ? "зараз" : (rowButton.fit === "over" ? "канал не витягне" : (rowButton.fit === "best" ? "радимо" : ""))
        color: rowButton.current ? root.green : (rowButton.fit === "over" ? theme.caution : root.green)
        font.pixelSize: 11; font.bold: rowButton.fit === "best"
        Layout.rightMargin: 6
       }
      }
      Text {
       objectName: "videoPresetReal"
       visible: rowButton.current && (modelData.real || "") !== ""
       text: (modelData.real || "") + (rowButton.fit === "over" ? " · канал не витягне" : (rowButton.fit === "best" ? " · радимо" : ""))
       color: root.sub; font.pixelSize: 11; font.family: theme.mono
       Layout.leftMargin: 32
      }
     }
     HoverHint { text: (modelData.hint || "") + " Клік — змінити пресет." }
    }
    Loader { Layout.fillWidth: true; active: modelData.key === root.editKey; visible: active; sourceComponent: editorComponent }
   }
  }

  Component {
  id: editorComponent
  Rectangle {
   objectName: "videoPresetEditor"
   Component.onCompleted: {
    var slot = root.editSlot
    nameField.text = slot.empty ? "" : slot.name
    sizeBox.currentIndex = Math.max(0, root.sizeList.indexOf(slot.empty ? "1280x720" : slot.size))
    fpsBox.currentIndex = Math.max(0, root.fpsList.indexOf(slot.empty ? 30 : slot.fps))
    bitrateBox.value = slot.empty ? 2048 : slot.bitrateKbps
    fecBox.currentIndex = root.fecIndex(slot.empty ? "auto" : (slot.fec || "auto"))
    start = JSON.stringify(values())
   }
   // What the editor shows now, as «Зберегти» sends it.
   function values() { return {name: nameField.text, size: sizeBox.currentText, fps: Number(fpsBox.currentText), bitrateKbps: bitrateBox.value, fec: fecBox.currentValue} }
   property string start: ""
   // The window closed by a click outside or Esc (CenterPopup.saveEdits): a changed preset is saved first, like «Зберегти».
   function saveBeforeClose() {
    if (root.editKey === "" || JSON.stringify(values()) === start) return true
    if (!videoPresets.saveSlot(root.editKey, values())) return false
    start = JSON.stringify(values())
    return true
   }
   implicitHeight: editor.implicitHeight + 20
   radius: 8
   color: theme.surface2
   border.color: root.line
   ColumnLayout {
    id: editor
    anchors.fill: parent
    anchors.margins: 10
    spacing: 6
    Text { text: "Пресет " + root.editKey; color: root.fg; font.bold: true }
    GridLayout {
     columns: 2; columnSpacing: 8; rowSpacing: 4
     Layout.fillWidth: true
     TextField { id: nameField; objectName: "videoPresetName"; placeholderText: "Назва"; Layout.fillWidth: true }
     ComboBox { id: sizeBox; objectName: "videoPresetSize"; model: root.sizeList; displayText: currentText.replace("x", "×"); Layout.fillWidth: true }
     // Bitrate and frames go together (owner 2026-12-09): more frames lift the bitrate, less bitrate drops frames.
     ComboBox {
      id: fpsBox; objectName: "videoPresetFps"; model: root.fpsList; displayText: currentText + " к/с"; Layout.fillWidth: true
      onActivated: bitrateBox.value = Math.max(bitrateBox.value, videoPresets.kbpsForFps(Number(currentText)))
     }
     SpinBox {
      id: bitrateBox; objectName: "videoPresetBitrate"; from: 100; to: 20000; stepSize: 100;
      onValueModified: {
       var top = videoPresets.fpsForKbps(value)
       if (top > 0 && Number(fpsBox.currentText) > top) fpsBox.currentIndex = root.fpsList.indexOf(top)
      }
      editable: true; textFromValue: function(v) { return v + " кбіт/с" }; valueFromText: function(t) { return parseInt(t) }; Layout.fillWidth: true }
     ComboBox {
      id: fecBox
      objectName: "videoPresetFec"
      model: root.fecList
      textRole: "label"
      valueRole: "value"
      displayText: "Захист від втрат: " + currentText
      Layout.fillWidth: true
      HoverHint { text: "Запасні пакети для відео: камера додає їх після кожного кадру, станція відновлює з них загублені пакети, і картинка не сиплеться. Загальний бітрейт не росте: на запас іде частина бітрейту пресета. «Авто» (радимо): запас лише при поодиноких втратах. «Увімкнено»: при будь-яких втратах. «Вимкнено»: без запасу." }
     }
    }
    Text {
     text: "1280×720 — стандарт; кадрів/с — до 60. Пресет з іншим розміром, ніж зараз у камері, при перемиканні дає коротку паузу картинки (⚠ у меню). USB-камері (тепловізор): якщо розмір у пресеті більший, ніж вона дає, — найбільший, який дає; бітрейт до 3 Мбіт/с."
     color: root.sub; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Text {
     objectName: "videoPresetEditorError"
     visible: !videoPresets.messageOk && videoPresets.message !== ""
     text: videoPresets.message
     color: root.red; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    RowLayout {
     spacing: 8
     Button {
      objectName: "videoPresetSave"
      text: "Зберегти"
      onClicked: if (videoPresets.saveSlot(root.editKey, {name: nameField.text, size: sizeBox.currentText, fps: Number(fpsBox.currentText), bitrateKbps: bitrateBox.value, fec: fecBox.currentValue})) root.editKey = ""
     }
     Button { objectName: "videoPresetUse"; flat: true; text: "Увімкнути зараз"; onClicked: { videoPresets.choose(root.editKey); root.editKey = "" } }
     Button { objectName: "videoPresetClear"; flat: true; text: "Очистити"; onClicked: { videoPresets.clearSlot(root.editKey); root.editKey = "" } }
     Button { flat: true; text: "Скасувати"; onClicked: root.editKey = "" }
    }
   }
  }
  }
 }
 }
}
