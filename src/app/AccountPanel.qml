import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Accounts of this station: which is active, switching (restarts the station with that
// account's cameras and settings), adding one, and the active account's details.
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()
 signal addRequested()
 property string message: ""
 property string switchTo: ""

 ColumnLayout {
  anchors.fill: parent
  spacing: 12
  RowLayout {
   Layout.fillWidth: true
   Text { text: "АКАУНТИ"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "accountAdd"; text: "＋  Додати акаунт"; Layout.preferredHeight: theme.target; onClicked: root.addRequested() }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  Repeater {
   model: account.accounts
   delegate: Rectangle {
    required property var modelData
    Layout.fillWidth: true
    implicitHeight: 54
    radius: 10
    color: modelData.active ? theme.surface2 : "transparent"
    border.color: modelData.active ? theme.accent : theme.line
    RowLayout {
     anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 10
     spacing: 10
     Text { text: modelData.active ? "●" : "○"; color: modelData.active ? theme.accent : theme.textDim; font.pixelSize: 14 }
     ColumnLayout {
      spacing: 0; Layout.fillWidth: true
      Text { text: modelData.callsign; color: theme.text; font.pixelSize: 15; font.bold: true }
      Text { text: modelData.modeLabel + (modelData.email ? " · " + modelData.email : ""); color: theme.textDim; font.pixelSize: 12 }
     }
     Text { visible: modelData.active; text: "активний"; color: theme.accent; font.pixelSize: 12; font.bold: true }
     Button { objectName: "accountSwitch"; visible: !modelData.active; text: "Перейти"; Layout.preferredHeight: 36; onClicked: root.switchTo = modelData.id }
    }
   }
  }
  Text {
   visible: account.accounts.length === 0
   text: "Акаунта ще немає. Створіть його — ваші камери й налаштування перейдуть у нього."
   color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Rectangle {
   visible: root.switchTo !== ""
   Layout.fillWidth: true
   implicitHeight: confirmRow.implicitHeight + 20
   radius: 10; color: theme.warnTint; border.color: theme.warn
   RowLayout {
    id: confirmRow
    anchors.fill: parent; anchors.margins: 10
    Text { text: "Станція перезапуститься з камерами й налаштуваннями іншого акаунта."; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Button { text: "Скасувати"; flat: true; onClicked: root.switchTo = "" }
    Button { objectName: "accountSwitchConfirm"; text: "Перейти"; onClicked: account.switchTo(root.switchTo) }
   }
  }
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; visible: account.accounts.length > 0 }
  GridLayout {
   visible: account.accounts.length > 0
   columns: 2; columnSpacing: 12; rowSpacing: 10
   Layout.fillWidth: true
   Text { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
   TextField { id: callsignField; objectName: "accountCallsign"; text: account.callsign; maximumLength: 40; Layout.fillWidth: true }
   Text { text: "Пошта для відновлення"; color: theme.text; font.pixelSize: 14 }
   TextField { id: emailField; objectName: "accountEmail"; text: account.email; placeholderText: "name@example.com"; maximumLength: 120; Layout.fillWidth: true }
   Text { text: "Назва станції"; color: theme.text; font.pixelSize: 14 }
   TextField { id: stationField; objectName: "accountStation"; text: account.stationName; placeholderText: "Наприклад, Станція 1"; maximumLength: 40; Layout.fillWidth: true }
  }
  RowLayout {
   visible: account.accounts.length > 0
   Layout.fillWidth: true
   Text { text: root.message; color: root.message === "Збережено." ? theme.ok : theme.bad; font.pixelSize: 13; Layout.fillWidth: true }
   Button {
    objectName: "accountSave"
    text: "Зберегти"
    Layout.preferredHeight: theme.target
    onClicked: root.message = account.save(callsignField.text, emailField.text, stationField.text) ? "Збережено." : "Перевірте позивний і пошту."
   }
  }
  Text {
   text: "Сервер групи (створити свій або доєднатися за кодом) з’явиться в наступній версії. Тоді камери й налаштування будуть спільні для пілотів групи і з’являтимуться на будь-якому комп’ютері після входу."
   color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Item { Layout.fillHeight: true }
 }
}
