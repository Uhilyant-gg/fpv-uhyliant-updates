import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The current account: call sign and recovery e-mail, its password, leaving all its servers (the
// account stays) and deleting the account from this station. Accounts are switched in the 👤 list
// on the home screen; servers in "Сервери".
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()
 property string message: ""
 property string passwordMessage: ""
 property bool showPassword: false

 Flickable {
  id: scroll
  anchors.fill: parent
  contentHeight: body.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
 ColumnLayout {
  id: body
  width: scroll.width - 14
  spacing: 12
  RowLayout {
   Layout.fillWidth: true
   Text { text: "Налаштування акаунта «" + account.displayName + "»"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  Text {
   text: "Серверів: " + account.servers.length + ". Особисті налаштування (OSD, вікна, пульт, мітки на карті) належать акаунту й не змінюються, коли ви переходите між його серверами."
   color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  GridLayout {
   columns: 2; columnSpacing: 12; rowSpacing: 10
   Layout.fillWidth: true
   Text { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
   TextField { id: callsignField; objectName: "accountCallsign"; text: account.callsign; maximumLength: 40; Layout.fillWidth: true }
   Text { text: "Пошта для відновлення"; color: theme.text; font.pixelSize: 14 }
   TextField { id: emailField; objectName: "accountEmail"; text: account.email; placeholderText: "name@example.com"; maximumLength: 120; Layout.fillWidth: true }
  }
  RowLayout {
   Layout.fillWidth: true
   Text { text: root.message; color: root.message === "Збережено." ? theme.ok : theme.bad; font.pixelSize: 13; Layout.fillWidth: true }
   Button {
    objectName: "accountSave"
    text: "Зберегти"
    Layout.preferredHeight: theme.target
    onClicked: root.message = account.save(callsignField.text, emailField.text, "") ? "Збережено." : "Перевірте позивний і пошту."
   }
  }

  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line }
  // The account's password: switching to this account and signing in to its groups on other PCs.
  Text { text: account.hasPassword ? "Пароль" : "Пароль не задано"; color: account.hasPassword ? theme.text : theme.warn; font.pixelSize: 16; font.bold: true }
  Text {
   visible: !account.hasPassword
   text: "Задайте пароль: без нього на цей акаунт може перейти будь-хто на станції, і не можна додати сервер групи."
   color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  GridLayout {
   objectName: "accountPassword"
   columns: 2; columnSpacing: 12; rowSpacing: 8
   Layout.fillWidth: true
   Text { visible: account.hasPassword; text: "Поточний"; color: theme.text; font.pixelSize: 14 }
   TextField { id: oldField; visible: account.hasPassword; objectName: "accountOldPassword"; echoMode: root.showPassword ? TextInput.Normal : TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
   Text { text: "Новий"; color: theme.text; font.pixelSize: 14 }
   RowLayout {
    Layout.fillWidth: true
    spacing: 6
    TextField { id: newField; objectName: "accountNewPassword"; echoMode: root.showPassword ? TextInput.Normal : TextInput.Password; placeholderText: "Щонайменше 8 символів"; maximumLength: 128; Layout.fillWidth: true }
    Button {
     Layout.preferredWidth: 40; Layout.preferredHeight: 40
     Accessible.name: root.showPassword ? "Сховати пароль" : "Показати пароль"
     ToolTip.visible: hovered; ToolTip.text: Accessible.name
     onClicked: root.showPassword = !root.showPassword
     contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: root.showPassword ? "eye-off" : "eye"; color: theme.text } }
    }
   }
   Text { text: "Ще раз"; color: theme.text; font.pixelSize: 14 }
   TextField { id: repeatField; objectName: "accountRepeatPassword"; echoMode: root.showPassword ? TextInput.Normal : TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
  }
  RowLayout {
   Layout.fillWidth: true
   Text { text: root.passwordMessage; color: root.passwordMessage === "Пароль збережено." ? theme.ok : theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Button {
    objectName: "accountPasswordSave"
    text: account.hasPassword ? "Змінити пароль" : "Задати пароль"
    Layout.preferredHeight: theme.target
    onClicked: {
     if (newField.text !== repeatField.text) { root.passwordMessage = "Паролі не збігаються."; return }
     var e = account.setPassword(oldField.text, newField.text)
     root.passwordMessage = e === "" ? "Пароль збережено." : e
     if (e === "") { oldField.text = ""; newField.text = ""; repeatField.text = ""; root.showPassword = false }
    }
   }
  }

  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 8 }
  // Leave every server (the account stays), or delete the account from this station.
  ColumnLayout {
   id: danger
   objectName: "accountDanger"
   Layout.fillWidth: true
   spacing: 8
   property string asking: ""
   RowLayout {
    visible: danger.asking === ""
    Layout.fillWidth: true
    Text { text: account.inFlight ? "Під час польоту недоступно." : ""; color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true }
    Button {
     objectName: "accountLeaveAll"
     visible: account.servers.length > 0
     text: "Вийти з усіх серверів"
     enabled: !account.inFlight
     Layout.preferredHeight: theme.target
     onClicked: danger.asking = "servers"
    }
    Button {
     objectName: "accountRemove"
     text: "Видалити акаунт"
     enabled: !account.inFlight
     Layout.preferredHeight: theme.target
     onClicked: danger.asking = "account"
     contentItem: Text { text: parent.text; color: theme.bad; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
   Text {
    visible: danger.asking !== ""
    text: danger.asking === "servers" ? "Вийти з усіх серверів?" : "Видалити акаунт «" + account.displayName + "»?"
    color: theme.bad; font.pixelSize: 16; font.bold: true
   }
   Text {
    visible: danger.asking !== ""
    text: danger.asking === "servers"
     ? "Станція вийде з мереж усіх груп цього акаунта; ваш власний сервер групи перестане працювати (щоб група жила далі, спершу передайте його іншій станції). Акаунт і його налаштування лишаються. Станція перезапуститься."
     : "Акаунт, його сервери на цій станції й налаштування зникнуть зі станції (дані відкладуться окремою папкою на диску). Станція перезапуститься."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    visible: danger.asking === "account" && account.hasPassword
    Layout.fillWidth: true
    Text { text: "Пароль акаунта"; color: theme.text; font.pixelSize: 14 }
    TextField { id: removePassword; objectName: "accountRemovePassword"; echoMode: TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
   }
   RowLayout {
    visible: danger.asking !== ""
    Layout.alignment: Qt.AlignRight
    Text { id: dangerError; color: theme.bad; font.pixelSize: 13 }
    Button { text: "Скасувати"; flat: true; onClicked: { danger.asking = ""; removePassword.text = ""; dangerError.text = "" } }
    Button {
     objectName: "accountDangerConfirm"
     text: danger.asking === "servers" ? "Вийти з усіх" : "Видалити акаунт"
     onClicked: {
      if (danger.asking === "servers") dangerError.text = groupServer.leaveAllServers() ? "" : "Не вдалося."
      else { dangerError.text = account.removePerson(account.personId, removePassword.text); removePassword.text = "" }
     }
     contentItem: Text { text: parent.text; color: theme.bad; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
  }
  Item { Layout.fillHeight: true }
 }
 }
}
