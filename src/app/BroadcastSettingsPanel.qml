import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtCore

// Configuration only. Starting/stopping and live status belong on the flight screen.
// The choices mirror the recording tab: what goes on air, size, frames and quality.
Item {
 id: root
 Theme { id: theme }
 property string validationMessage: ""
 readonly property var config: broadcastSettings
 readonly property var opts: broadcastRuntime.options

 Settings {
  id: broadcastSettings
  category: "video-broadcast"
  property string protocol: "rtsp"
  property string destination: ""
 }

 function validDestination(value) {
  var text = String(value || "").trim()
  if (text === "") return true
  return /^(rtsps?|srt|rtmps?):\/\/.+/i.test(text)
 }
 function saveDestination() {
  var value = destinationField.text.trim()
  if (!validDestination(value)) {
   validationMessage = "Адреса має починатися з rtsp://, srt:// або rtmp://."
   return
  }
  broadcastSettings.destination = value
  validationMessage = value === "" ? "Адресу не задано. Вкажіть сервер перед початком трансляції." : "Налаштування збережено."
 }

 component Choice: RowLayout {
  id: choice
  property string key
  property string label
  property var values: []
  spacing: 3
  Text { text: choice.label; color: theme.textDim; font.pixelSize: 12; Layout.rightMargin: 3 }
  Repeater {
   model: choice.values
   delegate: Button {
    required property var modelData
    objectName: "broadcastOption-" + choice.key + "-" + modelData.value
    readonly property bool on: root.opts[choice.key] === modelData.value
    text: modelData.text
    enabled: !broadcastRuntime.streaming
    font.pixelSize: 12; font.bold: on
    Layout.preferredHeight: 30
    onClicked: broadcastRuntime.setOption(choice.key, modelData.value)
    HoverHint { text: modelData.hint || "" }
    background: Rectangle { radius: 7; color: parent.on ? theme.surface2 : "transparent"; border.color: parent.on ? theme.accent : theme.line; border.width: parent.on ? 2 : 1 }
    contentItem: Text { text: parent.text; font: parent.font; color: parent.enabled ? theme.text : theme.textFaint; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
   }
  }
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
      Text { text: "RTSP, SRT або RTMP"; color: theme.textDim; font.pixelSize: 12 }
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
    implicitHeight: optionsFlow.implicitHeight + 16
    radius: 10; color: theme.surface2; border.color: theme.line
    Flow {
     id: optionsFlow
     anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
     anchors.margins: 8
     spacing: 14
     Choice { key: "content"; label: "Вміст"; values: [
       {value: "clean", text: "Чисте відео", hint: "Лише головний потік камери, без перекодування: найкраща якість і найменше навантаження. Працює за будь-якого з'єднання — станція бере відео з камери або з власної ретрансляції. Потрібен RTSP-сервер."},
       {value: "screen", text: "Як на екрані", hint: "Відео, OSD станції й вікна додаткових потоків — рівно те, що бачить пілот. Кодується на станції."},
       {value: "custom", text: "Вибрати", hint: "Самі вирішуєте: OSD станції та/або вікна додаткових потоків."}] }
     Row {
      visible: root.opts.content === "custom"
      spacing: 4
      Repeater {
       model: [
        {key: "osd", text: "OSD станції", hint: "Телеметрія, батарея і зв’язок, які малює станція. OSD камери чи польотника є у відео завжди."},
        {key: "overlays", text: "Вікна потоків", hint: "Вікна додаткових потоків поверх головного (картинка в картинці)."}
       ]
       delegate: Button {
        required property var modelData
        readonly property bool on: root.opts[modelData.key] === "1"
        objectName: "broadcastOption-" + modelData.key
        text: (on ? "✓ " : "") + modelData.text
        enabled: !broadcastRuntime.streaming
        height: 30
        font.pixelSize: 12; font.bold: on
        onClicked: broadcastRuntime.setOption(modelData.key, on ? "0" : "1")
        HoverHint { text: modelData.hint }
        background: Rectangle { radius: 7; color: parent.on ? theme.okTint : "transparent"; border.color: parent.on ? theme.ok : theme.line }
        contentItem: Text { text: parent.text; font: parent.font; color: parent.enabled ? theme.text : theme.textFaint; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
       }
      }
     }
     Choice { key: "size"; label: "Розмір"; values: [{value: "screen", text: "Як є", hint: "Розмір картинки без змін."}, {value: "1080", text: "1080p"}, {value: "720", text: "720p"}, {value: "480", text: "480p"}] }
     Choice { key: "fps"; label: "Кадри"; values: [{value: "source", text: "Як у камери", hint: "Скільки дає камера (для картинки з екрана — до 30)."}, {value: "60", text: "60"}, {value: "30", text: "30", hint: "Легше для слабкого комп’ютера й каналу."}] }
     Choice { key: "quality"; label: "Якість"; values: [{value: "high", text: "Висока", hint: "До 4 Мбіт/с: чіткіше, більше трафіку."}, {value: "normal", text: "Середня", hint: "До 2,5 Мбіт/с — робочий вибір для Starlink."}, {value: "low", text: "Економна", hint: "До 1,2 Мбіт/с: для слабкого каналу."}] }
    }
   }

   Text {
    objectName: "broadcastEncoderNote"
    visible: !broadcastRuntime.encoderAvailable
    text: "Для «як на екрані» потрібен кодувальник у комплекті станції. Перевстановіть повну версію — або транслюйте чисте відео камери."
    color: theme.warn; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text { text: "Запис відео не змінює ці параметри, а трансляція не вмикає запис."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Item { Layout.fillHeight: true }
  }
 }
}
