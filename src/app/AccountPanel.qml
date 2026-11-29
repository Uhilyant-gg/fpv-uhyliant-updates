import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The local account: the pilot's call sign and the station name. The devices of this station
// belong to it; cloud sync and sharing a device with another pilot come later.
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
   Text { text: "АКАУНТ"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  Text {
   text: "Акаунт зберігається на цьому комп’ютері. До нього належать усі камери станції (зараз: " + account.deviceCount + ")."
   color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  GridLayout {
   columns: 2; columnSpacing: 12; rowSpacing: 10
   Layout.fillWidth: true
   Text { text: "Позивний пілота"; color: theme.text; font.pixelSize: 14 }
   TextField { id: callsignField; objectName: "accountCallsign"; text: account.callsign; placeholderText: "Наприклад, Сокіл"; maximumLength: 40; Layout.fillWidth: true }
   Text { text: "Назва станції"; color: theme.text; font.pixelSize: 14 }
   TextField { id: stationField; objectName: "accountStation"; text: account.stationName; placeholderText: "Наприклад, Станція 1"; maximumLength: 40; Layout.fillWidth: true }
  }
  RowLayout {
   Layout.fillWidth: true
   Text { text: root.message; color: theme.ok; font.pixelSize: 13; Layout.fillWidth: true }
   Button {
    objectName: "accountSave"
    text: "Зберегти"
    Layout.preferredHeight: theme.target
    onClicked: root.message = account.save(callsignField.text, stationField.text) ? "Збережено." : "Не вдалося зберегти."
   }
  }
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line }
  Text { text: "Хмара"; color: theme.text; font.pixelSize: 15; font.bold: true }
  Text {
   text: "Незабаром: вхід на іншому комп’ютері з усіма вашими камерами й налаштуваннями, і можливість поділитися камерою з іншим пілотом. Поки що перенести налаштування можна резервною копією (вкладка ліворуч)."
   color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Item { Layout.fillHeight: true }
 }
}
