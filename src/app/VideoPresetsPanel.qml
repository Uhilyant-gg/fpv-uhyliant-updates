import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The camera's presets, one list for all its streams (owner, 2026-12-03: no tabs Кам 1 / Кам 2 here).
// Only the setup here: the limits of «Авто» in one line, then the presets — a click opens that preset's
// settings under it. Presets and «Авто» are switched on the flight bar beside the camera's number, which
// also shows what the camera really holds.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color red: theme.bad
 property color line: theme.line
 property string editKey: ""

 function mbps(kbps) { return (Math.round(kbps / 102.4) / 10).toString().replace(".", ",") }
 function describe(slot) {
  return slot.empty ? "порожній" : slot.size.replace("x", "×") + " · " + slot.fps + " к/с · " + rate(slot.bitrateKbps) + (slot.fec && slot.fec !== "auto" ? " · захист: " + fecLabel(slot.fec).toLowerCase() : "")
 }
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
 readonly property string autoSummary: {
  var l = videoPresets.autoLimits
  return rate(l.minKbps) + "…" + rate(l.maxKbps) + " · " + l.minFps + "…" + l.maxFps + " к/с · пінг ≤ " + l.maxDelayMs + " мс" + (l.fec && l.fec !== "auto" ? " · захист: " + fecLabel(l.fec).toLowerCase() : "")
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

 // «ЗАРАЗ»: one row per camera, refreshed once a second while the window is open.
 property var nowRows: []
 function refreshNow() {
  var streams = [{channel: 0, name: "Кам 1", number: 1}]
  var known = typeof extraWindows !== "undefined" && extraWindows
  var list = known ? (extraWindows.sources || []) : []
  for (var i = 0; i < list.length; i++)
   if (list[i].kind !== "map" && list[i].channel !== undefined && list[i].channel > 0)
    streams.push({channel: list[i].channel, name: list[i].name, number: list[i].number, id: list[i].id})
  var wins = known ? (extraWindows.windows || []) : []
  var rows = []
  for (var j = 0; j < streams.length; j++) {
   var st = streams[j], a = videoPresets.autoStateFor(st.channel), now = videoPresets.nowFor(st.channel)
   var codec = now.codec ? " · " + String(now.codec).toUpperCase().replace("H26", "H.26") : ""
   var set = a.auto ? "до " + mbps(a.kbps || now.bitrateKbps || 0) + " Мбіт/с · " + (a.fps || now.fps || "—") + " к/с" + codec
                    : (now.known ? mbps(now.bitrateKbps || 0) + " Мбіт/с · " + (now.fps || "—") + " к/с" + codec : "")
   var fps = 0, kbps = 0
   if (st.channel === 0) {
    fps = typeof linkMonitor !== "undefined" && linkMonitor ? linkMonitor.fps : 0
    kbps = typeof linkDoctor !== "undefined" && linkDoctor && linkDoctor.details ? (linkDoctor.details.kbps || 0) : 0
   } else {
    for (var k = 0; k < wins.length; k++) if (wins[k].open && wins[k].streamId === st.id) { fps = wins[k].fps || 0; kbps = wins[k].kbps || 0 }
   }
   var got = fps || kbps ? (fps ? fps + " к/с" : "") + (kbps ? (fps ? " · " : "") + mbps(kbps) + " Мбіт/с" : "") + (now.size ? " · " + now.size.replace("x", "×") : "") : ""
   rows.push({channel: st.channel, name: st.name, mode: a.auto ? "Авто" : (videoPresets.shortLabelFor(st.channel) || "—"),
              set: set, reason: a.auto && a.reason ? (a.trend === "down" ? "знижую: " : (a.trend === "up" ? "підвищую: " : "")) + a.reason : "", got: got})
  }
  nowRows = rows
 }
 Timer { interval: 1000; repeat: true; running: root.visible; triggeredOnStart: true; onTriggered: root.refreshNow() }

 ScrollView {
  id: scroll
  anchors.fill: parent
  contentWidth: availableWidth
  ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
 ColumnLayout {
  width: scroll.availableWidth - theme.scrollGutter
  spacing: 10

  RowLayout {
   Layout.fillWidth: true
   Text { text: "ПРЕСЕТИ ВІДЕО"; color: root.fg; font.pixelSize: 20; font.bold: true }
   Text {
    text: "ⓘ"; color: root.sub; font.pixelSize: 16
    HoverHint { delay: 300; text: "Пресети будує станція: для кожного бітрейту — найбільша картинка без «квадратів». «Авто» сам підбирає бітрейт, кадри/с, розмір і повні кадри в межах, які ви задали (однакові для всіх камер); станція сама згладжує відео. Пресети однакові для всіх камер; станція пам’ятає, який пресет кожна камера мала останнім. Тут пресети лише налаштовують; вмикають їх на верхній панелі біля номера камери або клавішами 1…0 (діють на потік, що на великому екрані)." }
   }
   Item { Layout.fillWidth: true }
   Button { objectName: "closeVideoPresets"; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
  }

  Text {
   objectName: "videoPresetsMessage"
   visible: videoPresets.message !== ""
   text: videoPresets.message
   color: videoPresets.messageOk ? root.green : root.red
   wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  // «ЗАРАЗ»: for every camera, what it is set to and what comes in.
  Text { text: "ЗАРАЗ"; color: root.sub; font.pixelSize: 12; font.bold: true; Layout.topMargin: 6 }
  Repeater {
   model: root.nowRows
   delegate: Rectangle {
    required property var modelData
    objectName: "videoPresetsNow" + modelData.channel
    Layout.fillWidth: true
    implicitHeight: nowCol.implicitHeight + 14
    radius: 8; color: "transparent"; border.color: root.line
    ColumnLayout {
     id: nowCol
     anchors.fill: parent; anchors.margins: 7
     spacing: 2
     RowLayout {
      spacing: 10
      Text { text: modelData.name.toUpperCase(); color: root.fg; font.pixelSize: 13; font.bold: true }
      Text { text: modelData.mode; color: root.fg; font.pixelSize: 13; font.bold: true }
      Text { text: modelData.set; color: root.fg; font.pixelSize: 12; font.family: theme.mono }
      Item { Layout.fillWidth: true }
     }
     Text { visible: modelData.reason !== ""; text: modelData.reason; color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
     Text { visible: modelData.got !== ""; text: "надходить " + modelData.got; color: root.sub; font.pixelSize: 12; font.family: theme.mono }
    }
   }
  }

  // The presets: a click opens that preset's settings under it; they are switched on the flight bar.
  RowLayout {
   Layout.fillWidth: true
   Text {
    text: "Пресети станції · однакові для всіх камер · клік — змінити"; color: root.sub; font.pixelSize: 12; font.bold: true; Layout.fillWidth: true
    HoverHint { text: "Пресети належать станції, а не камері: будь-яку камеру можна перемкнути на будь-який пресет. Станція пам’ятає, який пресет кожна камера мала останнім, і після підключення сама повертає його в камеру." }
   }
   Button {
    id: presetsMore
    flat: true; text: "⋯"
    onClicked: presetsMenu.open()
    Menu {
     id: presetsMenu
     y: presetsMore.height
     MenuItem { objectName: "videoPresetsRebuild"; text: "Відновити стандартні"; onTriggered: { root.editKey = ""; videoPresets.rebuildLadder() } }
    }
   }
  }
  // «AUTO» (owner, 2026-12-03): a mode of its own, not a choice among the presets. The station moves each
  // stream's bitrate, frames and full-frame interval within these limits to keep the ping to the drone
  // under the target; the picture size never changes. The same limits for all the cameras.
  // Folds like the presets (owner, 2026-12-03): a click opens its limits under it.
  Button {
   objectName: "videoPresetsAutoTitle"
   Layout.fillWidth: true
   implicitHeight: 34
   readonly property bool open: root.editKey === "auto"
   onClicked: root.editKey = open ? "" : "auto"
   background: Rectangle { radius: 6; color: parent.open || parent.hovered ? theme.surface2 : "transparent"; border.color: parent.open ? theme.lineStrong : "transparent" }
   contentItem: RowLayout {
    spacing: 10
    Text { text: "1"; color: root.fg; font.pixelSize: 15; font.bold: true; Layout.preferredWidth: 16; Layout.leftMargin: 6 }
    Text { text: "AUTO"; color: root.fg; font.pixelSize: 13; font.bold: true; Layout.preferredWidth: 160 }
    Text { text: root.autoSummary; color: root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
    Text { text: parent.parent.open ? "▾" : "›"; color: root.sub; font.pixelSize: 14; Layout.rightMargin: 6 }
   }
   HoverHint { text: "Натисніть, щоб змінити межі «Авто». Вмикають «Авто» на верхній панелі, біля номера камери." }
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
    text: "Бітрейт і кадри підлаштовуються під канал для кожної камери, щоб пінг до дрона не перевищував заданий. Розмір картинки не змінюється. Межі однакові для всіх камер."
    color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   LimitSlider { objectName: "autoMaxKbps"; key: "maxKbps"; title: "Найбільший бітрейт"; hint: "Камера ніколи не перевищує"; log: true; from: root.ranges.kbps[0]; to: root.ranges.kbps[1]; unit: "kbps" }
   LimitSlider { objectName: "autoMinKbps"; key: "minKbps"; title: "Найменший бітрейт"; hint: "Кадри/с стають самі: 100 кбіт/с — 10 к/с"; log: true; from: root.ranges.kbps[0]; to: root.ranges.kbps[1]; unit: "kbps" }
   LimitSlider { objectName: "autoMaxFps"; key: "maxFps"; title: "Найбільше кадрів/с"; hint: "На доброму каналі"; from: root.ranges.fps[0]; to: root.ranges.fps[1]; unit: "fps" }
   LimitSlider { objectName: "autoMinFps"; key: "minFps"; title: "Найменше кадрів/с"; hint: "На поганому каналі"; from: root.ranges.fps[0]; to: root.ranges.fps[1]; unit: "fps" }
   Text {
    objectName: "autoFpsRule"
    text: "Бітрейт і кадри/с пов’язані: до 200 кбіт/с — 10 к/с, до 400 — 15, до 4 Мбіт/с — 30, від 4 Мбіт/с — 60. Опустите бітрейт — кадри зменшаться самі; додасте кадрів — бітрейт підніметься. Так само «Авто» працює на камері."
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
      background: Rectangle { radius: 6; color: parent.current ? theme.surface2 : "transparent"; border.color: parent.current ? root.green : root.line }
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
      background: Rectangle { radius: 6; color: parent.current ? theme.surface2 : "transparent"; border.color: parent.current ? root.green : root.line }
      HoverHint { text: "Запасні пакети для відео: камера додає їх після кожного кадру, станція відновлює з них загублені пакети, і картинка не сиплеться. Загальний бітрейт не росте: на запас іде частина бітрейту. «Авто» (радимо): запас лише при поодиноких втратах. «Увімкнено»: при будь-яких втратах. «Вимкнено»: без запасу." }
     }
    }
    Item { Layout.fillWidth: true }
   }
  }
  }

  Repeater {
   model: videoPresets.slots
   delegate: ColumnLayout {
    id: slotItem
    required property var modelData
    Layout.fillWidth: true
    spacing: 4
    Button {
     objectName: "videoPresetEdit"
     Layout.fillWidth: true
     implicitHeight: 34
     readonly property bool current: modelData.key === videoPresets.activeKey && !videoPresets.auto
     readonly property bool open: modelData.key === root.editKey
     onClicked: open ? root.editKey = "" : root.startEdit(modelData)
     background: Rectangle { radius: 6; color: parent.open ? theme.surface2 : (parent.hovered ? theme.surface2 : "transparent"); border.color: parent.current ? root.green : (parent.open ? theme.lineStrong : "transparent") }
     contentItem: RowLayout {
      spacing: 10
      Text { text: modelData.key; color: root.fg; font.pixelSize: 15; font.bold: true; Layout.preferredWidth: 16; Layout.leftMargin: 6 }
      Text { text: modelData.empty ? "—" : modelData.name; color: root.fg; font.pixelSize: 13; font.bold: true; Layout.preferredWidth: 160; elide: Text.ElideRight }
      Text { text: root.describe(modelData); color: root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
      Text { visible: parent.parent.current; text: "зараз"; color: root.green; font.pixelSize: 11; Layout.rightMargin: 6 }
      Text { text: parent.parent.open ? "▾" : "›"; color: root.sub; font.pixelSize: 14; Layout.rightMargin: 6 }
     }
     HoverHint { text: "Натисніть, щоб змінити цей пресет. Вмикають пресет на верхній панелі, біля номера камери." }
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
    gopBox.currentIndex = Math.max(0, videoPresets.gopChoices.indexOf(slot.empty ? 1 : slot.gopS))
    fecBox.currentIndex = root.fecIndex(slot.empty ? "auto" : (slot.fec || "auto"))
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
     ComboBox { id: gopBox; objectName: "videoPresetGop"; model: videoPresets.gopChoices; displayText: "кадр кожні " + currentText.replace(".", ",") + " с"; Layout.fillWidth: true }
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
     text: "1280×720 — стандарт, до 120 к/с; 1920×1080 — до 60 к/с. Пресет з іншим розміром, ніж зараз у камері, при перемиканні дає коротку паузу картинки (⚠ у меню). USB-камері (тепловізор): якщо розмір у пресеті більший, ніж вона дає, — найбільший, який дає; бітрейт до 3 Мбіт/с."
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
      onClicked: if (videoPresets.saveSlot(root.editKey, {name: nameField.text, size: sizeBox.currentText, fps: Number(fpsBox.currentText), bitrateKbps: bitrateBox.value, gopS: Number(gopBox.currentText), fec: fecBox.currentValue})) root.editKey = ""
     }
     Button { objectName: "videoPresetClear"; flat: true; text: "Очистити"; onClicked: { videoPresets.clearSlot(root.editKey); root.editKey = "" } }
     Button { flat: true; text: "Скасувати"; onClicked: root.editKey = "" }
    }
   }
  }
  }
 }
 }
}
