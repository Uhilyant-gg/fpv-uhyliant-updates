import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtCore

// Configuration only. Starting/stopping and live status belong on the flight screen.
Item {
 id: root
 Theme { id: theme }
 property string validationMessage: ""
 readonly property var config: broadcastSettings

 Settings {
  id: broadcastSettings
  category: "video-broadcast"
  property string protocol: "rtsp"
  property string destination: ""
  property string content: "clean"
  property string size: "source"
  property string fps: "source"
  property string quality: "normal"
  property bool includeOsd: false
  property bool includeWindows: false
 }

 function validDestination(value) {
  var text = String(value || "").trim()
  if (text === "") return true
  if (broadcastSettings.protocol === "rtsp") return /^rtsps?:\/\/.+/i.test(text)
  return /^srt:\/\/.+/i.test(text)
 }
 function saveDestination() {
  var value = destinationField.text.trim()
  if (!validDestination(value)) {
   validationMessage = broadcastSettings.protocol === "rtsp"
    ? "Адреса має починатися з rtsp:// або rtsps://."
    : "Адреса має починатися з srt://."
   return
  }
  broadcastSettings.destination = value
  validationMessage = value === "" ? "Адресу не задано. Вкажіть сервер перед початком трансляції." : "Налаштування збережено."
 }

 component Choice: Button {
  property bool on: false
  implicitHeight: 34
  font.pixelSize: 12
  font.bold: on
  background: Rectangle { radius: 7; color: parent.on ? theme.okTint : (parent.hovered ? theme.hover : theme.surface2); border.color: parent.on ? theme.ok : theme.line }
  contentItem: Text { text: parent.text; font: parent.font; color: theme.text; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
 }

 Flickable {
  anchors.fill: parent
  contentWidth: width
  contentHeight: column.implicitHeight
  clip: true
  ColumnLayout {
   id: column
   width: parent.width
   spacing: 12
   Text { text: "Трансляція відео"; color: theme.text; font.pixelSize: theme.title; font.bold: true }
   Text {
    text: "Тут задаються лише параметри. Запуск, зупинка й поточний стан будуть на польотному екрані поруч із записом відео."
    color: theme.textDim; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }

   Rectangle {
    Layout.fillWidth: true
    implicitHeight: addressColumn.implicitHeight + 20
    radius: 10; color: theme.surface2; border.color: theme.line
    ColumnLayout {
     id: addressColumn
     anchors.fill: parent; anchors.margins: 10; spacing: 8
     Text { text: "Куди передавати"; color: theme.text; font.bold: true }
     RowLayout {
      Layout.fillWidth: true; spacing: 6
      Choice { objectName: "broadcastProtocolRtsp"; text: "RTSP"; on: broadcastSettings.protocol === "rtsp"; onClicked: broadcastSettings.protocol = "rtsp" }
      Choice { objectName: "broadcastProtocolSrt"; text: "SRT"; on: broadcastSettings.protocol === "srt"; onClicked: broadcastSettings.protocol = "srt" }
     }
     RowLayout {
      Layout.fillWidth: true; spacing: 8
      TextField {
       id: destinationField
       objectName: "broadcastDestination"
       text: broadcastSettings.destination
       placeholderText: broadcastSettings.protocol === "rtsp" ? "rtsp://сервер/потік" : "srt://сервер:порт"
       Layout.fillWidth: true
       onAccepted: root.saveDestination()
      }
      Button { objectName: "broadcastSave"; text: "Зберегти"; onClicked: root.saveDestination() }
     }
     Text { visible: root.validationMessage !== ""; text: root.validationMessage; color: root.validationMessage === "Налаштування збережено." ? theme.ok : theme.warn; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
   }

   Rectangle {
    Layout.fillWidth: true
    implicitHeight: optionsFlow.implicitHeight + 20
    radius: 10; color: theme.surface2; border.color: theme.line
    Flow {
     id: optionsFlow
     anchors.fill: parent; anchors.margins: 10; spacing: 12
     RowLayout {
      Text { text: "Вміст"; color: theme.textDim }
      Choice { text: "Чисте відео"; on: broadcastSettings.content === "clean"; onClicked: broadcastSettings.content = "clean" }
      Choice { text: "Як на екрані"; on: broadcastSettings.content === "screen"; onClicked: broadcastSettings.content = "screen" }
      Choice { text: "Вибрати"; on: broadcastSettings.content === "custom"; onClicked: broadcastSettings.content = "custom" }
     }
     RowLayout {
      visible: broadcastSettings.content === "custom"
      Choice { text: (broadcastSettings.includeOsd ? "✓ " : "") + "OSD станції"; on: broadcastSettings.includeOsd; onClicked: broadcastSettings.includeOsd = !broadcastSettings.includeOsd }
      Choice { text: (broadcastSettings.includeWindows ? "✓ " : "") + "Вікна потоків"; on: broadcastSettings.includeWindows; onClicked: broadcastSettings.includeWindows = !broadcastSettings.includeWindows }
     }
     RowLayout {
      Text { text: "Розмір"; color: theme.textDim }
      Repeater { model: [{v:"source",t:"Як є"},{v:"1080",t:"1080p"},{v:"720",t:"720p"},{v:"480",t:"480p"}]; delegate: Choice { required property var modelData; text: modelData.t; on: broadcastSettings.size === modelData.v; onClicked: broadcastSettings.size = modelData.v } }
     }
     RowLayout {
      Text { text: "Кадри"; color: theme.textDim }
      Repeater { model: [{v:"source",t:"Як у камери"},{v:"60",t:"60"},{v:"30",t:"30"}]; delegate: Choice { required property var modelData; text: modelData.t; on: broadcastSettings.fps === modelData.v; onClicked: broadcastSettings.fps = modelData.v } }
     }
     RowLayout {
      Text { text: "Якість"; color: theme.textDim }
      Repeater { model: [{v:"high",t:"Висока"},{v:"normal",t:"Середня"},{v:"low",t:"Економна"}]; delegate: Choice { required property var modelData; text: modelData.t; on: broadcastSettings.quality === modelData.v; onClicked: broadcastSettings.quality = modelData.v } }
     }
    }
   }
   Text { text: "Запис відео не змінює ці параметри, а трансляція не вмикає запис."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Item { Layout.fillHeight: true }
  }
 }
}
