import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// This station: its name (seen by the group) and the encrypted backup of its settings.
// Video broadcast has its own tab in the station settings.
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()
 property string message: ""
 ColumnLayout {
  anchors.fill: parent
  spacing: 12
  RowLayout {
   Layout.fillWidth: true
   spacing: 12
   Text { text: "Назва станції"; color: theme.text; font.pixelSize: 14 }
   TextField { id: stationField; objectName: "stationName"; text: account.stationName; placeholderText: "Наприклад, Станція 1"; maximumLength: 40; Layout.fillWidth: true }
   Button {
    objectName: "stationNameSave"
    text: "Зберегти"
    Layout.preferredHeight: theme.target
    onClicked: root.message = account.saveStationName(stationField.text) ? "Збережено." : "Не вдалося зберегти."
   }
   Text { visible: root.message !== ""; text: root.message; color: root.message === "Збережено." ? theme.ok : theme.bad; font.pixelSize: 13 }
  }
  Text { text: "Назву станції бачать пілоти вашої групи у списку станцій."; color: theme.textFaint; font.pixelSize: 12 }
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line }
  BackupPanel { Layout.fillWidth: true; Layout.fillHeight: true; onCloseRequested: root.closeRequested() }
 }
}
