import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The current account: call sign, the e-mail (needed for groups and password recovery), the
// password («Пароль задано ✓», fields only when changing it) and deleting the account from this
// station. Leaving a server is done in that server's settings. Accounts are switched in the 👤 list
// on the home screen; servers in "Сервери".
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()
 property string message: ""
 property bool startCameraPassword: false  // opened from the home screen's reminder
 property string passwordMessage: ""
 property bool showPassword: false
 property bool changingPassword: !account.hasPassword
 readonly property bool edited: callsignField.text !== account.callsign || emailField.text !== account.email

 Flickable {
  id: scroll
  anchors.fill: parent
  contentHeight: body.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
 ColumnLayout {
  id: body
  width: scroll.width - theme.scrollGutter
  spacing: 12
  RowLayout {
   Layout.fillWidth: true
   Text { text: "Акаунт «" + account.displayName + "»"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  GridLayout {
   columns: 2; columnSpacing: 12; rowSpacing: 10
   Layout.fillWidth: true
   Text { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
   TextField { id: callsignField; objectName: "accountCallsign"; text: account.callsign; maximumLength: 40; Layout.fillWidth: true; Layout.preferredHeight: theme.target }
   Text { text: "Пошта"; color: theme.text; font.pixelSize: 14 }
   TextField { id: emailField; objectName: "accountEmail"; text: account.email; placeholderText: "name@example.com"; maximumLength: 120; Layout.fillWidth: true; Layout.preferredHeight: theme.target }
   Item { width: 1; height: 1 }
   Text {
    objectName: "accountEmailHint"
    text: emailField.text.trim() === "" ? "Без пошти не вийде створити групу й відновити пароль." : "Для відновлення пароля й входу в групи."
    color: emailField.text.trim() === "" ? theme.warn : theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
  RowLayout {
   visible: root.edited || root.message !== ""
   Layout.fillWidth: true
   Text { text: root.message; color: root.message === "Збережено." ? theme.ok : theme.bad; font.pixelSize: 13; Layout.fillWidth: true }
   Button {
    objectName: "accountSave"
    visible: root.edited
    text: "Зберегти"
    Layout.preferredHeight: theme.target
    onClicked: root.message = account.save(callsignField.text, emailField.text, "") ? "Збережено." : "Перевірте позивний і пошту."
   }
  }

  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line }
  // The password: one line while it is set; the fields only when changing it.
  RowLayout {
   visible: !root.changingPassword
   Layout.fillWidth: true
   Text { objectName: "accountPasswordSet"; text: "Пароль задано ✓"; color: theme.text; font.pixelSize: 14; Layout.fillWidth: true }
   Text { visible: root.passwordMessage !== ""; text: root.passwordMessage; color: theme.ok; font.pixelSize: 13 }
   Button { objectName: "accountPasswordChange"; text: "Змінити пароль"; Layout.preferredHeight: theme.target; onClicked: { root.passwordMessage = ""; root.changingPassword = true } }
  }
  Text { visible: root.changingPassword; text: account.hasPassword ? "Новий пароль" : "Задайте пароль"; color: account.hasPassword ? theme.text : theme.warn; font.pixelSize: 16; font.bold: true }
  GridLayout {
   objectName: "accountPassword"
   visible: root.changingPassword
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
   visible: root.changingPassword
   Layout.fillWidth: true
   Text { text: root.passwordMessage; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Button {
    visible: account.hasPassword
    text: "Скасувати"; flat: true
    onClicked: { oldField.text = ""; newField.text = ""; repeatField.text = ""; root.showPassword = false; root.passwordMessage = ""; root.changingPassword = false }
   }
   Button {
    objectName: "accountPasswordSave"
    text: account.hasPassword ? "Змінити пароль" : "Задати пароль"
    Layout.preferredHeight: theme.target
    onClicked: {
     if (newField.text !== repeatField.text) { root.passwordMessage = "Паролі не збігаються."; return }
     var e = account.setPassword(oldField.text, newField.text)
     if (e !== "") { root.passwordMessage = e; return }
     oldField.text = ""; newField.text = ""; repeatField.text = ""; root.showPassword = false
     root.passwordMessage = "Збережено."
     root.changingPassword = false
    }
   }
  }

  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 8 }
  // The owner's own password for all cameras (owner, 2026-12-07): kept in Windows' vault, put on every camera.
  ColumnLayout {
   id: cameraPassword
   objectName: "accountCameraPassword"
   visible: typeof cameraPasswords !== "undefined" && cameraPasswords !== null
   readonly property bool isSet: visible && cameraPasswords.ownPassword
   property bool editing: root.startCameraPassword && !isSet
   Component.onCompleted: if (editing) cameraPasswordField.forceActiveFocus()
   property bool show: false
   property string message: ""
   Layout.fillWidth: true
   spacing: 8
   Text { text: "Пароль камер"; color: theme.text; font.pixelSize: 16; font.bold: true }
   RowLayout {
    visible: !cameraPassword.editing
    Layout.fillWidth: true
    Text {
     objectName: "accountCameraPasswordState"
     text: cameraPassword.isSet ? "Свій пароль задано ✓ — станція ставить його на всі камери." : "Станція ставить на камери свій випадковий пароль."
     color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    Text { visible: cameraPassword.message !== ""; text: cameraPassword.message; color: theme.ok; font.pixelSize: 13 }
    Button {
     objectName: "accountCameraPasswordChange"
     text: cameraPassword.isSet ? "Змінити" : "Задати свій"
     Layout.preferredHeight: theme.target
     onClicked: { cameraPassword.message = ""; cameraPassword.editing = true }
    }
   }
   RowLayout {
    visible: cameraPassword.editing
    Layout.fillWidth: true
    spacing: 6
    TextField {
     id: cameraPasswordField; objectName: "accountCameraPasswordField"
     echoMode: cameraPassword.show ? TextInput.Normal : TextInput.Password
     placeholderText: "8–64 латинські літери й цифри"; maximumLength: 64; Layout.fillWidth: true
    }
    Button {
     Layout.preferredWidth: 40; Layout.preferredHeight: 40
     Accessible.name: cameraPassword.show ? "Сховати пароль" : "Показати пароль"
     ToolTip.visible: hovered; ToolTip.text: Accessible.name
     onClicked: cameraPassword.show = !cameraPassword.show
     contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: cameraPassword.show ? "eye-off" : "eye"; color: theme.text } }
    }
    Button { text: "Скасувати"; flat: true; onClicked: { cameraPasswordField.text = ""; cameraPassword.show = false; cameraPassword.message = ""; cameraPassword.editing = false } }
    Button {
     objectName: "accountCameraPasswordSave"
     text: "Зберегти"
     Layout.preferredHeight: theme.target
     onClicked: {
      var e = cameraPasswords.setOwnPassword(cameraPasswordField.text)
      if (e !== "") { cameraPassword.message = ""; cameraPasswordError.text = e; return }
      cameraPasswordField.text = ""; cameraPassword.show = false; cameraPasswordError.text = ""
      cameraPassword.message = "Збережено."
      cameraPassword.editing = false
     }
    }
   }
   Text { id: cameraPasswordError; visible: cameraPassword.editing && text !== ""; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Text {
    visible: cameraPassword.editing
    text: "Станція збереже його в сховищі паролів Windows і сама поставить на всі камери, коли вони на землі."
    color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 8 }
  // Deleting the account from this station (asked with its password).
  ColumnLayout {
   id: danger
   objectName: "accountDanger"
   Layout.fillWidth: true
   spacing: 8
   property bool asking: false
   RowLayout {
    visible: !danger.asking
    Layout.fillWidth: true
    Text { text: account.inFlight ? "Під час польоту недоступно." : ""; color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true }
    Button {
     objectName: "accountRemove"
     text: "Видалити акаунт"
     enabled: !account.inFlight
     Layout.preferredHeight: theme.target
     onClicked: danger.asking = true
     contentItem: Text { text: parent.text; color: theme.bad; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
   Text { visible: danger.asking; text: "Видалити акаунт «" + account.displayName + "»?"; color: theme.bad; font.pixelSize: 16; font.bold: true }
   Text {
    visible: danger.asking
    text: "Акаунт, його сервери й налаштування зникнуть з цієї станції (дані відкладуться окремою папкою на диску). Станція перезапуститься."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    visible: danger.asking && account.hasPassword
    Layout.fillWidth: true
    Text { text: "Пароль акаунта"; color: theme.text; font.pixelSize: 14 }
    TextField { id: removePassword; objectName: "accountRemovePassword"; echoMode: TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
   }
   RowLayout {
    visible: danger.asking
    Layout.alignment: Qt.AlignRight
    Text { id: dangerError; color: theme.bad; font.pixelSize: 13 }
    Button { text: "Скасувати"; flat: true; onClicked: { danger.asking = false; removePassword.text = ""; dangerError.text = "" } }
    Button {
     objectName: "accountDangerConfirm"
     text: "Видалити акаунт"
     onClicked: { dangerError.text = account.removePerson(account.personId, removePassword.text); removePassword.text = "" }
     contentItem: Text { text: parent.text; color: theme.bad; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
  }
  Item { Layout.fillHeight: true }
 }
 }
}
