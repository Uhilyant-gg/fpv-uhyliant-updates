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
 }

 function validDestination(value) {
  var text = String(value || "").trim()
  if (text === "") return true
  return /^rtsps?:\/\/.+/i.test(text)
 }
 function saveDestination() {
  var value = destinationField.text.trim()
  if (!validDestination(value)) {
   validationMessage = "Адреса має починатися з rtsp:// або rtsps://."
   return
  }
  broadcastSettings.destination = value
  validationMessage = value === "" ? "Адресу не задано. Вкажіть сервер перед початком трансляції." : "Налаштування збережено."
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
    text: "Запуск, зупинка й поточний стан — на польотному екрані, кнопка «◉ LIVE» поруч із записом."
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
      Text { text: "RTSP"; color: theme.text; font.bold: true }
      Text { text: "SRT ще не підтримується"; color: theme.textFaint; font.pixelSize: 12 }
     }
     RowLayout {
      Layout.fillWidth: true; spacing: 8
      TextField {
       id: destinationField
       objectName: "broadcastDestination"
       text: broadcastSettings.destination
       placeholderText: "rtsp://сервер/потік"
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
    implicitHeight: contentColumn.implicitHeight + 20
    radius: 10; color: theme.surface2; border.color: theme.line
    ColumnLayout {
     id: contentColumn
     anchors.fill: parent; anchors.margins: 10; spacing: 6
     Text { text: "Що йде в трансляцію"; color: theme.text; font.bold: true }
     Text {
      text: "Чисте відео камери — те саме, що бачить пілот. Станція передає його без перекодування, тож OSD станції та додаткові вікна залишаються на станції."
      color: theme.textDim; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     Text {
      text: "Розмір, кадри й бітрейт задає відеопресет камери: клавіші 1…0 на польотному екрані."
      color: theme.textDim; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
    }
   }
   Text { text: "Запис відео не змінює ці параметри, а трансляція не вмикає запис."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Item { Layout.fillHeight: true }
  }
 }
}
