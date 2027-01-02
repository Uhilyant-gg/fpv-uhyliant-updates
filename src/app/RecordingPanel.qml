import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Flight videos (owner 2026-12-16): the disk on top, the recordings by day with their first frame and their flight,
// the folder at the bottom. How they are recorded is set in «Налаштування станції» → «Запис відео»
// (RecordingSettingsPanel.qml).
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property bool inHub: false  // in a hub the hub's one «Закрити» serves
 signal settingsRequested()
 signal flightRequested(string path)
 readonly property var library: typeof videoLibrary !== "undefined" && videoLibrary ? videoLibrary : null
 readonly property var items: library ? library.items : []
 readonly property var previews: library ? library.previews : ({})
 readonly property var disk: library ? library.disk : ({})
 property string confirmPath: ""
 // «Точно?» waits for its button: a click outside does not close the window.
 readonly property bool closeBlocked: confirmPath !== ""

 Component.onCompleted: {
  dvrRuntime.refreshRecordings()
  if (library) library.reload()
 }

 Component.onDestruction: if (library && library.leave) library.leave()

 function remove(path) {
  if (confirmPath !== path) { confirmPath = path; return }
  if (library) library.release(path)
  dvrRuntime.deleteRecording(path)
  confirmPath = ""
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 10

  RowLayout {
   visible: !root.inHub
   Layout.fillWidth: true
   PlainText { text: "Записи відео"; color: theme.text; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
   CloseButton { objectName: "recordingClose"; onClicked: root.closeRequested() }
  }

  Rectangle {
   objectName: "recordingDisk"
   visible: !!root.disk.text
   Layout.fillWidth: true
   implicitHeight: diskColumn.implicitHeight + 16
   radius: 10
   color: root.disk.low ? theme.winWarnBg : theme.winTile
   ColumnLayout {
    id: diskColumn
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
    anchors.leftMargin: 11; anchors.rightMargin: 11; anchors.topMargin: 8
    spacing: 6
    PlainText {
     objectName: "recordingDiskText"
     text: root.disk.text || ""
     color: root.disk.low ? theme.winWarnText : theme.winText
     font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Rectangle { // how full the whole disk is
     Layout.fillWidth: true
     implicitHeight: 6
     radius: 3
     color: theme.winBorderStrong
     Rectangle { width: parent.width * (root.disk.filled || 0); height: parent.height; radius: 3; color: root.disk.low ? theme.winWarnFill : theme.winAccentFill }
    }
   }
  }

  PlainText {
   objectName: "recordingState"
   visible: dvrRuntime.recording
   text: "● Іде запис: " + dvrRuntime.elapsedText
   color: theme.winBadText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold
   Layout.fillWidth: true
  }

  PlainText {
   visible: root.items.length === 0
   text: "Записів ще немає. Під час польоту натисніть «● REC» або F9."
   color: theme.winText2; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Item { visible: root.items.length === 0; Layout.fillHeight: true }

  ListView {
   id: list
   objectName: "recordingList"
   visible: root.items.length > 0
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   spacing: 6
   // A new list (the flights' names come after the recordings) keeps the place of the old one.
   readonly property var rows: root.items
   onRowsChanged: { const y = contentY; model = rows; if (y > 0) { forceLayout(); contentY = y; returnToBounds() } }
   ScrollBar.vertical: ScrollBar { policy: list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
   section.property: "day"
   section.delegate: PlainText {
    required property string section
    text: section
    color: theme.winText2; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold
    topPadding: 6; bottomPadding: 6; leftPadding: 2
   }
   delegate: Rectangle {
    id: card
    required property var modelData
    objectName: "recordingItem"
    readonly property var preview: root.previews[modelData.key] || ({})
    readonly property bool confirming: root.confirmPath === modelData.path
    width: list.width - theme.scrollGutter
    height: Math.max(88, cardRow.implicitHeight + 16)
    radius: 10
    color: "transparent"
    border.width: 1
    border.color: theme.winBorder
    RowLayout {
     id: cardRow
     anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
     anchors.leftMargin: 8; anchors.rightMargin: 8
     spacing: 10
     Rectangle {
      Layout.preferredWidth: 128; Layout.preferredHeight: 72
      radius: 6
      color: theme.winTile
      clip: true
      Icon { anchors.centerIn: parent; name: "movie"; size: 24; color: theme.winMuted; visible: thumb.status !== Image.Ready }
      Image { id: thumb; objectName: "recordingThumb"; anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true; source: card.preview.picture || "" }
     }
     ColumnLayout {
      spacing: 3
      Layout.fillWidth: true
      RowLayout {
       Layout.fillWidth: true
       spacing: 8
       PlainText { text: card.modelData.time; color: theme.winText; font.family: theme.font; font.pixelSize: 17; font.weight: Font.DemiBold }
       PlainText { text: card.modelData.camera; color: theme.winText; font.family: theme.font; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
      }
      PlainText {
       objectName: "recordingFacts"
       // A record still in parts (dvr_join): «запис збирається…» while the station joins it, «запис у N частинах» when it could not.
       text: [card.modelData.note || card.preview.duration, card.modelData.size].filter(function(x) { return !!x }).join(" · ")
       color: theme.winText2; font.family: theme.font; font.pixelSize: 13
      }
      Rectangle {
       visible: card.modelData.breaks >= 0
       radius: 6
       implicitWidth: badge.implicitWidth + 12
       implicitHeight: badge.implicitHeight + 4
       color: card.modelData.breaks > 0 ? theme.winWarnBg : theme.winOkBg
       PlainText {
        id: badge
        objectName: "recordingBadge"
        anchors.centerIn: parent
        text: card.modelData.breaks > 0 ? "обривів: " + card.modelData.breaks : "без обривів"
        color: card.modelData.breaks > 0 ? theme.winWarnText : theme.winOkText
        font.family: theme.font; font.pixelSize: 13
       }
      }
     }
     WindowButton {
      objectName: "recordingFlight"
      visible: card.modelData.flight !== "" && !card.confirming
      text: "Відкрити політ"
      onClicked: root.flightRequested(card.modelData.flight)
     }
     WindowButton {
      objectName: "recordingPlay"
      visible: !card.confirming
      primary: true
      text: card.modelData.note ? "Відкрити папку" : "Переглянути"
      hint: card.modelData.note ? "Частини запису: станція збере їх в один файл сама." : "Відкрити в програвачі, вибраному у Windows."
      onClicked: dvrRuntime.playRecording(card.modelData.path)
     }
     PlainText { visible: card.confirming; text: "Видалити в Кошик?"; color: theme.winBadText; font.family: theme.font; font.pixelSize: 14 }
     WindowButton { objectName: "recordingDeleteCancel"; visible: card.confirming; text: "Ні"; onClicked: root.confirmPath = "" }
     WindowButton {
      objectName: "recordingDelete"
      visible: !card.modelData.note
      danger: true
      text: card.confirming ? "Так, у Кошик" : "Видалити"
      hint: "Запис піде в Кошик Windows — його можна відновити."
      onClicked: root.remove(card.modelData.path)
     }
    }
   }
  }

  // Where the videos are: a quiet line under everything.
  RowLayout {
   objectName: "recordingFolderRow"
   Layout.fillWidth: true
   spacing: 8
   PlainText { text: "Папка відео:"; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
   PlainText {
    objectName: "recordingFolderText"
    text: dvrRuntime.folder
    color: theme.winText; font.family: theme.font; font.pixelSize: 13; elide: Text.ElideMiddle; Layout.fillWidth: true
   }
   WindowButton { objectName: "openRecordingFolder"; text: "Відкрити"; onClicked: dvrRuntime.openFolder() }
   WindowButton { objectName: "recordingSettings"; text: "Налаштування запису…"; onClicked: root.settingsRequested() }
  }
 }
}
