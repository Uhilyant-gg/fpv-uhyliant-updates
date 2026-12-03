import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The presets of each stream, set up once (owner, 2026-12-02). One tab per stream (Кам 1, Кам 2…).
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
 property bool limitsOpen: false

 function mbps(kbps) { return (Math.round(kbps / 102.4) / 10).toString().replace(".", ",") }
 function describe(slot) {
  return slot.empty ? "порожній" : slot.size.replace("x", "×") + " · " + slot.fps + " к/с · " + mbps(slot.bitrateKbps) + " Мбіт/с"
 }
 property var editSlot: ({})
 function startEdit(slot) { editSlot = slot; editKey = slot.key }
 // The editor's choices: the stream's own (the capture card's modes for the thermal camera).
 readonly property var sizeList: videoPresets.sizeChoices.length ? videoPresets.sizeChoices : videoPresets.sizes
 readonly property var fpsList: videoPresets.streamFpsChoices.length ? videoPresets.streamFpsChoices : videoPresets.fpsChoices
 // The camera's streams for the tabs: the main one, then the others it has (not the map).
 readonly property var streams: {
  var out = [{channel: 0, name: "Кам 1"}]
  var list = typeof extraWindows !== "undefined" && extraWindows ? (extraWindows.sources || []) : []
  for (var i = 0; i < list.length; i++)
   if (list[i].kind !== "map" && list[i].channel !== undefined && list[i].channel > 0) out.push({channel: list[i].channel, name: list[i].name})
  return out
 }
 function pick(stream) { videoPresets.editStream(stream.channel, stream.name); editKey = "" }

 component Field: ColumnLayout {
  property string label: ""
  default property alias box: holder.data
  Layout.fillWidth: true
  spacing: 2
  Text { text: parent.label; color: root.sub; font.pixelSize: 12 }
  Item { id: holder; Layout.fillWidth: true; implicitHeight: 36 }
 }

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
    HoverHint { delay: 300; text: "Пресети будує станція: для кожного бітрейту — найбільша картинка без «квадратів». «Авто» сам підбирає бітрейт, кадри/с, розмір і повні кадри в межах, які ви задали (окремо для кожного потоку); станція сама згладжує відео. Тут пресети лише налаштовують; вмикають їх на верхній панелі біля номера камери або клавішами 1…0 (діють на потік, що на великому екрані)." }
   }
   Item { Layout.fillWidth: true }
   Button { objectName: "closeVideoPresets"; flat: true; text: "Закрити"; onClicked: root.closeRequested() }
  }

  // One tab per stream.
  RowLayout {
   objectName: "videoPresetsTabs"
   spacing: 6
   Repeater {
    model: root.streams
    Button {
     required property var modelData
     objectName: "videoPresetsTab" + modelData.channel
     readonly property bool current: videoPresets.channel === modelData.channel
     text: modelData.name
     checkable: true; checked: current
     onClicked: root.pick(modelData)
     background: Rectangle { radius: 7; color: parent.current ? theme.okTint : theme.surface2; border.color: parent.current ? root.green : root.line }
    }
   }
  }

  Text {
   objectName: "videoPresetsMessage"
   visible: videoPresets.message !== ""
   text: videoPresets.message
   color: videoPresets.messageOk ? root.green : root.red
   wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  // The limits of «Авто» in one line, open under «⋯»; «Авто» itself is switched on the flight bar.
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   Text { objectName: "videoPresetsAutoTitle"; text: "Межі «Авто»"; color: root.fg; font.pixelSize: 13; font.bold: true }
   Text {
    readonly property var l: videoPresets.autoLimits
    text: "до " + root.mbps(l.maxKbps) + " Мбіт/с · від " + l.minFps + " к/с · до " + l.maxDelayMs + " мс · " + (l.priority === "detail" ? "чіткість" : "плавність")
    color: root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true
   }
   Button { objectName: "videoPresetsLimitsToggle"; flat: true; text: root.limitsOpen ? "▾" : "⋯"; onClicked: root.limitsOpen = !root.limitsOpen; HoverHint { text: "Межі «Авто» для цього потоку." } }
  }
  GridLayout {
   objectName: "videoPresetsAutoLimits"
   visible: root.limitsOpen
   Layout.fillWidth: true
   columns: 2; columnSpacing: 10; rowSpacing: 4
   readonly property var limits: videoPresets.autoLimits
   Field {
    label: "Найбільший бітрейт"
    ComboBox {
     objectName: "autoMaxKbps"; anchors.fill: parent
     model: videoPresets.bitrateChoices.map(function(k) { return root.mbps(k) + " Мбіт/с" })
     currentIndex: Math.max(0, videoPresets.bitrateChoices.indexOf(parent.parent.parent.limits.maxKbps))
     onActivated: function(i) { videoPresets.setAutoLimit("maxKbps", videoPresets.bitrateChoices[i]) }
    }
   }
   Field {
    label: "Найменше кадрів/с"
    ComboBox {
     objectName: "autoMinFps"; anchors.fill: parent
     model: videoPresets.fpsChoices.map(function(f) { return f + " к/с" })
     currentIndex: Math.max(0, videoPresets.fpsChoices.indexOf(parent.parent.parent.limits.minFps))
     onActivated: function(i) { videoPresets.setAutoLimit("minFps", videoPresets.fpsChoices[i]) }
    }
   }
   Field {
    label: "Найбільша затримка до екрана"
    ComboBox {
     objectName: "autoMaxDelay"; anchors.fill: parent
     model: videoPresets.delayChoices.map(function(d) { return d + " мс" })
     currentIndex: Math.max(0, videoPresets.delayChoices.indexOf(parent.parent.parent.limits.maxDelayMs))
     onActivated: function(i) { videoPresets.setAutoLimit("maxDelayMs", videoPresets.delayChoices[i]) }
    }
   }
   Field {
    label: "Що важливіше"
    ComboBox {
     objectName: "autoPriority"; anchors.fill: parent
     model: ["Плавність (кадри пресета)", "Чіткість (менше кадрів)"]
     currentIndex: parent.parent.parent.limits.priority === "detail" ? 1 : 0
     onActivated: function(i) { videoPresets.setAutoLimit("priority", i === 1 ? "detail" : "smooth") }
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
     text: "1280×720 — стандарт, до 120 к/с; 1920×1080 — до 60 к/с. Пресет з іншим розміром, ніж зараз у камері, при перемиканні дає коротку паузу картинки (⚠ у меню)."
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
