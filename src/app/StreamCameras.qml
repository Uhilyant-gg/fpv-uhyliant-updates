import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Налаштування станції» → «Відеопотоки» (owner 2026-12-16): the preset of each video stream of a camera — the main
// one and «Камера 2 · USB» (blue) — with the same ladder as their rows on the flight screen. The choice is the
// models' own (videoPresets, secondPresets): a camera that is not connected gets it when it is. The same layout for both
// (owner 2026-12-17): «Авто 1 · Авто 2 · 0,1 · 0,2 · 0,3 · 0,6 · 1 · 1,9 · 3,4 · 6», and under it each «Авто»'s own
// lowest and highest bitrate.
ColumnLayout {
 id: root
 objectName: "streamCameras"
 spacing: 8
 Theme { id: theme }

 readonly property var cameras: typeof devicesModel !== "undefined" && devicesModel ? (devicesModel.homeItems || []) : []
 readonly property var second: typeof secondPresets !== "undefined" ? secondPresets : null
 property string picked: ""
 // The card opened from its stream's menu on the flight bar: a thicker line and «відкрито з меню потоку».
 property int focusStream: 0
 // The one the pilot picked here, else the connected one, else the first on the home screen.
 readonly property string camera: {
  var wanted = picked !== "" ? picked : (typeof devicesModel !== "undefined" && devicesModel ? devicesModel.activeId || "" : "")
  for (var i = 0; i < cameras.length; i++) if (cameras[i].id === wanted) return wanted
  return cameras.length ? cameras[0].id : ""
 }
 readonly property var mainSteps: {
  var out = [{key: "1", label: "Авто 1"}, {key: "2", label: "Авто 2"}], slots = videoPresets.slots
  for (var i = 0; i < slots.length; i++)
   if (!slots[i].empty) out.push({key: slots[i].key, label: slots[i].auto ? mbps(slots[i].bitrateKbps) : slots[i].name})
  return out
 }
 readonly property var secondSteps: {
  var out = [{key: "1", label: "Авто 1"}, {key: "2", label: "Авто 2"}], list = second ? second.presets : []
  for (var i = 0; i < list.length; i++) out.push({key: list[i].key, label: mbps(list[i].bitrateKbps)})
  return out
 }
 function mbps(kbps) { return (Math.round(kbps / 102.4) / 10).toString().replace(".", ",") }
 readonly property var limitChoices: videoPresets.autoLimitChoices
 function choiceIndex(kbps) {
  var best = 0
  for (var i = 0; i < limitChoices.length; i++) if (Math.abs(Math.log(limitChoices[i] / kbps)) < Math.abs(Math.log(limitChoices[best] / kbps))) best = i
  return best
 }

 // One «Авто»'s limits: «Авто 1  від [0,1] до [6] Мбіт/с».
 component AutoLimits: RowLayout {
  id: lim
  property int cam: 1
  property int mode: 1
  readonly property var pair: ((videoPresets.autoKbpsAll[String(cam)] || {})[String(mode)]) || ({minKbps: 100, maxKbps: 6144})
  function save(key, kbps) {
   if (cam === 2 && root.second) root.second.setAutoKbps(mode, key, kbps)
   else videoPresets.setAutoKbps(cam, mode, key, kbps)
  }
  spacing: 6
  Text { text: "Авто " + lim.mode; color: theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.preferredWidth: 56 }
  Text { text: "від"; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
  ComboBox {
   objectName: "streamAutoMin" + lim.cam + "_" + lim.mode
   implicitWidth: 76
   model: root.limitChoices.map(root.mbps)
   currentIndex: root.choiceIndex(lim.pair.minKbps)
   onActivated: function(i) { lim.save("minKbps", root.limitChoices[i]) }
  }
  Text { text: "до"; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
  ComboBox {
   objectName: "streamAutoMax" + lim.cam + "_" + lim.mode
   implicitWidth: 76
   model: root.limitChoices.map(root.mbps)
   currentIndex: root.choiceIndex(lim.pair.maxKbps)
   onActivated: function(i) { lim.save("maxKbps", root.limitChoices[i]) }
  }
  Text { text: "Мбіт/с"; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; Layout.fillWidth: true }
 }

 component Chip: Rectangle {
  id: chip
  property string label: ""
  property bool chosen: false
  property color line: theme.winAccentFill
  property color tint: theme.winAccentBg
  signal clicked()
  implicitWidth: Math.max(52, word.implicitWidth + 24); implicitHeight: 32; radius: 16
  color: chosen ? tint : (over.hovered ? theme.winTile : "transparent")
  border.width: chosen ? 2 : 1
  border.color: chosen ? line : theme.winBorderStrong
  Text { id: word; anchors.centerIn: parent; text: chip.label; color: theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: chip.chosen ? Font.DemiBold : Font.Normal }
  HoverHandler { id: over; cursorShape: Qt.PointingHandCursor }
  TapHandler { onTapped: chip.clicked() }
 }

 // Several cameras: whose presets these are.
 Flow {
  Layout.fillWidth: true
  spacing: 4
  visible: root.cameras.length > 1
  Repeater {
   model: root.cameras
   Chip {
    required property var modelData
    objectName: "streamCamera_" + modelData.id
    label: modelData.displayName
    chosen: modelData.id === root.camera
    onClicked: root.picked = modelData.id
   }
  }
 }
 Text {
  objectName: "streamCamerasNone"
  visible: root.camera === ""
  text: "Камери ще не додано: пресети камер з’являться тут, щойно камера буде на головному екрані."
  color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
 }

 Repeater {
  model: root.camera === "" ? [] : (root.second ? [1, 2] : [1])
  Rectangle {
   id: card
   required property int modelData
   readonly property bool usb: modelData === 2
   readonly property string current: usb ? (root.second.shortLabel, root.second.choiceOf(root.camera)) : (videoPresets.label, videoPresets.message, videoPresets.choiceOf(root.camera))
   objectName: "streamCard" + modelData
   Layout.fillWidth: true
   implicitHeight: lines.implicitHeight + 20
   radius: 10
   color: theme.winTile
   readonly property bool focused: root.focusStream === modelData
   border.width: focused ? 2 : 1
   border.color: theme.camLine(modelData)
   ColumnLayout {
    id: lines
    anchors.fill: parent; anchors.margins: 10
    spacing: 6
    RowLayout {
     spacing: 8
     Rectangle {
      implicitWidth: 22; implicitHeight: 22; radius: 6
      color: card.usb ? theme.cam2Tint : theme.cam1Tint
      border.color: theme.camLine(card.modelData)
      Text { anchors.centerIn: parent; text: card.modelData; color: card.usb ? theme.cam2Text : theme.winText; font.pixelSize: 12; font.bold: true }
     }
     Text { text: card.usb ? "Камера 2 · USB" : "Камера 1"; color: card.usb ? theme.cam2Text : theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
     Text { text: "пресет, Мбіт/с"; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; Layout.fillWidth: true }
     Text { objectName: "streamCardFocus" + card.modelData; visible: card.focused; text: "з меню потоку"; color: theme.camLine(card.modelData); font.family: theme.font; font.pixelSize: 12 }
    }
    Flow {
     Layout.fillWidth: true
     spacing: 4
     Repeater {
      model: card.usb ? root.secondSteps : root.mainSteps
      Chip {
       required property var modelData
       objectName: "streamPreset" + card.modelData + "_" + modelData.key
       label: modelData.label
       chosen: card.current === modelData.key
       line: theme.camLine(card.modelData)
       tint: card.usb ? theme.cam2Tint : theme.cam1Tint
       onClicked: {
        if (card.usb) root.second.chooseCamera(root.camera, modelData.key)
        else videoPresets.chooseCamera(root.camera, modelData.key)
       }
      }
     }
    }
    AutoLimits { cam: card.modelData; mode: 1 }
    AutoLimits { cam: card.modelData; mode: 2 }
    Text {
     visible: card.usb
     text: "Коли в камеру вставлено USB-пристрій. Обидві на «Авто» ділять канал: камера 2 поступається першою."
     color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }
 }
}
