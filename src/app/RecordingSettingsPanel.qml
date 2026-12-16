import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

// «Налаштування станції» → «Запис відео» (owner, 2026-12-03: moved here from the records list):
// where the videos are kept and how they are recorded. The records stay in «Польотні логи» → «Відео».
Item {
 Theme { id: theme }
 id: root
 property color fg: theme.text
 property color sub: theme.textDim
 property color line: theme.line
 property color green: theme.ok
 property color red: theme.bad
 readonly property var opts: dvrRuntime.options

 // One choice of the recording options: a label and a row of buttons.
 component Choice: RowLayout {
  id: choice
  property string key
  property string label
  property var values: []   // [{value, text}]
  spacing: 4
  Text { text: choice.label; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; Layout.preferredWidth: 60 }
  Repeater {
   model: choice.values
   delegate: Button {
    required property var modelData
    objectName: "dvrOption-" + choice.key + "-" + modelData.value
    readonly property bool on: root.opts[choice.key] === modelData.value
    text: modelData.text
    enabled: !dvrRuntime.recording
    font.family: theme.font; font.pixelSize: 14
    implicitHeight: 34
    onClicked: dvrRuntime.setOption(choice.key, modelData.value)
    HoverHint { text: modelData.hint || "" }
    background: Rectangle { radius: 14; opacity: parent.enabled ? 1 : 0.5; color: parent.on ? theme.winAccentBg : (parent.hovered ? theme.winBg : "transparent"); border.width: 1; border.color: parent.on ? theme.winAccentBorder : theme.winBorderStrong }
    contentItem: Text { text: parent.text; font: parent.font; opacity: parent.enabled ? 1 : 0.5; color: parent.on ? theme.winAccentText : theme.winText; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
   }
  }
 }

 ColumnLayout {
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  spacing: 12

  WindowHeader { icon: "movie"; title: "Запис відео"; closable: false }
  Text {
   text: "Запис вмикає кнопка «● REC» на польотному екрані або клавіша F9. Записи — у «Польотні логи» → «Відео». Поки йде запис, налаштування змінити не можна."
   color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  // Where the videos are kept: the same row as the flight log's folder.
  Rectangle {
   Layout.fillWidth: true
   implicitHeight: folderRow.implicitHeight + 20
   radius: 10
   color: theme.winTile
   RowLayout {
    id: folderRow
    objectName: "recordingFolderRow"
    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
    anchors.margins: 10
    spacing: 8
    Icon { name: "folder"; size: 18; color: theme.winText2 }
    Text { text: "Папка відео"; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
    Text {
     objectName: "recordingFolderText"
     text: dvrRuntime.folder + (dvrRuntime.folderIsDefault ? "  (типова)" : "")
     color: theme.winText; font.family: theme.font; font.pixelSize: 14; elide: Text.ElideMiddle; Layout.fillWidth: true
    }
    WindowButton { objectName: "chooseRecordingFolder"; text: "Змінити…"; enabled: !dvrRuntime.recording; onClicked: folderDialog.open()
     hint: "Куди зберігаються відео польотів. Запис: кнопка «● REC» на екрані польоту або клавіша F9." }
    WindowButton { objectName: "openRecordingFolder"; text: "Відкрити"; onClicked: dvrRuntime.openFolder() }
    WindowButton { objectName: "resetRecordingFolder"; text: "Типова"; visible: !dvrRuntime.folderIsDefault; enabled: !dvrRuntime.recording; onClicked: dvrRuntime.resetFolder() }
   }
  }

  // How videos are recorded, in one compact block: hints under the mouse instead of text.
  Rectangle {
   objectName: "recordingOptions"
   Layout.fillWidth: true
   implicitHeight: optionsFlow.implicitHeight + 20
   radius: 10
   color: theme.winTile
   Column {
    id: optionsFlow
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
    anchors.margins: 10
    spacing: 8
    Choice { key: "content"; label: "Вміст"; values: [
      {value: "clean", text: "Чисте відео", hint: "Лише головний потік, точно як знімає камера. Найкраща якість, найменше навантаження."},
      {value: "screen", text: "Як на екрані", hint: "Відео, OSD станції й вікна додаткових потоків — рівно те, що бачить пілот. Банери й кнопки не записуються."},
      {value: "custom", text: "Вибрати", hint: "Самі вирішуєте: OSD станції та/або вікна додаткових потоків."}] }
    // The two layers, only for "Вибрати".
    Row {
     visible: root.opts.content === "custom"
     spacing: 4
     leftPadding: 64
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
       implicitHeight: 34
       font.family: theme.font; font.pixelSize: 14
       onClicked: dvrRuntime.setOption(modelData.key, on ? "0" : "1")
       HoverHint { text: modelData.hint }
       background: Rectangle { radius: 14; opacity: parent.enabled ? 1 : 0.5; color: parent.on ? theme.winOkBg : "transparent"; border.width: 1; border.color: parent.on ? theme.winOkText : theme.winBorderStrong }
       contentItem: Text { text: parent.text; font: parent.font; opacity: parent.enabled ? 1 : 0.5; color: parent.on ? theme.winOkText : theme.winText; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
      }
     }
    }
    // The USB camera's second stream (owner decision C): its own file beside the main one, or none.
    Choice { key: "second"; label: "USB-відео"; values: [
      {value: "0", text: "Лише основне", hint: "Записується тільки відео з камери."},
      {value: "1", text: "Основне + тепловізор", hint: "Друге відео (USB-пристрій) — окремим файлом поряд з основним, як прийшло з камери."}] }
    // The camera's sound in the file (owner 2026-12-16), on by default; off = no sound track at all.
    WinCheckBox {
     objectName: "dvrOption-sound"
     text: "Записувати звук"
     checked: root.opts.sound !== "0"
     enabled: !dvrRuntime.recording
     onToggled: dvrRuntime.setOption("sound", checked ? "1" : "0")
     hint: "Звук з мікрофона камери — у файл відео. Вимкнено: файл без звукової доріжки. Не залежить від гучності на ПК."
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
   color: dvrRuntime.recording || dvrRuntime.statusLevel === "error" ? theme.winBadText : theme.winOkText
   font.family: theme.font; font.pixelSize: 14; font.weight: dvrRuntime.recording ? Font.DemiBold : Font.Normal
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }

 }

 FolderDialog {
  id: folderDialog
  title: "Папка для записів відео"
  currentFolder: dvrRuntime.folderUrl
  onAccepted: dvrRuntime.setFolder(selectedFolder.toString())
 }
}
