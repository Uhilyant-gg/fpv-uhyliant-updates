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
   PlainText { text: "ЩО НОВОГО"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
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
     PlainText { text: "Вийшла версія " + updater.availableVersion; color: theme.text; font.pixelSize: 17; font.bold: true; Layout.fillWidth: true }
     // Downloads by itself, never in flight (owner 2026-12-10): only «Перезапустити й оновити».
     PlainText { visible: updater.updateState === "available"; text: "завантажу після польоту"; color: theme.textDim; font.pixelSize: 14 }
     Button {
      objectName: "whatsNewRestart"
      visible: updater.updateState === "ready"
      text: "⟳  Перезапустити й оновити"; font.bold: true
      Layout.preferredHeight: theme.target
      onClicked: updater.install()
     }
     PlainText { visible: updater.updateState === "download"; text: "Завантаження… " + updater.progress + "%"; color: theme.text; font.pixelSize: 14 }
    }
    Repeater {
     model: updater.releaseNotes
     delegate: PlainText { required property var modelData; text: "•  " + modelData; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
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
     PlainText { text: "Версія " + modelData.version; color: theme.text; font.pixelSize: 16; font.bold: true }
     Rectangle {
      visible: modelData.version === updater.currentVersion
      radius: 8; color: theme.surface2; border.color: theme.accent
      implicitWidth: yours.implicitWidth + 14; implicitHeight: yours.implicitHeight + 6
      PlainText { id: yours; anchors.centerIn: parent; text: "ваша версія"; color: theme.accent; font.pixelSize: 12; font.bold: true }
     }
    }
    Repeater {
     model: modelData.items
     delegate: PlainText { required property var modelData; text: "•  " + modelData; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
   }
  }
 }
}
