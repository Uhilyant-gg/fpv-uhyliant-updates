import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Налаштування станції» → «Відеопотоки» (owner 2026-12-17): ONE set of video presets for the whole station, for any
// drone and any camera («пресети відео не прив'язані до дронів чи до камер»). Here they are only set up: «Авто 1» and
// «Авто 2» with their lowest and highest bitrate, and the eight steps on the keys 3…0 (a click changes a step's
// bitrate; «Скинути» brings back 0,1 · 0,2 · 0,3 · 0,6 · 1 · 1,9 · 3,4 · 6). Which preset a stream has is chosen only in
// its menu on the flight bar or with the keys 1…0. Each camera takes its own frames and picture for a step.
// The look of the approved windows (docs/design/windows-concept, Theme win*).
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()
 // Inside «Налаштування станції»: the hub has the one ×.
 property bool inHub: false
 property string editKey: ""

 function mbps(kbps) { return (Math.round(kbps / 102.4) / 10).toString().replace(".", ",") }
 // What was typed as a step's bitrate: up to 12 = Mbit/s («1,9»), from 100 = kbit/s; NaN when not allowed.
 function parseKbps(t) {
  var x = Number(String(t).trim().replace(",", "."))
  if (!isFinite(x) || String(t).trim() === "") return NaN
  x = x <= 12 ? Math.round(x * 1024) : Math.round(x)
  return x >= 100 && x <= 12288 ? x : NaN
 }
 readonly property var autoAll: videoPresets.autoLimitsAll

 component Card: Rectangle {
  default property alias content: col.data
  Layout.fillWidth: true
  implicitHeight: col.implicitHeight + 28
  radius: 12
  color: theme.winTile
  border.color: theme.winBorder
  ColumnLayout { id: col; anchors.fill: parent; anchors.margins: 14; spacing: 10 }
 }
 component KeyBadge: Rectangle {
  property string key: ""
  property bool lit: false
  implicitWidth: 26; implicitHeight: 26; radius: 7
  color: lit ? theme.winAccentBg : theme.winBg
  border.color: lit ? theme.winAccentBorder : theme.winBorderStrong
  PlainText { anchors.centerIn: parent; text: parent.key; color: theme.winText; font.family: theme.font; font.pixelSize: 13; font.bold: true }
 }
 component Chip: Rectangle {
  id: chip
  property string label: ""
  property bool chosen: false
  signal clicked()
  implicitWidth: Math.max(56, word.implicitWidth + 24); implicitHeight: 30; radius: 15
  color: chosen ? theme.winAccentBg : (over.hovered ? theme.winBg : "transparent")
  border.color: chosen ? theme.winAccentBorder : theme.winBorderStrong
  PlainText { id: word; anchors.centerIn: parent; text: chip.label; color: chip.chosen ? theme.winAccentText : theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: chip.chosen ? Font.DemiBold : Font.Normal }
  HoverHandler { id: over; cursorShape: Qt.PointingHandCursor }
  TapHandler { onTapped: chip.clicked() }
 }
 component Label2: PlainText { color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
 component RateField: TextField {
  id: rf
  Layout.preferredWidth: 64
  horizontalAlignment: Text.AlignRight
  font.family: theme.mono; font.pixelSize: 13
  color: theme.winText
  selectByMouse: true
  inputMethodHints: Qt.ImhFormattedNumbersOnly
  validator: RegularExpressionValidator { regularExpression: /^\d{0,2}([,.]\d{0,1})?$/ }
  background: Rectangle { radius: 6; color: theme.winBg; border.color: rf.activeFocus ? theme.winAccentFill : theme.winBorderStrong }
 }
 // «Авто N»: the lowest and highest bitrate, one slider with two handles and two number fields bound to it (owner
 // 2026-12-17). Whole tenths of Mbit/s («0,1»); the ends come from the station (videoPresets.autoRanges.kbps); the
 // handles never cross (a gap of one step); a bad typed value goes back to the last good one. A dragged value is sent
 // when the handle is let go, a typed one on Enter or when the field loses the focus: at once, no buttons.
 component AutoRow: RowLayout {
  id: autoRow
  property int mode: 1
  readonly property var pair: root.autoAll[String(mode)] || ({minKbps: 100, maxKbps: 6144})
  readonly property var ends: videoPresets.autoRanges.kbps
  readonly property int tLo: Math.max(1, Math.round(ends[0] / 102.4))
  readonly property int tHi: Math.round(ends[1] / 102.4)
  readonly property int gap: 1
  property int curMin: 1
  property int curMax: 60
  property string hint: ""   // a red remark under a refused typed value; empty = none
  spacing: 8
  function tenthOf(kbps) { return Math.max(tLo, Math.min(tHi, Math.round(kbps / 102.4))) }
  function kbpsOf(t) { return t <= tLo ? ends[0] : (t >= tHi ? ends[1] : Math.round(t * 102.4)) }
  // The slider is finer at the low end, where the steps matter most (a square-root scale).
  function posOf(t) { return Math.round(1000 * Math.sqrt((t - tLo) / (tHi - tLo))) }
  function tenthAt(p) { return tLo + Math.round((tHi - tLo) * (p / 1000) * (p / 1000)) }
  function fmt(t) { return t % 10 === 0 ? String(t / 10) : (t / 10).toFixed(1).replace(".", ",") }
  // What was typed: «0,1», «1.5», «6»; NaN when it is not a number.
  function parseTenth(text) {
   var s = String(text).trim().replace(",", ".")
   if (s === "" || !/^\d+(\.\d*)?$/.test(s)) return NaN
   return Math.round(Number(s) * 10)
  }
  function sync() {
   curMin = tenthOf(pair.minKbps); curMax = tenthOf(pair.maxKbps)
   if (!(range.first.pressed || range.second.pressed)) { range.first.value = posOf(curMin); range.second.value = posOf(curMax) }
   minField.text = fmt(curMin); maxField.text = fmt(curMax)
  }
  function setMin(t) {
   curMin = Math.max(tLo, Math.min(t, curMax - gap))
   range.first.value = posOf(curMin); minField.text = fmt(curMin)
  }
  function setMax(t) {
   curMax = Math.min(tHi, Math.max(t, curMin + gap))
   range.second.value = posOf(curMax); maxField.text = fmt(curMax)
  }
  // A typed value is taken only when it is a number in the station's range and keeps min < max; else the old value
  // stays, a red hint says why, and nothing is sent (owner 2026-12-17: the minimum can never be typed above the maximum).
  function typed(isMin, field) {
   var t = parseTenth(field.text)
   var why = ""
   if (isNaN(t)) why = "Введіть число, наприклад 1,2"
   else if (t < tLo || t > tHi) why = "Дозволено від " + fmt(tLo) + " до " + fmt(tHi) + " Мбіт/с"
   else if (isMin && t >= curMax) why = "Мінімум має бути менший за максимум"
   else if (!isMin && t <= curMin) why = "Максимум має бути більший за мінімум"
   hint = why
   if (why !== "") { field.text = fmt(isMin ? curMin : curMax); return }
   if (isMin) setMin(t); else setMax(t)
   commit()
  }
  function commit() {
   var lo = kbpsOf(curMin), hi = kbpsOf(curMax)
   if (hi !== pair.maxKbps) videoPresets.setAutoKbps(mode, "maxKbps", hi)
   if (lo !== pair.minKbps) videoPresets.setAutoKbps(mode, "minKbps", lo)
   sync()  // what the station took
  }
  // The station tells its set anew every second in flight: only limits that really changed are written over what is
  // being typed (a map always counts as new, its numbers do not).
  readonly property int pairMin: pair.minKbps
  readonly property int pairMax: pair.maxKbps
  onPairMinChanged: { hint = ""; sync() }
  onPairMaxChanged: { hint = ""; sync() }
  Component.onCompleted: sync()
  Label2 { text: "Бітрейт"; Layout.preferredWidth: 150 }
  RateField {
   id: minField
   objectName: "autoMin" + autoRow.mode
   onEditingFinished: autoRow.typed(true, minField)
   HoverHint { delay: 400; text: "Найнижчий бітрейт, Мбіт/с, кроками по 0,1. Enter — зберегти" }
  }
  RangeSlider {
   id: range
   objectName: "autoRange" + autoRow.mode
   Layout.fillWidth: true
   from: 0; to: 1000; stepSize: 0
  readonly property real lowPos: first.value
  readonly property real highPos: second.value
   first.onMoved: { autoRow.hint = ""; autoRow.setMin(autoRow.tenthAt(first.value)) }
   second.onMoved: { autoRow.hint = ""; autoRow.setMax(autoRow.tenthAt(second.value)) }
   first.onPressedChanged: if (!first.pressed) autoRow.commit()
   second.onPressedChanged: if (!second.pressed) autoRow.commit()
   background: Rectangle {
    x: range.leftPadding; y: range.topPadding + range.availableHeight / 2 - 2
    width: range.availableWidth; height: 4; radius: 2; color: theme.winBorderStrong
    Rectangle {
     x: range.first.visualPosition * parent.width; width: (range.second.visualPosition - range.first.visualPosition) * parent.width
     height: parent.height; radius: 2; color: theme.winAccentFill
    }
   }
   first.handle: Rectangle {
    x: range.leftPadding + range.first.visualPosition * (range.availableWidth - width); y: range.topPadding + range.availableHeight / 2 - height / 2
    implicitWidth: 18; implicitHeight: 18; radius: 9
    color: range.first.pressed ? theme.winAccentBorder : theme.winText; border.color: theme.winAccentFill
   }
   second.handle: Rectangle {
    x: range.leftPadding + range.second.visualPosition * (range.availableWidth - width); y: range.topPadding + range.availableHeight / 2 - height / 2
    implicitWidth: 18; implicitHeight: 18; radius: 9
    color: range.second.pressed ? theme.winAccentBorder : theme.winText; border.color: theme.winAccentFill
   }
  }
  RateField {
   id: maxField
   objectName: "autoMax" + autoRow.mode
   onEditingFinished: autoRow.typed(false, maxField)
   HoverHint { delay: 400; text: "Найвищий бітрейт, Мбіт/с, кроками по 0,1. Enter — зберегти" }
  }
  Label2 { text: "Мбіт/с" }
 }
 // A row of choices with its name on the left: the ping, the reaction, the loss protection (each «Авто» its own).
 component ChoiceRow: RowLayout {
  id: choiceRow
  property string title: ""
  property string prefix: ""
  property var options: []   // [[value, label]]
  property var current
  signal picked(var value)
  spacing: 6
  Label2 { text: choiceRow.title; Layout.preferredWidth: 150 }
  Repeater {
   model: choiceRow.options
   Chip {
    required property var modelData
    objectName: choiceRow.prefix + modelData[0]
    label: modelData[1]
    chosen: choiceRow.current === modelData[0]
    onClicked: choiceRow.picked(modelData[0])
   }
  }
  Item { Layout.fillWidth: true }
 }

 // The title and «Скинути» stand still; only the content under them scrolls.
 RowLayout {
  id: header
  objectName: "videoPresetsHeader"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  spacing: 10
  PlainText { text: "Відеопотоки"; color: theme.winText; font.family: theme.font; font.pixelSize: 20; font.weight: Font.DemiBold }
  Item { Layout.fillWidth: true }
  WindowButton {
   id: presetsReset
   objectName: "videoPresetsReset"
   text: "Скинути"
   onClicked: resetConfirm.open()
   HoverHint { text: "Повернути кроки 0,1 · 0,2 · 0,3 · 0,6 · 1 · 1,9 · 3,4 · 6 Мбіт/с" }
   Popup {
    id: resetConfirm
    objectName: "videoPresetsResetConfirm"
    // A click outside closes it and does nothing else.
    modal: true; dim: false
    y: presetsReset.height + 4
    x: presetsReset.width - width
    padding: 12
    background: Rectangle { color: theme.winBg; border.color: theme.winBorderStrong; radius: 10 }
    ColumnLayout {
     spacing: 10
     PlainText { text: "Повернути кроки 0,1 · 0,2 · 0,3 · 0,6 · 1 · 1,9 · 3,4 · 6 Мбіт/с?"; color: theme.winText; font.family: theme.font; font.pixelSize: 13 }
     RowLayout {
      Layout.alignment: Qt.AlignRight
      WindowButton { objectName: "videoPresetsResetNo"; text: "Ні"; onClicked: resetConfirm.close() }
      WindowButton { objectName: "videoPresetsResetYes"; primary: true; text: "Так"; onClicked: { resetConfirm.close(); root.editKey = ""; videoPresets.rebuildLadder() } }
     }
    }
   }
  }
  CloseButton { objectName: "closeVideoPresets"; visible: !root.inHub; onClicked: root.closeRequested() }
 }

 ScrollView {
  id: scroll
  objectName: "videoPresetsScroll"
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 12
  contentWidth: availableWidth
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
  // Stays while something is below the fold, as in the camera's ⚙.
  ScrollBar.vertical.policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
  ColumnLayout {
   width: scroll.availableWidth - theme.scrollGutter
   spacing: 12

   PlainText {
    objectName: "videoPresetsIntro"
    text: "Один набір для всіх дронів і камер. Який пресет у потоку — вибирайте в меню потоку на верхній панелі або клавішами 1…0. Кадри й розмір картинки кожна камера бере сама, як уміє."
    color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   // A good news line fades by itself after 3 s (videoPresets clears it); an error stays until the next action.
   PlainText {
    objectName: "videoPresetsMessage"
    visible: videoPresets.message !== ""
    text: videoPresets.message
    color: videoPresets.messageOk ? theme.winOkText : theme.winBadText
    font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
   }

   // Camera 2 on a firmware without the station's set (owner 2026-12-17): said honestly, with what to do.
   PlainText {
    objectName: "videoPresetsOldFirmware"
    readonly property string note: typeof secondPresets !== "undefined" && secondPresets ? secondPresets.oldFirmwareNote : ""
    visible: note !== ""
    text: note
    color: theme.winWarnText
    font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
   }

   // «Авто 1» and «Авто 2»: each its own settings (owner 2026-12-17: «налаштування не мають бути спільні»).
   Repeater {
    model: [1, 2]
    Card {
     id: autoCard
     required property int modelData
     readonly property int mode: modelData
     readonly property var limits: root.autoAll[String(mode)] || ({})
     objectName: "videoPresetsAutoCard" + mode
     RowLayout {
      spacing: 8
      KeyBadge { key: String(autoCard.mode) }
      PlainText { text: "Авто " + autoCard.mode; color: theme.winText; font.family: theme.font; font.pixelSize: 16; font.weight: Font.DemiBold }
      Label2 { text: "станція сама підбирає бітрейт за каналом, у ваших межах"; Layout.fillWidth: true; elide: Text.ElideRight }
     }
     AutoRow { id: autoLimits; mode: autoCard.mode }
     // A refused typed limit: said under the row (the row itself keeps its width for the slider).
     PlainText {
      objectName: "autoHint" + autoCard.mode
      visible: autoLimits.hint !== ""
      text: autoLimits.hint
      color: theme.winBadText
      font.family: theme.font; font.pixelSize: 12
      Layout.leftMargin: 158
     }
     ChoiceRow {
      title: "Пінг до дрона, до"
      prefix: "auto" + autoCard.mode + "Delay_"
      options: [[100, "100 мс"], [150, "150 мс"], [200, "200 мс"], [300, "300 мс"], [500, "500 мс"]]
      current: autoCard.limits.maxDelayMs
      onPicked: function(v) { videoPresets.setAutoSetting(autoCard.mode, "maxDelayMs", v) }
     }
     ChoiceRow {
      title: "Реагує на канал"
      prefix: "auto" + autoCard.mode + "Reaction_"
      options: [["slow", "Повільно"], ["normal", "Звичайно"], ["fast", "Швидко"]]
      current: autoCard.limits.reaction
      onPicked: function(v) { videoPresets.setAutoSetting(autoCard.mode, "reaction", v) }
     }
     ChoiceRow {
      title: "Захист від втрат"
      prefix: "auto" + autoCard.mode + "Fec_"
      options: videoPresets.fecChoices.map(function(c) { return [c.value, c.label] })
      current: autoCard.limits.fec || "auto"
      onPicked: function(v) { videoPresets.setAutoSetting(autoCard.mode, "fec", v) }
     }
    }
   }

   // The eight steps on the keys 3…0: a click opens its bitrate under it.
   Card {
    objectName: "videoPresetsSteps"
    RowLayout {
     spacing: 8
     PlainText { text: "Кроки"; color: theme.winText; font.family: theme.font; font.pixelSize: 16; font.weight: Font.DemiBold }
     Label2 { text: "клавіші 3…9, 0 · клік — змінити бітрейт"; Layout.fillWidth: true; elide: Text.ElideRight }
    }
    Repeater {
     // By number: a new list every second would build the rows anew, with what is being typed in them.
     model: videoPresets.slots.length
     ColumnLayout {
      id: step
      required property int index
      readonly property var modelData: videoPresets.slots[index] || ({key: "", empty: true})
      readonly property bool open: root.editKey !== "" && root.editKey === modelData.key
      onOpenChanged: if (open) field.text = root.mbps(modelData.bitrateKbps || 1024)
      Layout.fillWidth: true
      spacing: 6
      Rectangle {
       objectName: "videoPresetEdit"
       signal clicked()
       Layout.fillWidth: true
       implicitHeight: 40; radius: 8
       color: step.open ? theme.winAccentBg : (rowOver.hovered ? theme.winBg : "transparent")
       border.color: step.open ? theme.winAccentBorder : "transparent"
       onClicked: root.editKey = step.open ? "" : step.modelData.key
       RowLayout {
        anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 10
        spacing: 10
        KeyBadge { key: step.modelData.key; lit: step.open }
        PlainText {
         objectName: "videoPresetRate" + step.modelData.key
         text: step.modelData.empty ? "порожньо" : root.mbps(step.modelData.bitrateKbps) + " Мбіт/с"
         color: theme.winText; font.family: theme.font; font.pixelSize: 15; font.weight: Font.DemiBold
         Layout.fillWidth: true
        }
        PlainText { text: "›"; color: theme.winMuted; font.pixelSize: 16; rotation: step.open ? 90 : 0 }
       }
       HoverHandler { id: rowOver; cursorShape: Qt.PointingHandCursor }
       TapHandler { onTapped: parent.clicked() }
      }
      RowLayout {
       objectName: "videoPresetEditor"
       visible: step.open
       Layout.fillWidth: true; Layout.leftMargin: 44
       spacing: 8
       Label2 { text: "Бітрейт" }
       TextField {
        id: field
        objectName: "videoPresetBitrate"
        readonly property bool bad: text !== "" && isNaN(root.parseKbps(text))
        Layout.preferredWidth: 80
        horizontalAlignment: Text.AlignRight
        font.family: theme.mono; font.pixelSize: 13
        color: bad ? theme.winBadText : theme.winText
        selectByMouse: true
        background: Rectangle { radius: 6; color: theme.winBg; border.color: field.bad ? theme.winBadFill : (field.activeFocus ? theme.winAccentFill : theme.winBorderStrong) }
        onAccepted: saveStep.clicked()
        HoverHint { delay: 400; text: "До 12 — у Мбіт/с (1,9), від 100 — у кбіт/с. Межі: 100 кбіт/с … 12 Мбіт/с. Enter — зберегти" }
       }
       Label2 { text: "Мбіт/с" }
       WindowButton {
        id: saveStep
        objectName: "videoPresetSave"
        primary: true; text: "Зберегти"
        enabled: !field.bad
        onClicked: { var key = step.modelData.key, kbps = root.parseKbps(field.text); root.editKey = ""; videoPresets.setStepKbps(key, kbps) }
       }
       WindowButton { objectName: "videoPresetCancel"; text: "Скасувати"; onClicked: root.editKey = "" }
       Item { Layout.fillWidth: true }
      }
     }
    }
   }
  }
 }
}
