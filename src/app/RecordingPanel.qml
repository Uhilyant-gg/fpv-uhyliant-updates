import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

// Flight videos: laid out like the flight log. On top the folder and how videos are recorded;
// on the left the recordings by day, on the right the chosen one with its actions.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color line: theme.line
 property color green: theme.ok
 property color red: theme.bad
 property string selected: ""
 property var chosen: ({})
 property bool confirmDelete: false
 readonly property var opts: dvrRuntime.options

 function choose(item) {
  chosen = item || ({})
  selected = item ? item.path : ""
  confirmDelete = false
 }
 Component.onCompleted: {
  dvrRuntime.refreshRecordings()
  if (dvrRuntime.recordings.length > 0) choose(dvrRuntime.recordings[0])
 }

 // One choice of the recording options: a label and a row of buttons.
 component Choice: RowLayout {
  id: choice
  property string key
  property string label
  property var values: []   // [{value, text}]
  spacing: 3
  Text { text: choice.label; color: root.sub; font.pixelSize: 12; Layout.rightMargin: 3 }
  Repeater {
   model: choice.values
   delegate: Button {
    required property var modelData
    objectName: "dvrOption-" + choice.key + "-" + modelData.value
    readonly property bool on: root.opts[choice.key] === modelData.value
    text: modelData.text
    enabled: !dvrRuntime.recording
    font.pixelSize: 12; font.bold: on
    Layout.preferredHeight: 30
    onClicked: dvrRuntime.setOption(choice.key, modelData.value)
    HoverHint { text: modelData.hint || "" }
    background: Rectangle { radius: 7; color: parent.on ? theme.surface2 : "transparent"; border.color: parent.on ? theme.accent : theme.line; border.width: parent.on ? 2 : 1 }
    contentItem: Text { text: parent.text; font: parent.font; color: parent.enabled ? root.fg : theme.textFaint; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
   }
  }
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   Text { text: "Записи відео"; color: root.fg; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "recordingClose"; flat: true; Layout.preferredHeight: theme.target; text: "Закрити"; onClicked: root.closeRequested() }
  }

  // Where the videos are kept: the same row as the flight log's folder.
  RowLayout {
   objectName: "recordingFolderRow"
   Layout.fillWidth: true
   spacing: 8
   Text { text: "Папка відео:"; color: root.sub; font.pixelSize: 13 }
   Text {
    objectName: "recordingFolderText"
    text: dvrRuntime.folder + (dvrRuntime.folderIsDefault ? "  (типова)" : "")
    color: root.fg; font.pixelSize: 13; font.bold: true; elide: Text.ElideMiddle; Layout.fillWidth: true
   }
   Button { objectName: "chooseRecordingFolder"; flat: true; text: "Змінити…"; enabled: !dvrRuntime.recording; onClicked: folderDialog.open()
    HoverHint { text: "Куди зберігаються відео польотів. Запис: кнопка «● REC» на екрані польоту або клавіша F9." } }
   Button { objectName: "openRecordingFolder"; flat: true; text: "Відкрити"; onClicked: dvrRuntime.openFolder() }
   Button { objectName: "resetRecordingFolder"; flat: true; text: "Типова"; visible: !dvrRuntime.folderIsDefault; enabled: !dvrRuntime.recording; onClicked: dvrRuntime.resetFolder() }
  }

  // How videos are recorded, in one compact block: hints under the mouse instead of text.
  Rectangle {
   objectName: "recordingOptions"
   Layout.fillWidth: true
   implicitHeight: optionsFlow.implicitHeight + 16
   radius: 10
   color: theme.surface2
   border.color: root.line
   Flow {
    id: optionsFlow
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
    anchors.margins: 8
    spacing: 14
    Choice { key: "content"; label: "Вміст"; values: [
      {value: "clean", text: "Чисте відео", hint: "Лише головний потік, точно як знімає камера. Найкраща якість, найменше навантаження."},
      {value: "screen", text: "Як на екрані", hint: "Відео, OSD станції й вікна додаткових потоків — рівно те, що бачить пілот. Банери й кнопки не записуються."},
      {value: "custom", text: "Вибрати", hint: "Самі вирішуєте: OSD станції та/або вікна додаткових потоків."}] }
    // The two layers, only for "Вибрати".
    Row {
     visible: root.opts.content === "custom"
     spacing: 4
     Repeater {
      model: [
       {key: "osd", text: "OSD станції", hint: "Телеметрія, батарея, зв’язок, які малює станція. OSD, «впалене» камерою чи польотником, є у відео завжди."},
       {key: "overlays", text: "Вікна потоків", hint: "Вікна додаткових потоків поверх головного (картинка в картинці)."}
      ]
      delegate: Button {
       required property var modelData
       readonly property bool on: root.opts[modelData.key] === "1"
       objectName: "dvrOption-" + modelData.key
       text: (on ? "✓ " : "") + modelData.text
       enabled: !dvrRuntime.recording
       height: 30
       font.pixelSize: 12; font.bold: on
       onClicked: dvrRuntime.setOption(modelData.key, on ? "0" : "1")
       HoverHint { text: modelData.hint }
       background: Rectangle { radius: 7; color: parent.on ? theme.okTint : "transparent"; border.color: parent.on ? theme.ok : theme.line }
       contentItem: Text { text: parent.text; font: parent.font; color: parent.enabled ? root.fg : theme.textFaint; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
      }
     }
    }
    Choice { key: "format"; label: "Формат"; values: [
      {value: "mp4", text: "MP4", hint: "Відкривається будь-де."},
      {value: "mkv", text: "MKV", hint: "Не зіпсується, якщо запис обірветься (наприклад, вимкнулось живлення)."}] }
    Choice { key: "size"; label: "Розмір"; values: [{value: "screen", text: "Як є", hint: "Розмір картинки без змін."}, {value: "1080", text: "1080p"}, {value: "720", text: "720p"}, {value: "480", text: "480p"}] }
    Choice { key: "fps"; label: "Кадри"; values: [{value: "source", text: "Як у камери", hint: "Скільки дає камера (для запису з екрана — до 30)."}, {value: "60", text: "60"}, {value: "30", text: "30", hint: "Легше для слабкого комп’ютера."}] }
    Choice { key: "quality"; label: "Якість"; values: [{value: "high", text: "Висока", hint: "До 5 ГБ на годину."}, {value: "normal", text: "Середня", hint: "Близько 2–3 ГБ на годину."}, {value: "low", text: "Економна", hint: "Близько 1 ГБ на годину."}] }
   }
  }

  Text {
   objectName: "recordingState"
   visible: dvrRuntime.recording || dvrRuntime.status !== ""
   text: dvrRuntime.recording ? "● Іде запис: " + dvrRuntime.elapsedText : dvrRuntime.status
   color: dvrRuntime.recording || dvrRuntime.statusLevel === "error" ? root.red : root.green
   font.bold: dvrRuntime.recording
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }

  Text {
   visible: dvrRuntime.recordings.length === 0
   text: "Записів ще немає. Під час польоту натисніть «● REC» або F9."
   color: root.sub; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Item { visible: dvrRuntime.recordings.length === 0; Layout.fillHeight: true }

  RowLayout {
   visible: dvrRuntime.recordings.length > 0
   Layout.fillWidth: true
   Layout.fillHeight: true
   spacing: 12

   Rectangle {
    Layout.preferredWidth: 330
    Layout.fillHeight: true
    radius: 10
    color: theme.surface2
    border.color: root.line
    ListView {
     id: list
     objectName: "recordingList"
     anchors.fill: parent
     anchors.margins: 6
     clip: true
     spacing: 4
     model: dvrRuntime.recordings
     section.property: "day"
     section.delegate: Text {
      required property string section
      text: section
      color: root.sub; font.pixelSize: 12; font.bold: true
      topPadding: 8; bottomPadding: 4; leftPadding: 6
     }
     delegate: Button {
      id: row
      required property var modelData
      objectName: "recordingItem"
      width: list.width
      height: 56
      padding: 8
      background: Rectangle {
       radius: 8
       color: root.selected === row.modelData.path ? theme.okTint : theme.surface2
       border.color: root.selected === row.modelData.path ? root.green : theme.hover
      }
      contentItem: RowLayout {
       spacing: 10
       Text { text: row.modelData.time; color: root.fg; font.pixelSize: 16; font.bold: true; font.family: theme.mono }
       ColumnLayout {
        spacing: 0
        Layout.fillWidth: true
        Text { text: row.modelData.name; color: root.fg; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.fillWidth: true }
        Text { text: row.modelData.size; color: root.sub; font.pixelSize: 11 }
       }
       Rectangle {
        radius: 6
        implicitWidth: fmt.implicitWidth + 12
        implicitHeight: 20
        color: theme.unknownTint
        Text { id: fmt; anchors.centerIn: parent; text: row.modelData.format; color: root.sub; font.pixelSize: 11 }
       }
      }
      onClicked: root.choose(modelData)
     }
    }
   }

   Rectangle {
    Layout.fillWidth: true
    Layout.fillHeight: true
    radius: 10
    color: theme.surface2
    border.color: root.line
    ColumnLayout {
     anchors.fill: parent
     anchors.margins: 14
     spacing: 6
     Text { objectName: "recordingTitle"; text: root.chosen.name || ""; color: root.fg; font.pixelSize: 17; font.bold: true; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
     Text { visible: !!root.chosen.day; text: (root.chosen.day || "") + " · " + (root.chosen.time || "") + " · " + (root.chosen.size || "") + " · " + (root.chosen.format || ""); color: root.sub; font.pixelSize: 13 }
     Item { Layout.fillHeight: true }
     RowLayout {
      Layout.fillWidth: true
      Button { objectName: "recordingPlay"; text: "▶  Переглянути"; enabled: root.selected !== ""; onClicked: dvrRuntime.playRecording(root.selected) }
      Button { objectName: "recordingOpenFolder"; text: "Відкрити папку"; flat: true; onClicked: dvrRuntime.openFolder() }
      Item { Layout.fillWidth: true }
      Button {
       objectName: "recordingDelete"
       text: root.confirmDelete ? "Точно видалити?" : "Видалити"
       enabled: root.selected !== ""
       onClicked: {
        if (!root.confirmDelete) { root.confirmDelete = true; return }
        dvrRuntime.deleteRecording(root.selected)
        root.choose(dvrRuntime.recordings.length > 0 ? dvrRuntime.recordings[0] : null)
       }
      }
     }
    }
   }
  }
 }

 FolderDialog {
  id: folderDialog
  title: "Папка для записів відео"
  currentFolder: dvrRuntime.folderUrl
  onAccepted: { dvrRuntime.setFolder(selectedFolder.toString()); root.choose(dvrRuntime.recordings.length > 0 ? dvrRuntime.recordings[0] : null) }
 }
}
