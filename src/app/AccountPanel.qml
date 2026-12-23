import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The current account: call sign, the e-mail (needed for groups and password recovery), the
// password («Пароль задано ✓», fields only when changing it) and, at the very bottom, taking the account off this
// PC or deleting it for good (from the cloud too). Leaving a server is done in that server's settings. Accounts are switched in the 👤 list
// on the home screen; servers in "Сервери".
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()
 property string message: ""
 property string passwordMessage: ""
 property bool showPassword: false
 property bool changingPassword: !account.hasPassword
 readonly property bool edited: callsignField.text !== account.callsign || emailField.text !== account.email
 // The window is only as tall as what it shows (owner, 2026-12-10).
 readonly property real wantedHeight: header.implicitHeight + 12 + body.implicitHeight
 // Closed by a click outside or Esc (CenterPopup.saveEdits): a change still being typed is saved first, as when typing
 // stops; a wrong one keeps the window open with its reason.
 function saveBeforeClose() {
  if (!root.edited) return true
  root.saveProfile()
  return !root.edited
 }
 // «Видалити акаунт?» waits: only its buttons.
 readonly property bool closeBlocked: danger.asking || forever.asking
 readonly property bool copyKnown: typeof dataTransfer !== "undefined" && dataTransfer !== null
 readonly property bool cloudKnown: typeof cloudAccount !== "undefined" && cloudAccount !== null && cloudAccount.available
 // The cloud account is known by its e-mail: it is not changed while the cloud is on.
 readonly property bool inCloud: cloudKnown && cloudAccount.state !== "off"
 // «Забули пароль?»: while the letter's code and a new password are asked (CloudBlock), nothing else of the password is.
 readonly property bool forgotten: cloudKnown && cloudAccount.forgotten
 component ForgotButton: Button {
  text: "Забули пароль?"; flat: true
  visible: root.cloudKnown && account.hasPassword && account.email !== "" && !cloudBlock.asksPassword
  enabled: root.cloudKnown && !cloudAccount.busy && !account.inFlight
  onClicked: { root.passwordMessage = ""; cloudAccount.forgotPassword() }
 }
 function closePasswordFields() {
  oldField.text = ""; newField.text = ""; repeatField.text = ""; root.showPassword = false; root.passwordMessage = ""; root.changingPassword = false
 }
 Connections {
  target: root.cloudKnown ? cloudAccount : null
  function onPasswordSet() { root.closePasswordFields(); root.copyAgain() }
 }
 property string copyMessage: ""
 // No «Зберегти» (owner, 2026-12-10): a change is written by itself once typing stops or the field is left; «✓
 // Збережено» only when the station really wrote it, a red reason otherwise.
 function saveProfile() {
  if (!root.edited) return
  if (callsignField.text.trim() === "") { root.message = "Позивний не може бути порожнім."; return }
  var mail = emailField.text.trim()
  if (mail !== "" && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(mail)) { root.message = "Пошта має бути як name@example.com."; return }
  if (account.save(callsignField.text, emailField.text, "")) {
   root.message = "✓ Збережено"
   if (!emailField.activeFocus) emailField.text = account.email  // shown as kept: lower case, no spaces
   savedTimer.restart()
  } else {
   root.message = "Не вдалося записати зміну. Спробуйте ще раз."
  }
 }
 // A new password (the account's or the cameras'): the encrypted copy is made again by itself.
 function copyAgain() {
  if (root.copyKnown) root.copyMessage = dataTransfer.saveLockedCopy()
 }
 Timer { id: typingTimer; interval: 1200; onTriggered: root.saveProfile() }
 Timer { id: savedTimer; interval: 3000; onTriggered: if (root.message === "✓ Збережено") root.message = "" }

 // The title and «Закрити» stand still; only the rest scrolls under them (owner 2.1.14).
 RowLayout {
  id: header
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  PlainText { text: "Акаунт «" + account.displayName + "»"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
  Button { text: "Закрити"; flat: true; onClicked: root.closeRequested() }
 }
 Flickable {
  id: scroll
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.top: header.bottom; anchors.topMargin: 12
  contentHeight: body.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: scroll.contentHeight > scroll.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
 ColumnLayout {
  id: body
  width: scroll.width - theme.scrollGutter
  spacing: 12
  GridLayout {
   columns: 2; columnSpacing: 12; rowSpacing: 10
   Layout.fillWidth: true
   PlainText { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
   TextField { id: callsignField; objectName: "accountCallsign"; text: account.callsign; maximumLength: 40; Layout.fillWidth: true; Layout.preferredHeight: theme.target
    onTextEdited: { root.message = ""; typingTimer.restart() }
    onEditingFinished: { typingTimer.stop(); root.saveProfile() } }
   PlainText { text: "Пошта"; color: theme.text; font.pixelSize: 14 }
   TextField { id: emailField; objectName: "accountEmail"; text: account.email; readOnly: root.inCloud || root.forgotten; placeholderText: "name@example.com"; maximumLength: 120; Layout.fillWidth: true; Layout.preferredHeight: theme.target
    onTextEdited: { root.message = ""; typingTimer.restart() }
    onEditingFinished: { typingTimer.stop(); root.saveProfile() } }
   Item { width: 1; height: 1 }
   PlainText {
    objectName: "accountEmailHint"
    text: root.message !== "" ? root.message
      : (emailField.text.trim() === "" ? "Без пошти не вийде створити групу й відновити пароль." : "Для відновлення пароля й входу в групи. Зміни зберігаються самі.")
    color: root.message === "✓ Збережено" ? theme.ok : (root.message !== "" ? theme.bad : (emailField.text.trim() === "" ? theme.warn : theme.textFaint))
    font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
  // The account is in the cloud by itself: its state, and what it needs from the pilot (one account, no switch).
  CloudBlock { id: cloudBlock; visible: root.cloudKnown; Layout.fillWidth: true }
  // Firmware licences (owner 2026-12-21): «Ліцензії: N»; «Панель розробника» for the developer account only.
  LicenceLine { Layout.fillWidth: true }

  Rectangle { visible: !root.forgotten; Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line }
  // The password: one line while it is set; the fields only when changing it.
  RowLayout {
   visible: !root.changingPassword && !root.forgotten
   Layout.fillWidth: true
   PlainText { objectName: "accountPasswordSet"; text: "Пароль задано ✓"; color: theme.text; font.pixelSize: 14; Layout.fillWidth: true }
   PlainText { visible: root.passwordMessage !== ""; text: root.passwordMessage; color: theme.ok; font.pixelSize: 13 }
   ForgotButton { objectName: "accountForgotPassword" }
   Button { objectName: "accountPasswordChange"; text: "Змінити пароль"; Layout.preferredHeight: theme.target; onClicked: { root.passwordMessage = ""; root.changingPassword = true } }
  }
  PlainText { visible: root.changingPassword && !root.forgotten; text: account.hasPassword ? "Новий пароль" : "Задайте пароль"; color: account.hasPassword ? theme.text : theme.warn; font.pixelSize: 16; font.bold: true }
  GridLayout {
   objectName: "accountPassword"
   visible: root.changingPassword && !root.forgotten
   columns: 2; columnSpacing: 12; rowSpacing: 8
   Layout.fillWidth: true
   PlainText { visible: account.hasPassword; text: "Поточний"; color: theme.text; font.pixelSize: 14 }
   TextField { id: oldField; visible: account.hasPassword; objectName: "accountOldPassword"; echoMode: root.showPassword ? TextInput.Normal : TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
   PlainText { text: "Новий"; color: theme.text; font.pixelSize: 14 }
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
   PlainText { text: "Ще раз"; color: theme.text; font.pixelSize: 14 }
   TextField { id: repeatField; objectName: "accountRepeatPassword"; echoMode: root.showPassword ? TextInput.Normal : TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
  }
  RowLayout {
   visible: root.changingPassword && !root.forgotten
   Layout.fillWidth: true
   PlainText { text: root.passwordMessage; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   ForgotButton { objectName: "accountForgotCurrent" }
   Button {
    visible: account.hasPassword
    text: "Скасувати"; flat: true
    onClicked: root.closePasswordFields()
   }
   Button {
    objectName: "accountPasswordSave"
    text: account.hasPassword ? "Змінити пароль" : "Задати пароль"
    Layout.preferredHeight: theme.target
    onClicked: {
     if (newField.text !== repeatField.text) { root.passwordMessage = "Паролі не збігаються."; return }
     // In the cloud the new password goes there first (the other PCs ask for it).
     var e = root.inCloud ? cloudAccount.changePassword(oldField.text, newField.text) : account.setPassword(oldField.text, newField.text)
     if (e !== "") { root.passwordMessage = e; return }
     root.closePasswordFields()
     root.passwordMessage = "✓ Збережено"
     root.copyAgain()
    }
   }
  }

  Rectangle { visible: root.cloudKnown; Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 8 }
  // «Вийти на всіх інших ПК» (owner 2026-12-21): every other PC's sign-in ends, a new password, new station keys and
  // cameras' password (each camera gets them on the ground; those not reached yet are listed).
  ColumnLayout {
   id: others
   objectName: "accountLogoutOthers"
   visible: root.cloudKnown
   property bool asking: false
   property bool show: false
   property string error: ""
   readonly property bool rotationKnown: typeof keyRotation !== "undefined" && keyRotation !== null
   readonly property var rotation: rotationKnown ? (keyRotation.state || ({})) : ({})
   Layout.fillWidth: true
   Layout.topMargin: 8
   spacing: 8
   RowLayout {
    visible: !others.asking
    Layout.fillWidth: true
    spacing: 10
    PlainText {
     text: "Загубили ПК або продали його? Інші ПК вийдуть з акаунта, а ключі станції й пароль камер зміняться."
     color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    Button {
     objectName: "accountLogoutOthersStart"
     text: "Вийти на всіх інших ПК"
     enabled: !account.inFlight && root.cloudKnown && (cloudAccount.state === "on" || cloudAccount.state === "offline")
     Layout.preferredHeight: theme.target
     onClicked: { others.error = ""; others.asking = true }
    }
   }
   PlainText {
    visible: !others.asking && account.inFlight
    text: "Під час польоту недоступно."
    color: theme.textFaint; font.pixelSize: 12
   }
   GridLayout {
    visible: others.asking
    columns: 2; columnSpacing: 12; rowSpacing: 8
    Layout.fillWidth: true
    PlainText { text: "Поточний пароль"; color: theme.text; font.pixelSize: 14 }
    TextField { id: othersOld; objectName: "accountLogoutOld"; echoMode: others.show ? TextInput.Normal : TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
    PlainText { text: "Новий пароль"; color: theme.text; font.pixelSize: 14 }
    RowLayout {
     Layout.fillWidth: true
     spacing: 6
     TextField { id: othersNew; objectName: "accountLogoutNew"; echoMode: others.show ? TextInput.Normal : TextInput.Password; placeholderText: "Щонайменше 8 символів"; maximumLength: 128; Layout.fillWidth: true }
     Button {
      Layout.preferredWidth: 40; Layout.preferredHeight: 40
      Accessible.name: others.show ? "Сховати пароль" : "Показати пароль"
      ToolTip.visible: hovered; ToolTip.text: Accessible.name
      onClicked: others.show = !others.show
      contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: others.show ? "eye-off" : "eye"; color: theme.text } }
     }
    }
   }
   RowLayout {
    visible: others.asking
    Layout.fillWidth: true
    PlainText { objectName: "accountLogoutError"; text: others.error; color: theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Button { text: "Скасувати"; flat: true; onClicked: { othersOld.text = ""; othersNew.text = ""; others.show = false; others.error = ""; others.asking = false } }
    Button {
     objectName: "accountLogoutConfirm"
     text: "Вийти на всіх інших ПК"
     enabled: root.cloudKnown && !cloudAccount.busy
     Layout.preferredHeight: theme.target
     onClicked: {
      var e = cloudAccount.logoutOthers(othersOld.text, othersNew.text)
      if (e !== "") { others.error = e; return }
      othersOld.text = ""; othersNew.text = ""; others.show = false; others.error = ""
      others.asking = false
      root.copyAgain()
     }
    }
   }
   PlainText {
    objectName: "accountRotationWaits"
    visible: text !== ""
    text: others.rotation.waits || ""
    color: theme.warn; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   PlainText {
    objectName: "accountRotationState"
    visible: (others.rotation.at || 0) > 0
    text: (others.rotation.left || []).length === 0
      ? "✓ Усі камери вже мають нові ключі й пароль."
      : "Ще не отримали нові ключі й пароль (отримають самі, щойно будуть на зв’язку на землі): " + others.rotation.left.join(", ")
    color: (others.rotation.left || []).length === 0 ? theme.ok : theme.warn
    font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 8 }
  // The cameras' hidden passwords (owner, 2026-12-21): one per camera, made and kept by the station, never shown.
  ColumnLayout {
   id: cameraPassword
   objectName: "accountCameraPassword"
   visible: typeof cameraPasswords !== "undefined" && cameraPasswords !== null
   Layout.fillWidth: true
   spacing: 4
   PlainText { text: "Паролі камер"; color: theme.text; font.pixelSize: 16; font.bold: true }
   PlainText {
    objectName: "accountCameraPasswordState"
    readonly property var cover: cameraPassword.visible ? (cameraPasswords.coverage || ({})) : ({})
    text: "Паролі камер — окремі для кожної камери, керує станція."
      + (cover.total > 0 && cover.on < cover.total ? " Ще не отримали свій: " + (cover.total - cover.on) + " (отримають самі на землі)." : "")
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  // The encrypted copy (the cameras' passwords in its 🔒 part): made again by itself after a new password.
  ColumnLayout {
   id: copyRow
   objectName: "accountCopy"
   visible: root.copyKnown
   readonly property var info: root.copyKnown ? (dataTransfer.lockedCopy || ({})) : ({})
   Layout.fillWidth: true
   spacing: 6
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    PlainText {
     objectName: "accountCopyState"
     text: "Копія даних: " + (!copyRow.info.when ? "немає"
       : (copyRow.info.needed ? "стара (" + copyRow.info.when + "), нового пароля в ній немає" : "зроблено ✓ (" + copyRow.info.when + ")"))
     color: copyRow.info.needed ? theme.warn : (copyRow.info.when ? theme.text : theme.textDim); font.pixelSize: 14; Layout.fillWidth: true
    }
    Button {
     objectName: "accountCopyMake"
     visible: copyRow.info.needed === true
     text: "Зробити копію"
     Layout.preferredHeight: theme.target
     onClicked: root.copyAgain()
    }
   }
   PlainText {
    objectName: "accountCopyHint"
    visible: copyRow.info.needed === true || root.copyMessage !== ""
    text: root.copyMessage !== "" ? root.copyMessage
      : "Нові паролі є лише на цьому ПК: без копії новий ПК не зможе зайти на камери. Копія зашифрована паролем акаунта."
    color: root.copyMessage !== "" ? theme.bad : theme.warn; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }

  // Set apart at the very bottom, always asked first (with the password): the account off this PC, or, an account in the
  // cloud, deleted for good. Outside the cloud there is only this PC's copy, so one button.
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; Layout.topMargin: 18 }
  ColumnLayout {
   id: danger
   objectName: "accountDanger"
   visible: !forever.asking
   Layout.fillWidth: true
   spacing: 8
   property bool asking: false
   RowLayout {
    visible: !danger.asking
    Layout.fillWidth: true
    spacing: 10
    Button {
     objectName: "accountRemove"
     text: root.inCloud ? "Прибрати з цього ПК…" : "Видалити акаунт…"
     flat: true
     enabled: !account.inFlight
     Layout.preferredHeight: theme.target
     onClicked: danger.asking = true
     contentItem: PlainText { text: parent.text; color: parent.enabled ? theme.bad : theme.textFaint; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
    PlainText { text: account.inFlight ? "Під час польоту недоступно." : "Спершу спитаю підтвердження."; color: theme.textFaint; font.pixelSize: 12; Layout.fillWidth: true }
   }
   PlainText { visible: danger.asking; text: (root.inCloud ? "Прибрати з цього ПК акаунт «" : "Видалити акаунт «") + account.displayName + "»?"; color: theme.bad; font.pixelSize: 16; font.bold: true }
   PlainText {
    visible: danger.asking
    text: "Акаунт, його сервери й налаштування зникнуть з цієї станції (дані відкладуться окремою папкою на диску). Станція перезапуститься."
      + (root.inCloud ? " У хмарі акаунт лишається: увійти в нього можна знову на будь-якому ПК." : "")
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    visible: danger.asking && account.hasPassword
    Layout.fillWidth: true
    PlainText { text: "Пароль акаунта"; color: theme.text; font.pixelSize: 14 }
    TextField { id: removePassword; objectName: "accountRemovePassword"; echoMode: TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
   }
   RowLayout {
    visible: danger.asking
    Layout.alignment: Qt.AlignRight
    PlainText { id: dangerError; color: theme.bad; font.pixelSize: 13 }
    Button { text: "Скасувати"; flat: true; onClicked: { danger.asking = false; removePassword.text = ""; dangerError.text = "" } }
    Button {
     objectName: "accountDangerConfirm"
     text: root.inCloud ? "Прибрати з цього ПК" : "Видалити акаунт"
     onClicked: { dangerError.text = account.removePerson(account.personId, removePassword.text); removePassword.text = "" }
     contentItem: PlainText { text: parent.text; color: theme.bad; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
  }
  // «Видалити акаунт назавжди» (cloud_runtime.deleteAccount): nothing changes here unless the cloud deleted it.
  ColumnLayout {
   id: forever
   objectName: "accountForever"
   visible: root.inCloud && !danger.asking
   Layout.fillWidth: true
   spacing: 8
   property bool asking: false
   property bool started: false
   property string error: ""
   function close() { asking = false; started = false; error = ""; foreverPassword.text = "" }
   RowLayout {
    visible: !forever.asking
    Layout.fillWidth: true
    spacing: 10
    Button {
     objectName: "accountForeverStart"
     text: "Видалити акаунт назавжди…"
     flat: true
     enabled: !account.inFlight
     Layout.preferredHeight: theme.target
     onClicked: forever.asking = true
     contentItem: PlainText { text: parent.text; color: parent.enabled ? theme.bad : theme.textFaint; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
    PlainText { text: account.inFlight ? "Під час польоту недоступно." : "І з хмари, без повернення."; color: theme.textFaint; font.pixelSize: 12; Layout.fillWidth: true }
   }
   PlainText { visible: forever.asking; text: "Видалити акаунт «" + account.displayName + "» назавжди?"; color: theme.bad; font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   PlainText {
    objectName: "accountForeverWhat"
    visible: forever.asking
    text: "З хмари зникнуть без повернення:\n"
      + "•  акаунт " + account.email + ", його сервери, пресети й налаштування;\n"
      + "•  паролі камер: самі камери вийдуть із груп і звільняться для нового власника;\n"
      + "•  ваші групи: кожна перейде адміну або найдавнішому учаснику, а якщо в ній лише ви — зникне. Мережа групи, що працює через цей ПК, зупиниться.\n"
      + "З цього ПК акаунт теж зникне (дані відкладуться окремою папкою на диску), станція перезапуститься. На інших ваших ПК лишиться копія — приберіть акаунт і там."
    color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    visible: forever.asking
    Layout.fillWidth: true
    PlainText { text: "Пароль акаунта"; color: theme.text; font.pixelSize: 14 }
    TextField { id: foreverPassword; objectName: "accountForeverPassword"; echoMode: TextInput.Password; maximumLength: 128; Layout.fillWidth: true }
   }
   RowLayout {
    visible: forever.asking
    Layout.fillWidth: true
    PlainText {
     objectName: "accountForeverError"
     text: forever.error !== "" ? forever.error : (!forever.started || !root.cloudKnown ? "" : (cloudAccount.busy ? "Видаляю…" : cloudAccount.message))
     color: forever.error === "" && forever.started && root.cloudKnown && cloudAccount.busy ? theme.textDim : theme.bad
     font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    Button { text: "Скасувати"; flat: true; enabled: !forever.started || !root.cloudKnown || !cloudAccount.busy; onClicked: forever.close() }
    Button {
     objectName: "accountForeverConfirm"
     text: "Видалити назавжди"
     enabled: root.cloudKnown && !cloudAccount.busy && foreverPassword.text !== ""
     onClicked: {
      forever.error = cloudAccount.deleteAccount(foreverPassword.text)
      forever.started = forever.error === ""
      foreverPassword.text = ""
     }
     contentItem: PlainText { text: parent.text; color: parent.enabled ? theme.bad : theme.textFaint; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
   }
  }

 }
 }
}
