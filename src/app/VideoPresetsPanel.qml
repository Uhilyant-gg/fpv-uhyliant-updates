import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Video presets and the stream in the camera (owner, 2026-12-02). One tab per stream (Кам 1, Кам 2…).
// «Зараз у камері»: what the camera's video service holds for this stream, read back by the station;
// a new choice is written into the camera at once, read back and marked ✓. Then «Авто» with its limits
// in one line, then the presets: a click applies one, «⋯» edits it. Only what the firmware allows.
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
 function startEdit(slot) {
  editKey = slot.key
  nameField.text = slot.empty ? "" : slot.name
  sizeBox.currentIndex = Math.max(0, videoPresets.sizes.indexOf(slot.empty ? "1280x720" : slot.size))
  fpsBox.currentIndex = Math.max(0, videoPresets.fpsChoices.indexOf(slot.empty ? 30 : slot.fps))
  bitrateBox.value = slot.empty ? 2048 : slot.bitrateKbps
  gopBox.currentIndex = Math.max(0, videoPresets.gopChoices.indexOf(slot.empty ? 1 : slot.gopS))
 }
 // The camera's streams for the tabs: the main one, then the others it has (not the map).
 readonly property var streams: {
  var out = [{channel: 0, name: "Кам 1"}]
  var list = typeof extraWindows !== "undefined" && extraWindows ? (extraWindows.sources || []) : []
  for (var i = 0; i < list.length; i++)
   if (list[i].kind !== "map" && list[i].channel !== undefined && list[i].channel > 0) out.push({channel: list[i].channel, name: list[i].name})
  return out
 }
 function pick(stream) { videoPresets.editStream(stream.channel, stream.name); editKey = ""; videoPresets.readNow() }
 readonly property var now: videoPresets.cameraNow
 readonly property var controls: videoPresets.controls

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
    HoverHint { delay: 300; text: "Пресети будує станція: для кожного бітрейту — найбільша картинка без «квадратів». «Авто» сам підбирає бітрейт, кадри/с, розмір і повні кадри в межах, які ви задали (окремо для кожного потоку); станція сама згладжує відео. Клавіші 1…0 діють на потік, що на великому екрані. Вибір пілотом вимикає «Авто»." }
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

  // What the camera holds for this stream now; a choice goes into the camera at once.
  Rectangle {
   objectName: "videoPresetsNow"
   Layout.fillWidth: true
   implicitHeight: nowColumn.implicitHeight + 20
   radius: theme.radius
   color: theme.surface2
   border.color: root.line
   ColumnLayout {
    id: nowColumn
    anchors.fill: parent
    anchors.margins: 10
    spacing: 6
    RowLayout {
     Layout.fillWidth: true
     Text { text: "Зараз у камері"; color: root.fg; font.pixelSize: 15; font.bold: true }
     Text {
      objectName: "videoPresetsNowState"
      text: videoPresets.busy ? "…" : (root.now.known ? "✓ " + (root.now.at === "симуляція" ? "симуляція" : "прочитано " + root.now.at) : "ще не прочитано")
      color: root.now.known ? root.green : root.sub; font.pixelSize: 12
      Layout.fillWidth: true
     }
     Text { visible: !!root.now.codec; text: root.now.codec === "h265" ? "H.265" : "H.264"; color: root.sub; font.pixelSize: 12 }
     Button { objectName: "videoPresetsRead"; flat: true; text: "⟳"; enabled: !videoPresets.busy; onClicked: videoPresets.readNow(); HoverHint { text: "Прочитати налаштування потоку з камери ще раз." } }
    }
    GridLayout {
     Layout.fillWidth: true
     columns: 2; columnSpacing: 10; rowSpacing: 4
     Field {
      label: "Розмір"
      ComboBox {
       objectName: "nowSize"; anchors.fill: parent
       enabled: !videoPresets.busy && root.controls.indexOf("size") >= 0
       model: videoPresets.sizeChoices.map(function(x) { return x.replace("x", "×") })
       currentIndex: videoPresets.sizeChoices.indexOf(root.now.size || "")
       displayText: currentIndex < 0 ? (root.now.size ? root.now.size.replace("x", "×") : "—") : currentText
       onActivated: function(i) { videoPresets.setNow("size", videoPresets.sizeChoices[i]) }
      }
     }
     Field {
      label: "Кадри"
      ComboBox {
       objectName: "nowFps"; anchors.fill: parent
       enabled: !videoPresets.busy && root.controls.indexOf("fps") >= 0
       model: videoPresets.streamFpsChoices.map(function(f) { return f + " к/с" })
       currentIndex: videoPresets.streamFpsChoices.indexOf(root.now.fps)
       displayText: currentIndex < 0 ? (root.now.fps ? root.now.fps + " к/с" : "—") : currentText
       onActivated: function(i) { videoPresets.setNow("fps", videoPresets.streamFpsChoices[i]) }
      }
     }
     Field {
      label: "Бітрейт"
      ComboBox {
       objectName: "nowBitrate"; anchors.fill: parent
       enabled: !videoPresets.busy && root.controls.indexOf("bitrate") >= 0
       model: videoPresets.bitrateChoices.map(function(k) { return root.mbps(k) + " Мбіт/с" })
       currentIndex: videoPresets.bitrateChoices.indexOf(root.now.bitrateKbps)
       displayText: currentIndex < 0 ? (root.now.bitrateKbps ? root.mbps(root.now.bitrateKbps) + " Мбіт/с" : "—") : currentText
       onActivated: function(i) { videoPresets.setNow("bitrate", videoPresets.bitrateChoices[i]) }
      }
     }
     Field {
      label: "Повний кадр"
      ComboBox {
       objectName: "nowGop"; anchors.fill: parent
       enabled: !videoPresets.busy && root.controls.indexOf("gopSize") >= 0
       model: videoPresets.gopChoices.map(function(g) { return "кожні " + String(g).replace(".", ",") + " с" })
       currentIndex: videoPresets.gopChoices.indexOf(root.now.gopS)
       displayText: currentIndex < 0 ? (root.now.gopS ? "кожні " + String(root.now.gopS).replace(".", ",") + " с" : "—") : currentText
       onActivated: function(i) { videoPresets.setNow("gopSize", videoPresets.gopChoices[i]) }
      }
     }
    }
    Text {
     visible: root.controls.length < 4
     text: "Сіре прошивка камери змінювати не дає."
     color: root.sub; font.pixelSize: 11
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

  // «Авто» and its limits in one line; the limits open under «⋯».
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   Switch {
    objectName: "videoPresetsAuto"
    text: (videoPresets.channel === 0 ? "1 · " : "") + "Авто"
    checked: videoPresets.auto
    onToggled: checked ? videoPresets.choose("1") : videoPresets.setAuto(false)
   }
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
     model: ["Плавність (кадри/с)", "Чіткість (розмір)"]
     currentIndex: parent.parent.parent.limits.priority === "detail" ? 1 : 0
     onActivated: function(i) { videoPresets.setAutoLimit("priority", i === 1 ? "detail" : "smooth") }
    }
   }
  }

  // The presets: a click applies one (and turns «Авто» off), «⋯» edits it.
  RowLayout {
   Layout.fillWidth: true
   Text { text: "Пресети · клік — застосувати"; color: root.sub; font.pixelSize: 12; font.bold: true; Layout.fillWidth: true }
   Button {
    id: presetsMore
    flat: true; text: "⋯"
    onClicked: presetsMenu.open()
    Menu {
     id: presetsMenu
     y: presetsMore.height
     MenuItem { objectName: "videoPresetsRebuild"; text: "Побудувати пресети заново"; onTriggered: videoPresets.rebuildLadder() }
    }
   }
  }
  Repeater {
   model: videoPresets.slots
   delegate: Button {
    required property var modelData
    objectName: "videoPresetApply"
    Layout.fillWidth: true
    implicitHeight: 34
    enabled: !modelData.empty && !videoPresets.busy
    readonly property bool current: modelData.key === videoPresets.activeKey && !videoPresets.auto
    onClicked: videoPresets.choose(modelData.key)
    background: Rectangle { radius: 6; color: parent.current ? theme.okTint : (parent.hovered ? theme.surface2 : "transparent"); border.color: parent.current ? root.green : (modelData.key === root.editKey ? theme.lineStrong : "transparent") }
    contentItem: RowLayout {
     spacing: 10
     Text { text: modelData.key; color: root.fg; font.pixelSize: 15; font.bold: true; Layout.preferredWidth: 16; Layout.leftMargin: 6 }
     Text { text: modelData.empty ? "—" : modelData.name; color: root.fg; font.pixelSize: 13; font.bold: true; Layout.preferredWidth: 160; elide: Text.ElideRight }
     Text { text: root.describe(modelData); color: root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
     Button { objectName: "videoPresetEdit"; flat: true; text: "⋯"; implicitWidth: 30; implicitHeight: 28; padding: 0; onClicked: root.startEdit(modelData); HoverHint { text: "Змінити цей пресет." } }
    }
   }
  }

  Rectangle {
   objectName: "videoPresetEditor"
   visible: root.editKey !== ""
   Layout.fillWidth: true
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
     ComboBox { id: sizeBox; objectName: "videoPresetSize"; model: videoPresets.sizes; displayText: currentText.replace("x", "×"); Layout.fillWidth: true }
     ComboBox { id: fpsBox; objectName: "videoPresetFps"; model: videoPresets.fpsChoices; displayText: currentText + " к/с"; Layout.fillWidth: true }
     SpinBox { id: bitrateBox; objectName: "videoPresetBitrate"; from: 256; to: 20000; stepSize: 256; editable: true; textFromValue: function(v) { return v + " кбіт/с" }; valueFromText: function(t) { return parseInt(t) }; Layout.fillWidth: true }
     ComboBox { id: gopBox; objectName: "videoPresetGop"; model: videoPresets.gopChoices; displayText: "кадр кожні " + currentText.replace(".", ",") + " с"; Layout.fillWidth: true }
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
