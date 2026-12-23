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
 readonly property bool soundMakesMp4: dvrRuntime.mkvWithSoundIsMp4 === true && root.opts.sound === "1"

 // The verdict: what recording does now, and how much room the disk has.
 function verdictText() {
  var free = dvrRuntime.freeSpaceText
  return "F9 або «● REC» на екрані польоту" + (free !== "" ? " · на диску " + free : "")
 }

 Flickable {
  anchors.fill: parent
  contentWidth: width
  contentHeight: column.implicitHeight
  clip: true
  ColumnLayout {
   id: column
   width: Math.min(parent.width, 760)
   spacing: 12

   WindowHeader { icon: "movie"; title: "Запис відео"; closable: false }
   VerdictCard {
    objectName: "recordingVerdict"
    level: dvrRuntime.recording || dvrRuntime.statusLevel === "error" ? "bad" : (dvrRuntime.lowSpace ? "warn" : "off")
    title: dvrRuntime.recording ? "● Іде запис · " + dvrRuntime.elapsedText : (dvrRuntime.lowSpace ? "Запис вимкнено · мало місця на диску" : "Запис вимкнено")
    text: dvrRuntime.recording ? "Поки йде запис, налаштування змінити не можна. Записи — у «Польотні логи» → «Відео»." : root.verdictText()
    titleName: "recordingVerdictTitle"
    textName: "recordingVerdictText"
    PlainText {
     objectName: "recordingState"
     visible: !dvrRuntime.recording && dvrRuntime.status !== ""
     text: dvrRuntime.status
     color: dvrRuntime.statusLevel === "error" ? theme.winBadText : theme.winOkText
     font.family: theme.font; font.pixelSize: 14
     wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
   }

   SettingCard {
    objectName: "recordingOptions"
    title: "Що записувати"
    info: "Записи — у «Польотні логи» → «Відео». Поки йде запис, налаштування змінити не можна."
    SettingRow {
     label: "Вміст"; prefix: "dvrOption-content"; current: root.opts.content; enabled: !dvrRuntime.recording
     onChosen: function(value) { dvrRuntime.setOption("content", value) }
     values: [
      {value: "clean", text: "Чисте відео", hint: "Лише головний потік, точно як знімає камера. Найкраща якість, найменше навантаження."},
      {value: "screen", text: "Як на екрані", hint: "Відео, OSD станції й вікна додаткових потоків — рівно те, що бачить пілот. Банери й кнопки не записуються."},
      {value: "custom", text: "Вибрати", hint: "Самі вирішуєте: OSD станції та/або вікна додаткових потоків."}]
    }
    // The two layers, only for «Вибрати».
    RowLayout {
     visible: root.opts.content === "custom"
     Layout.leftMargin: 130
     spacing: 16
     Repeater {
      model: [
       {key: "osd", text: "OSD станції", hint: "Телеметрія, батарея, зв’язок, які малює станція. OSD, «впалене» камерою чи польотником, є у відео завжди."},
       {key: "overlays", text: "Вікна потоків", hint: "Вікна додаткових потоків поверх головного (картинка в картинці)."}
      ]
      delegate: WinCheckBox {
       required property var modelData
       objectName: "dvrOption-" + modelData.key
       text: modelData.text
       hint: modelData.hint
       checked: root.opts[modelData.key] === "1"
       enabled: !dvrRuntime.recording
       onToggled: dvrRuntime.setOption(modelData.key, checked ? "1" : "0")
      }
     }
    }
    // The USB camera's second stream (owner decision C): its own file beside the main one, or none.
    SettingRow {
     label: "Камера 2 · USB"; prefix: "dvrOption-second"; current: root.opts.second; enabled: !dvrRuntime.recording
     onChosen: function(value) { dvrRuntime.setOption("second", value) }
     values: [
      {value: "0", text: "Лише основна", hint: "Записується тільки відео з камери."},
      {value: "1", text: "Основна + камера 2", hint: "Друге відео (USB-пристрій) — окремим файлом поряд з основним, як прийшло з камери."}]
    }
    // The camera's sound in the file (owner 2026-12-16), on by default; off = no sound track at all.
    WinCheckBox {
     objectName: "dvrOption-sound"
     text: "Записувати звук"
     checked: root.opts.sound !== "0"
     enabled: !dvrRuntime.recording
     onToggled: dvrRuntime.setOption("sound", checked ? "1" : "0")
     hint: "Звук з мікрофона камери — у файл відео. Вимкнено: файл без звукової доріжки. Не залежить від гучності на ПК."
    }
   }

   SettingCard {
    title: "Якість"
    SettingRow {
     label: "Розмір"; prefix: "dvrOption-size"; current: root.opts.size; enabled: !dvrRuntime.recording
     onChosen: function(value) { dvrRuntime.setOption("size", value) }
     values: [{value: "screen", text: "Як є", hint: "Розмір картинки без змін."}, {value: "1080", text: "1080p"}, {value: "720", text: "720p"}, {value: "480", text: "480p"}]
    }
    SettingRow {
     label: "Кадри"; prefix: "dvrOption-fps"; current: root.opts.fps; enabled: !dvrRuntime.recording
     onChosen: function(value) { dvrRuntime.setOption("fps", value) }
     values: [{value: "source", text: "Як у камери", hint: "Скільки дає камера (для запису з екрана — до 30)."}, {value: "60", text: "60"}, {value: "30", text: "30", hint: "Легше для слабкого комп’ютера."}]
    }
    SettingRow {
     label: "Якість"; prefix: "dvrOption-quality"; current: root.opts.quality; enabled: !dvrRuntime.recording
     onChosen: function(value) { dvrRuntime.setOption("quality", value) }
     values: [{value: "high", text: "Висока", hint: "До 5 ГБ на годину."}, {value: "normal", text: "Середня", hint: "Близько 2–3 ГБ на годину."}, {value: "low", text: "Економна", hint: "Близько 1 ГБ на годину."}]
    }
   }

   // The file format and where the videos are kept: always visible (owner 2026-12-17).
   SettingCard {
    title: "Файл"
    SettingRow {
     label: "Формат"; prefix: "dvrOption-format"; current: root.opts.format; enabled: !dvrRuntime.recording
     onChosen: function(value) { dvrRuntime.setOption("format", value) }
     values: [
      {value: "mp4", text: "MP4", hint: "Відкривається будь-де."},
      {value: "mkv", text: soundMakesMp4 ? "MKV (зі звуком буде MP4)" : "MKV",
       hint: soundMakesMp4 ? "Зі звуком на Windows файл записується як MP4: це не MKV. Без звуку — справжній MKV, що не зіпсується при обриві."
        : "Не зіпсується, якщо запис обірветься (наприклад, вимкнулось живлення)."}]
    }
    RowLayout {
     objectName: "recordingFolderRow"
     Layout.fillWidth: true
     spacing: 8
     PlainText { text: "Папка відео"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; Layout.preferredWidth: 122 }
     PlainText {
      objectName: "recordingFolderText"
      text: dvrRuntime.folder + (dvrRuntime.folderIsDefault ? "  (типова)" : "")
      color: theme.winText2; font.family: theme.font; font.pixelSize: 13; elide: Text.ElideMiddle; Layout.fillWidth: true
     }
     WindowButton { objectName: "chooseRecordingFolder"; text: "Змінити…"; enabled: !dvrRuntime.recording; onClicked: folderDialog.open()
      hint: "Куди зберігаються відео польотів." }
     WindowButton { objectName: "openRecordingFolder"; text: "Відкрити"; onClicked: dvrRuntime.openFolder() }
     WindowButton { objectName: "resetRecordingFolder"; text: "Типова"; visible: !dvrRuntime.folderIsDefault; enabled: !dvrRuntime.recording; onClicked: dvrRuntime.resetFolder() }
    }
   }
   Item { Layout.preferredHeight: 8 }
  }
 }

 FolderDialog {
  id: folderDialog
  title: "Папка для записів відео"
  currentFolder: dvrRuntime.folderUrl
  onAccepted: dvrRuntime.setFolder(selectedFolder.toString())
 }
}
