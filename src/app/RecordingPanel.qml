import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Flight videos: the folder, then the recordings by day. How they are recorded is set in
// «Налаштування станції» → «Запис відео» (RecordingSettingsPanel.qml).
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property bool inHub: false  // in a hub the hub's one «Закрити» serves
 signal settingsRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color line: theme.line
 property color green: theme.ok
 property color red: theme.bad

 Component.onCompleted: dvrRuntime.refreshRecordings()

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   Text { text: "Записи відео"; color: root.fg; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "recordingClose"; visible: !root.inHub; flat: true; Layout.preferredHeight: theme.target; text: "Закрити"; onClicked: root.closeRequested() }
  }

  // Where the videos are; how they are recorded is set in «Налаштування станції» → «Запис відео».
  RowLayout {
   objectName: "recordingFolderRow"
   Layout.fillWidth: true
   spacing: 8
   Text { text: "Папка відео:"; color: root.sub; font.pixelSize: 13 }
   Text {
    objectName: "recordingFolderText"
    text: dvrRuntime.folder
    color: root.fg; font.pixelSize: 13; font.bold: true; elide: Text.ElideMiddle; Layout.fillWidth: true
   }
   Button { objectName: "openRecordingFolder"; flat: true; text: "Відкрити"; onClicked: dvrRuntime.openFolder() }
   Button { objectName: "recordingSettings"; flat: true; text: "Налаштування запису…"; onClicked: root.settingsRequested()
    HoverHint { text: "Папка, вміст, формат, розмір, кадри, якість — у «Налаштування станції» → «Запис відео»." } }
  }

  Text {
   objectName: "recordingState"
   visible: dvrRuntime.recording
   text: "● Іде запис: " + dvrRuntime.elapsedText
   color: root.red; font.bold: true
   Layout.fillWidth: true
  }

  Text {
   visible: dvrRuntime.recordings.length === 0
   text: "Записів ще немає. Під час польоту натисніть «● REC» або F9."
   color: root.sub; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Item { visible: dvrRuntime.recordings.length === 0; Layout.fillHeight: true }

  // The recordings by day: each card says everything, ▶ opens it in the player chosen in Windows.
  Rectangle {
   visible: dvrRuntime.recordings.length > 0
   Layout.fillWidth: true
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
    ScrollBar.vertical: ScrollBar { policy: list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
    section.property: "day"
    section.delegate: Text {
     required property string section
     text: section
     color: root.sub; font.pixelSize: 12; font.bold: true
     topPadding: 8; bottomPadding: 4; leftPadding: 6
    }
    delegate: Rectangle {
     id: card
     required property var modelData
     objectName: "recordingItem"
     width: list.width - theme.scrollGutter
     height: 56
     radius: 8
     color: cardHover.hovered ? theme.hover : theme.surface
     border.color: theme.line
     property bool confirmDelete: false
     HoverHandler { id: cardHover }
     RowLayout {
      anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 8
      spacing: 12
      Button {
       objectName: "recordingPlay"
       Layout.preferredWidth: 40; Layout.preferredHeight: 40
       Accessible.name: "Переглянути"
       onClicked: dvrRuntime.playRecording(card.modelData.path)
       HoverHint { text: "Відкрити в програвачі, вибраному у Windows." }
       background: Rectangle { radius: 20; color: parent.hovered ? theme.accentHover : theme.accent }
       contentItem: Item { SidebarIcon { anchors.centerIn: parent; anchors.horizontalCenterOffset: 2; width: 18; height: 18; kind: "play"; color: theme.onAccent } }
      }
      Text { text: card.modelData.time; color: root.fg; font.pixelSize: 16; font.bold: true; font.family: theme.mono }
      ColumnLayout {
       spacing: 0
       Layout.fillWidth: true
       Text { text: card.modelData.name; color: root.fg; font.pixelSize: 13; elide: Text.ElideMiddle; Layout.fillWidth: true }
       Text { text: card.modelData.size + " · " + card.modelData.format; color: root.sub; font.pixelSize: 11 }
      }
      Button {
       objectName: "recordingDelete"
       flat: true
       text: card.confirmDelete ? "Точно видалити?" : "Видалити"
       visible: cardHover.hovered || card.confirmDelete
       font.pixelSize: 12
       onClicked: { if (!card.confirmDelete) { card.confirmDelete = true; return } dvrRuntime.deleteRecording(card.modelData.path) }
       HoverHint { text: "Запис піде в Кошик Windows — його можна відновити." }
      }
     }
    }
   }
  }
 }
}
