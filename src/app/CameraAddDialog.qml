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
 // The licence line under the one question (licences.py): {text, blocked}; re-read when the balance changes.
 readonly property var licence: phase === "confirm" && known && typeof licences !== "undefined" && licences !== null
   ? (licences.balance, licences.on, licences.signedIn, licences.questionFor(cameraAdd.deviceId, cameraAdd.updating)) : ({text: "", blocked: false})
 // The one question («Камеру буде прошито з нуля…»), the login being checked or asked, or the adapter flashing: only the
 // explicit buttons (owner 2.1.14). Flashing over the network goes on by itself: the window may close then.
 readonly property bool closeBlocked: phase === "confirm" || phase === "claim" || phase === "reset" || (adapter && typeof cameraFlash !== "undefined" && cameraFlash !== null && cameraFlash.busy)
 // The window is only as tall as what it shows (no empty half): Main.qml sizes the popup by it.
 readonly property real contentHeight: mainColumn.implicitHeight

 function icon(state) { return ({ok: "✓", skip: "—", work: "●", ask: "?", fail: "✗", wait: "○"})[state] || "○" }
 function tone(state) { return state === "ok" ? theme.ok : (state === "fail" ? theme.bad : (state === "work" || state === "ask" ? theme.accent : (state === "skip" ? theme.textDim : theme.textFaint))) }

 ColumnLayout {
  id: mainColumn
  anchors.fill: parent
  spacing: 14

  RowLayout {
   Layout.fillWidth: true
   ColumnLayout {
    spacing: 2
    PlainText { text: root.known && cameraAdd.updating ? "Оновлення прошивки камери" : "Додавання камери"; color: theme.text; font.pixelSize: theme.title; font.bold: true }
    PlainText { text: root.known ? cameraAdd.name + (cameraAdd.host ? " · " + cameraAdd.host : "") : ""; color: theme.textDim; font.pixelSize: 13 }
   }
   Item { Layout.fillWidth: true }
   Button {
    objectName: "cameraAddDone"
    visible: root.phase === "done"
    flat: true
    text: "Готово"
    onClicked: cameraAdd.close()
    HoverHint { text: "Закрити вікно." }
   }
   CloseButton {
    objectName: "cameraAddClose"
    visible: root.phase !== "done"
    onClicked: cameraAdd.close()
    HoverHint { text: root.phase === "flash" || root.phase === "reboot" || root.phase === "prepare" || root.phase === "video" ? "Сховати вікно. Станція продовжить сама; камера з’явиться на головному екрані, коли буде готова." : "Закрити вікно." }
   }
  }

  // The steps in plain Ukrainian, each with its state (owner, 2026-12-10, option «А»): ✓ done with the time it took,
  // ● the current one with its bar and the time left (the station's own estimate, update_timing), ○ still to come.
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
     delegate: Column {
      objectName: "cameraAddStep"
      required property var modelData
      width: stepsColumn.width
      spacing: 6
      Row {
       spacing: 12
       PlainText { width: 22; horizontalAlignment: Text.AlignHCenter; text: root.icon(modelData.state); color: root.tone(modelData.state); font.pixelSize: 17; font.bold: true }
       PlainText {
        width: stepsColumn.width - 34
        wrapMode: Text.WordWrap
        text: modelData.title + (modelData.state === "skip" && modelData.note ? " — " + modelData.note : "")
        color: modelData.state === "wait" ? theme.textFaint : theme.text
        font.pixelSize: 15; font.bold: modelData.state === "work" || modelData.state === "ask" || modelData.state === "fail"
       }
      }
      // The running step: its bar and the time left («ще трохи…» past the usual time; never full before it ends).
      RowLayout {
       objectName: "cameraAddProgress"
       visible: modelData.bar >= 0
       x: 34; width: stepsColumn.width - 34
       spacing: 12
       Item {
        Layout.fillWidth: true
        implicitHeight: 8
        Rectangle { anchors.fill: parent; radius: 4; color: theme.line }
        Rectangle {
         width: parent.width * Math.max(0, Math.min(1, modelData.bar)); height: parent.height; radius: 4
         color: theme.accent
         Behavior on width { NumberAnimation { duration: 900 } }
        }
       }
       PlainText { objectName: "cameraAddLeft"; text: modelData.left; color: theme.text; font.pixelSize: 14; font.bold: true }
      }
      // What the camera does inside the step, in Ukrainian («Стираю місце під прошивку»).
      PlainText {
       visible: text !== ""
       x: 34; width: stepsColumn.width - 34
       text: modelData.sub
       color: theme.textDim; font.pixelSize: 13
       wrapMode: Text.WordWrap
      }
     }
    }
   }
  }

  // Never switch the camera off while it writes and boots; the window may be closed, the station finishes by itself.
  Column {
   objectName: "cameraAddPower"
   visible: !root.adapter && root.known && cameraAdd.powerWarning
   Layout.fillWidth: true
   spacing: 4
   PlainText { text: root.known ? cameraAdd.powerText : ""; color: theme.warn; font.pixelSize: 15; font.bold: true }
   PlainText {
    objectName: "cameraAddCloseNote"
    visible: text !== ""
    width: parent.width
    text: root.known ? cameraAdd.closeNote : ""
    color: theme.textDim; font.pixelSize: 13
    wrapMode: Text.WordWrap
   }
  }

  // What happens now when it is more than a step (why it stopped, the camera late or looked for elsewhere).
  PlainText {
   objectName: "cameraAddText"
   visible: !root.adapter && text !== ""
   Layout.fillWidth: true
   text: root.known ? cameraAdd.text : ""
   color: root.phase === "failed" ? theme.bad : (root.phase === "done" ? theme.ok : theme.text)
   font.pixelSize: 15; font.bold: root.phase === "failed" || root.phase === "done"
   wrapMode: Text.WordWrap
  }
  PlainText {
   objectName: "cameraAddDetail"
   visible: !root.adapter && text !== ""
   Layout.fillWidth: true
   text: root.known ? cameraAdd.detail : ""
   color: theme.textDim
   font.pixelSize: 13
   wrapMode: Text.WordWrap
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
    PlainText { Layout.fillWidth: true; text: root.known ? cameraAdd.question : ""; color: theme.text; font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap }
    // Firmware licences (licences.py): «Прошивка використає 1 ліцензію (залишиться N−1)», or why a new camera cannot
    // be flashed now. An update asks nothing.
    PlainText {
     objectName: "cameraAddLicence"
     visible: text !== ""
     Layout.fillWidth: true
     text: root.licence.text || ""
     color: root.licence.blocked ? theme.bad : theme.text
     font.pixelSize: 14; wrapMode: Text.WordWrap
    }
    // Uhiles is the only firmware the station puts on a camera (owner, 2026-12-08): one question, one button.
    RowLayout {
     spacing: 12
     PrimaryButton {
      objectName: "cameraAddConfirm"
      big: false
      text: root.known && cameraAdd.updating ? "Оновити" : "Так, прошити"
      enabled: !root.licence.blocked
      onClicked: cameraAdd.confirm()
      HoverHint { text: root.known && cameraAdd.updating ? "Станція запише нову версію Uhiles по мережі, а потім сама підготує камеру. Лише на землі." : "Uhiles — прошивка станції. Пароля немає: станція входить ключем, записаним під час прошивки." }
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
    PlainText { text: "Пароль станції для цієї камери"; color: theme.textDim; font.pixelSize: 13 }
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
     PlainText { text: root.known ? cameraAdd.pageHost : ""; color: theme.textDim; font.pixelSize: 13 }
    }
    RowLayout {
     spacing: 8
     BusyIndicator { running: root.phase === "claim"; Layout.preferredHeight: 22; Layout.preferredWidth: 22 }
     PlainText { text: "Чекаю, поки на сторінці камери буде збережено пароль…"; color: theme.textDim; font.pixelSize: 13 }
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
   PlainText {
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

  // The ONE action of a failure; when the copy of the old flash failed (nothing written) also «Прошити без копії».
  RowLayout {
   visible: root.phase === "failed" && root.known && cameraAdd.actionText !== ""
   spacing: 12
   PrimaryButton {
    objectName: "cameraAddAction"
    big: false
    text: root.known ? cameraAdd.actionText : ""
    onClicked: cameraAdd.act()
   }
   Button {
    objectName: "cameraAddNoBackup"
    visible: root.known && cameraAdd.backupFailed
    flat: true
    text: "Прошити без копії"
    onClicked: cameraAdd.flashWithoutBackup()
    HoverHint { text: "Стара прошивка камери зітреться без копії на ПК: повернути її вже не вийде." }
   }
   Button { objectName: "cameraAddCancel"; visible: root.known && cameraAdd.backupFailed; flat: true; text: "Скасувати"; onClicked: cameraAdd.close() }
  }

  // Where the copy of the old flash was saved (before «Прошивка з нуля»).
  RowLayout {
   objectName: "cameraAddBackup"
   visible: !root.adapter && root.known && cameraAdd.backupFolder !== ""
   Layout.fillWidth: true
   spacing: 8
   PlainText {
    objectName: "cameraAddBackupText"
    Layout.fillWidth: true
    text: root.known ? cameraAdd.backupText : ""
    color: theme.textDim; font.pixelSize: 13
    wrapMode: Text.WrapAnywhere
   }
   Button { objectName: "cameraAddOpenBackup"; flat: true; text: "Відкрити папку"; onClicked: cameraAdd.openBackup() }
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
