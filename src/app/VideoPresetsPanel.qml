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
  return slot.empty ? "порожній" : slot.size.replace("x", "×") + " · " + slot.fps + " к/с · " + mbps(slot.bitrateKbps) + " Мбіт/с"
 }
 property var editSlot: ({})
 function startEdit(slot) { editSlot = slot; editKey = slot.key }
 readonly property var sizeList: videoPresets.sizes
 readonly property var fpsList: videoPresets.fpsChoices

 readonly property var ranges: videoPresets.autoRanges
 function roundKbps(v) { return Math.round(v / 64) * 64 }
 // One limit of «AUTO»: a slider, saved when let go; the bitrate on a log scale (the low end matters most).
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
  readonly property real shown: slider.pressed ? valueOf(slider.value) : saved
  function valueOf(pos) {
   if (log) return root.roundKbps(from * Math.pow(to / from, pos))
   return Math.round((from + (to - from) * pos) / step) * step
  }
  function posOf(v) { return log ? Math.log(v / from) / Math.log(to / from) : (v - from) / (to - from) }
  function text(v) {
   if (unit === "kbps") return v >= 1024 ? root.mbps(v) + " Мбіт/с" : v + " кбіт/с"
   return v + (unit === "fps" ? " к/с" : " мс")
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
   value: limit.posOf(limit.saved)
   onPressedChanged: if (!pressed) videoPresets.setAutoLimit(limit.key, limit.valueOf(value))
  }
  Text { text: limit.text(limit.shown); color: root.fg; font.pixelSize: 12; font.family: theme.mono; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 96 }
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
  width: scroll.availableWidth
  spacing: 10

  RowLayout {
   Layout.fillWidth: true
   Text { text: "ПРЕСЕТИ ВІДЕО"; color: root.fg; font.pixelSize: 20; font.bold: true }
   Text {
    text: "ⓘ"; color: root.sub; font.pixelSize: 16
    HoverHint { delay: 300; text: "Пресети будує станція: для кожного бітрейту — найбільша картинка без «квадратів». «Авто» сам підбирає бітрейт, кадри/с, розмір і повні кадри в межах, які ви задали (однакові для всіх камер); станція сама згладжує відео. Тут пресети лише налаштовують; вмикають їх на верхній панелі біля номера камери або клавішами 1…0 (діють на потік, що на великому екрані)." }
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

  // «AUTO» (owner, 2026-12-03): a mode of its own, not a choice among the presets. The station moves each
  // stream's bitrate, frames and full-frame interval within these limits to keep the ping to the drone
  // under the target; the picture size never changes. The same limits for all the cameras.
  RowLayout {
   Layout.fillWidth: true
   spacing: 10
   Text { objectName: "videoPresetsAutoTitle"; text: "AUTO"; color: root.fg; font.pixelSize: 16; font.bold: true }
   Text {
    text: "Бітрейт і кадри підлаштовуються під канал для кожної камери, щоб пінг до дрона не перевищував заданий. Розмір картинки не змінюється."
    color: root.sub; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
  }
  ColumnLayout {
   objectName: "videoPresetsAutoLimits"
   Layout.fillWidth: true
   spacing: 8
   LimitSlider { objectName: "autoMaxKbps"; key: "maxKbps"; title: "Найбільший бітрейт"; hint: "Камера ніколи не перевищує"; log: true; from: root.ranges.kbps[0]; to: root.ranges.kbps[1]; unit: "kbps" }
   LimitSlider { objectName: "autoMinKbps"; key: "minKbps"; title: "Найменший бітрейт"; hint: "Нижче не опускається: далі зменшуються кадри"; log: true; from: root.ranges.kbps[0]; to: root.ranges.kbps[1]; unit: "kbps" }
   LimitSlider { objectName: "autoMaxFps"; key: "maxFps"; title: "Найбільше кадрів/с"; hint: "На доброму каналі"; from: root.ranges.fps[0]; to: root.ranges.fps[1]; unit: "fps" }
   LimitSlider { objectName: "autoMinFps"; key: "minFps"; title: "Найменше кадрів/с"; hint: "На поганому каналі"; from: root.ranges.fps[0]; to: root.ranges.fps[1]; unit: "fps" }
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
   Text { text: "Пресети · клік — змінити"; color: root.sub; font.pixelSize: 12; font.bold: true; Layout.fillWidth: true }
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
     ComboBox { id: fpsBox; objectName: "videoPresetFps"; model: root.fpsList; displayText: currentText + " к/с"; Layout.fillWidth: true }
     SpinBox { id: bitrateBox; objectName: "videoPresetBitrate"; from: 256; to: 20000; stepSize: 256; editable: true; textFromValue: function(v) { return v + " кбіт/с" }; valueFromText: function(t) { return parseInt(t) }; Layout.fillWidth: true }
     ComboBox { id: gopBox; objectName: "videoPresetGop"; model: videoPresets.gopChoices; displayText: "кадр кожні " + currentText.replace(".", ",") + " с"; Layout.fillWidth: true }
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
      onClicked: if (videoPresets.saveSlot(root.editKey, {name: nameField.text, size: sizeBox.currentText, fps: Number(fpsBox.currentText), bitrateKbps: bitrateBox.value, gopS: Number(gopBox.currentText)})) root.editKey = ""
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
