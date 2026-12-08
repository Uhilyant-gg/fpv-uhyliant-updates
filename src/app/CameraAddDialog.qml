import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Додавання камери» (owner, 2026-12-05, option «А»): one window from «found» to «on the home screen».
// The steps run by themselves (camera_add); one question before the camera is wiped; on a failure a short reason
// and ONE action. When the network flash cannot work, the adapter / programmer steps open right here.
Item {
 id: root
 objectName: "cameraAddDialog"
 Theme { id: theme }
 readonly property bool known: typeof cameraAdd !== "undefined" && cameraAdd !== null
 readonly property string phase: known ? cameraAdd.phase : ""
 readonly property bool adapter: phase === "adapter"

 function icon(state) { return ({ok: "✓", skip: "—", work: "●", ask: "?", fail: "✗", wait: "○"})[state] || "○" }
 function tone(state) { return state === "ok" ? theme.ok : (state === "fail" ? theme.bad : (state === "work" || state === "ask" ? theme.accent : (state === "skip" ? theme.textDim : theme.textFaint))) }

 ColumnLayout {
  anchors.fill: parent
  spacing: 14

  RowLayout {
   Layout.fillWidth: true
   ColumnLayout {
    spacing: 2
    Text { text: root.known && cameraAdd.updating ? "Оновлення прошивки камери" : "Додавання камери"; color: theme.text; font.pixelSize: theme.title; font.bold: true }
    Text { text: root.known ? cameraAdd.name + (cameraAdd.host ? " · " + cameraAdd.host : "") : ""; color: theme.textDim; font.pixelSize: 13 }
   }
   Item { Layout.fillWidth: true }
   Button {
    objectName: "cameraAddClose"
    flat: true
    text: root.phase === "done" ? "Готово" : "Закрити"
    onClicked: cameraAdd.close()
    HoverHint { text: root.phase === "flash" || root.phase === "reboot" || root.phase === "prepare" || root.phase === "video" ? "Сховати вікно. Станція продовжить сама; камера з’явиться на головному екрані, коли буде готова." : "Закрити вікно." }
   }
  }

  // The steps, each with its state.
  Rectangle {
   visible: !root.adapter
   Layout.fillWidth: true
   implicitHeight: stepsColumn.implicitHeight + 24
   radius: theme.radius; color: theme.surface2; border.color: theme.line
   Column {
    id: stepsColumn
    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 14
    spacing: 10
    Repeater {
     model: root.known ? cameraAdd.steps : []
     delegate: Row {
      objectName: "cameraAddStep"
      required property var modelData
      spacing: 12
      Text { width: 22; horizontalAlignment: Text.AlignHCenter; text: root.icon(modelData.state); color: root.tone(modelData.state); font.pixelSize: 17; font.bold: true }
      Text {
       width: stepsColumn.width - 34
       wrapMode: Text.WordWrap
       text: modelData.title + (modelData.state === "skip" && modelData.note ? " — " + modelData.note : "")
       color: modelData.state === "wait" ? theme.textFaint : theme.text
       font.pixelSize: 15; font.bold: modelData.state === "work" || modelData.state === "ask" || modelData.state === "fail"
      }
     }
    }
   }
  }

  // What happens now (or why it stopped).
  Text {
   objectName: "cameraAddText"
   visible: !root.adapter && text !== ""
   Layout.fillWidth: true
   text: root.known ? cameraAdd.text : ""
   color: root.phase === "failed" ? theme.bad : (root.phase === "done" ? theme.ok : theme.text)
   font.pixelSize: 15; font.bold: root.phase === "failed" || root.phase === "done"
   wrapMode: Text.WordWrap
  }
  // How far the camera's current step is, where it says so (sending the file, writing the flash); else a spinner.
  RowLayout {
   objectName: "cameraAddProgress"
   visible: root.known && cameraAdd.percent >= 0
   Layout.fillWidth: true
   spacing: 12
   ProgressBar { Layout.fillWidth: true; from: 0; to: 100; value: root.known ? Math.max(0, cameraAdd.percent) : 0 }
   Text { text: (root.known ? Math.max(0, cameraAdd.percent) : 0) + " %"; color: theme.text; font.pixelSize: 15; font.bold: true }
  }
  BusyIndicator { visible: ["check", "flash", "reboot", "prepare", "video"].indexOf(root.phase) >= 0 && !(root.known && cameraAdd.percent >= 0); running: visible; Layout.preferredHeight: 34; Layout.preferredWidth: 34 }
  // The camera's own words (a line the station does not translate is shown as the camera said it), or a hint.
  Text {
   objectName: "cameraAddDetail"
   visible: !root.adapter && text !== ""
   Layout.fillWidth: true
   text: root.known ? cameraAdd.detail : ""
   color: theme.textDim
   font.pixelSize: 13; font.family: root.phase === "flash" ? "Consolas" : Qt.application.font.family
   wrapMode: Text.WrapAnywhere
   maximumLineCount: 3; elide: Text.ElideRight
  }

  // The one question, before the camera is wiped.
  Rectangle {
   objectName: "cameraAddQuestion"
   visible: root.phase === "confirm"
   Layout.fillWidth: true
   implicitHeight: questionColumn.implicitHeight + 28
   radius: theme.radius; color: theme.warnTint; border.color: theme.warn
   ColumnLayout {
    id: questionColumn
    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 14
    spacing: 12
    Text { Layout.fillWidth: true; text: root.known ? cameraAdd.question : ""; color: theme.text; font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap }
    // Which firmware (owner, 2026-12-07): asked every time, nothing remembered; ours only where an image is pinned.
    RowLayout {
     spacing: 12
     PrimaryButton {
      objectName: "cameraAddOurs"
      visible: root.known && cameraAdd.choosesFirmware
      big: false; text: "Uhiles (тестова)"
      onClicked: cameraAdd.confirm("uhyliant")
      HoverHint { text: "Uhiles — наша прошивка (Waybeam). Тестова: на справжній камері ще не перевірена. Пароля немає — станція входить ключем, записаним під час прошивки." }
     }
     PrimaryButton {
      objectName: "cameraAddConfirm"
      big: false
      text: root.known && cameraAdd.choosesFirmware ? "Офіційна OpenIPC" : (root.known && cameraAdd.updating ? "Оновити" : "Так, прошити")
      onClicked: cameraAdd.confirm("official")
      HoverHint { text: root.known && cameraAdd.updating ? "Станція запише нову прошивку тієї ж серії по мережі, а потім сама підготує камеру. Лише на землі." : "Перевірена станцією офіційна прошивка OpenIPC (2.6.12.05-lite). Після прошивки камера попросить перше налаштування на своїй сторінці." }
     }
     Button { text: "Скасувати"; flat: true; onClicked: cameraAdd.close() }
    }
   }
  }

  // The first setup on the camera's own page (official OpenIPC since 2026-12, owner «А», 2026-12-06): a PERSON
  // accepts its licence and pastes the station's password; the station waits and logs in by itself afterwards.
  Rectangle {
   objectName: "cameraAddClaim"
   visible: root.phase === "claim"
   Layout.fillWidth: true
   implicitHeight: claimColumn.implicitHeight + 28
   radius: theme.radius; color: theme.surface2; border.color: theme.accent
   ColumnLayout {
    id: claimColumn
    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 14
    spacing: 10
    Text { text: "Пароль станції для цієї камери"; color: theme.textDim; font.pixelSize: 13 }
    RowLayout {
     spacing: 12
     TextEdit {
      objectName: "cameraAddPassword"
      readOnly: true; selectByMouse: true
      text: root.known ? cameraAdd.claimPassword : ""
      color: theme.text; font.family: "Consolas"; font.pixelSize: 20; font.bold: true
     }
     Button {
      objectName: "cameraAddCopy"
      text: root.known && cameraAdd.copied ? "✓ Скопійовано" : "Скопіювати пароль"
      onClicked: cameraAdd.copyPassword()
      HoverHint { text: "Пароль зберігається лише в сховищі паролів Windows на цьому ПК. Вставте його на сторінці камери в обидва поля." }
     }
    }
    RowLayout {
     spacing: 12
     PrimaryButton { objectName: "cameraAddOpenPage"; big: false; text: "Відкрити сторінку камери"; onClicked: cameraAdd.openPage() }
     Text { text: root.known ? cameraAdd.pageHost : ""; color: theme.textDim; font.pixelSize: 13 }
    }
    RowLayout {
     spacing: 8
     BusyIndicator { running: root.phase === "claim"; Layout.preferredHeight: 22; Layout.preferredWidth: 22 }
     Text { text: "Чекаю, поки на сторінці камери буде збережено пароль…"; color: theme.textDim; font.pixelSize: 13 }
    }
   }
  }

  // A camera set up with a password the station does not know (owner, 2026-12-07): the person types it (only to log
  // in: «Підготовка» then puts the station's / owner's password on it); «Не знаю пароль» = reset or the adapter.
  ColumnLayout {
   objectName: "cameraAddLogin"
   visible: root.phase === "reset" && root.known && cameraAdd.asksLogin
   Layout.fillWidth: true
   spacing: 8
   RowLayout {
    Layout.fillWidth: true
    spacing: 6
    TextField {
     id: loginField; objectName: "cameraAddLoginField"
     property bool show: false
     echoMode: show ? TextInput.Normal : TextInput.Password
     placeholderText: "Пароль камери"; maximumLength: 128
     enabled: !(root.known && cameraAdd.loggingIn)
     Layout.fillWidth: true
     onAccepted: cameraAdd.login(text)
     onVisibleChanged: if (visible) forceActiveFocus()
    }
    Button {
     Layout.preferredWidth: 40; Layout.preferredHeight: 40
     Accessible.name: loginField.show ? "Сховати пароль" : "Показати пароль"
     ToolTip.visible: hovered; ToolTip.text: Accessible.name
     onClicked: loginField.show = !loginField.show
     contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 20; height: 20; kind: loginField.show ? "eye-off" : "eye"; color: theme.text } }
    }
    PrimaryButton {
     objectName: "cameraAddLoginGo"; big: false
     text: root.known && cameraAdd.loggingIn ? "Входжу…" : "Увійти"
     enabled: !(root.known && cameraAdd.loggingIn)
     onClicked: cameraAdd.login(loginField.text)
    }
   }
   Text {
    objectName: "cameraAddLoginError"
    visible: text !== ""
    text: root.known ? cameraAdd.loginError : ""
    color: theme.bad; font.pixelSize: 13
   }
   Button { objectName: "cameraAddKnowsNot"; flat: true; text: "Не знаю пароль"; onClicked: { loginField.text = ""; cameraAdd.knowsNot() } }
  }
  RowLayout {
   objectName: "cameraAddReset"
   visible: root.phase === "reset" && root.known && !cameraAdd.asksLogin
   spacing: 12
   PrimaryButton { objectName: "cameraAddResetPage"; big: false; text: "Відкрити сторінку камери"; onClicked: cameraAdd.openPage() }
   Button { objectName: "cameraAddResetAdapter"; flat: true; text: "Прошити через адаптер"; onClicked: cameraAdd.adapter() }
   Button { objectName: "cameraAddBackToLogin"; flat: true; text: "Ввести пароль"; onClicked: cameraAdd.backToLogin() }
  }

  // The ONE action of a failure.
  PrimaryButton {
   objectName: "cameraAddAction"
   visible: root.phase === "failed" && root.known && cameraAdd.actionText !== ""
   big: false
   text: root.known ? cameraAdd.actionText : ""
   onClicked: cameraAdd.act()
  }

  // No network flash possible: the adapter / programmer steps, here in the same window.
  Loader {
   visible: root.adapter
   active: root.adapter
   Layout.fillWidth: true
   Layout.fillHeight: true
   sourceComponent: Component {
    CameraFlashPanel {
     onCloseRequested: cameraAdd.close()
    }
   }
  }
  Item { Layout.fillHeight: !root.adapter }
 }
}
