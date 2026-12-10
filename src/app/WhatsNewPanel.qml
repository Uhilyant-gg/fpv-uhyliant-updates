import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// "Що нового": a newer version (with its button) on top, then the history of changes by version.
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()

 ColumnLayout {
  anchors.fill: parent
  spacing: 12
  RowLayout {
   Layout.fillWidth: true
   Text { text: "ЩО НОВОГО"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "whatsNewClose"; text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  Rectangle {
   objectName: "whatsNewUpdate"
   visible: updater.updateState === "available" || updater.updateState === "ready" || updater.updateState === "download"
   Layout.fillWidth: true
   implicitHeight: updateColumn.implicitHeight + 28
   radius: 12
   color: theme.okTint
   border.color: theme.ok
   ColumnLayout {
    id: updateColumn
    anchors.fill: parent; anchors.margins: 14
    spacing: 6
    RowLayout {
     Layout.fillWidth: true
     Text { text: "Вийшла версія " + updater.availableVersion; color: theme.text; font.pixelSize: 17; font.bold: true; Layout.fillWidth: true }
     Button {
      objectName: "whatsNewUpdateButton"
      visible: updater.updateState === "available"
      text: "⬆  Оновити"; font.bold: true
      Layout.preferredHeight: theme.target
      onClicked: { updater.download(); root.closeRequested() }
      background: Rectangle { radius: theme.radius; color: parent.hovered ? Qt.lighter(theme.ok, 1.15) : theme.ok }
      contentItem: Text { text: parent.text; font: parent.font; color: theme.dark ? "#06200f" : "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
     }
     Button {
      visible: updater.updateState === "ready"
      text: "Перезапустити станцію"; font.bold: true
      Layout.preferredHeight: theme.target
      onClicked: updater.install()
     }
     Text { visible: updater.updateState === "download"; text: "Завантаження… " + updater.progress + "%"; color: theme.text; font.pixelSize: 14 }
    }
    Repeater {
     model: updater.releaseNotes
     delegate: Text { required property var modelData; text: "•  " + modelData; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
   }
  }
  ListView {
   id: history
   objectName: "whatsNewHistory"
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   spacing: 14
   model: changelog.versions
   ScrollBar.vertical: ScrollBar { policy: history.contentHeight > history.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
   delegate: ColumnLayout {
    required property var modelData
    width: history.width - theme.scrollGutter
    spacing: 4
    RowLayout {
     spacing: 8
     Text { text: "Версія " + modelData.version; color: theme.text; font.pixelSize: 16; font.bold: true }
     Rectangle {
      visible: modelData.version === updater.currentVersion
      radius: 8; color: theme.surface2; border.color: theme.accent
      implicitWidth: yours.implicitWidth + 14; implicitHeight: yours.implicitHeight + 6
      Text { id: yours; anchors.centerIn: parent; text: "ваша версія"; color: theme.accent; font.pixelSize: 12; font.bold: true }
     }
    }
    Repeater {
     model: modelData.items
     delegate: Text { required property var modelData; text: "•  " + modelData; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
   }
  }
 }
}
