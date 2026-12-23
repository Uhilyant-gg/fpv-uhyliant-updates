import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

// «Перенесення даних»: move the station to another PC in two steps — save to a file here, open
// the file there. Everything else (what goes in, the account's lock, the daily copies) is done by
// the station itself and stays out of sight.
Item {
 id: root
 objectName: "dataTransferPanel"
 Theme { id: theme }
 signal closeRequested()
 // Inside «Налаштування станції» the hub has the one «Закрити» (it calls closePanel()).
 property bool inHub: false
 function closePanel() { clearSensitiveFields(); closeRequested() }
 // Closed by a click outside or Esc (CenterPopup.saveEdits): the passwords are cleared, never kept.
 function saveBeforeClose() { clearSensitiveFields(); return true }
 function clearSensitiveFields() { oldPassword.text = ""; lockPassword.text = ""; accountPassword.text = ""; dataTransfer.cancel() }
 function capital(t) { return t ? t.charAt(0).toUpperCase() + t.slice(1) : "" }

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
   spacing: 10
   WindowHeader { icon: "device-floppy"; title: "Перенесення даних"; closable: false }
   PlainText { text: "Щоб перенести станцію на інший комп’ютер: тут натисніть «Зберегти у файл», там — «Перенести з файлу»."; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }

   // 1. Save.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: saveBox.implicitHeight + 20
    radius: 10; color: theme.winTile
    ColumnLayout {
     id: saveBox
     anchors.fill: parent; anchors.margins: 10
     spacing: 8
     PlainText { text: "Зберегти у файл"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
     PlainText { objectName: "transferOverview"; text: root.capital(dataTransfer.overview) + ". На флешку, якщо вона вставлена."; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      visible: dataTransfer.needsPassword
      Layout.fillWidth: true
      PlainText { text: "Введіть пароль свого акаунта (один раз на цьому комп’ютері):"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      TextField { id: accountPassword; objectName: "transferAccountPassword"; echoMode: TextInput.Password; placeholderText: "Пароль акаунта"; Layout.preferredWidth: 220; Layout.preferredHeight: 34; font.family: theme.font; font.pixelSize: 14; color: theme.winText; placeholderTextColor: theme.winMuted; selectionColor: theme.winAccentFill; leftPadding: 10; rightPadding: 10; topPadding: 0; bottomPadding: 0; background: Rectangle { radius: 8; color: "transparent"; border.width: 1; border.color: parent.activeFocus ? theme.winAccentFill : theme.winBorderStrong } inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: saveLocked.clicked() }
      WindowButton { id: saveLocked; text: "Зберегти"; primary: true; Layout.preferredHeight: 34; onClicked: { dataTransfer.saveWithPassword(accountPassword.text); accountPassword.text = "" } }
     }
     RowLayout {
      Layout.fillWidth: true
      WindowButton { objectName: "transferSave"; text: "Зберегти у файл"; primary: true; visible: !dataTransfer.needsPassword; onClicked: dataTransfer.save() }
      PlainText { visible: dataTransfer.message !== "" && !dataTransfer.plan.title; objectName: "transferMessage"; text: dataTransfer.message; color: dataTransfer.ok ? theme.winOkText : theme.winBadText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
      Item { visible: dataTransfer.message === "" || !!dataTransfer.plan.title; Layout.fillWidth: true }
      WindowButton { visible: dataTransfer.ok && dataTransfer.savedFolder !== ""; text: "Відкрити папку"; onClicked: dataTransfer.openFolder() }
     }
    }
   }

   // 2. Move from a file.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: loadBox.implicitHeight + 20
    radius: 10; color: theme.winTile; border.width: 1; border.color: dataTransfer.plan.title ? theme.winAccentBorder : "transparent"
    ColumnLayout {
     id: loadBox
     anchors.fill: parent; anchors.margins: 10
     spacing: 8
     PlainText { text: "Перенести з файлу"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
     PlainText { visible: !dataTransfer.plan.title && !dataTransfer.locked; text: "Виберіть файл, збережений на іншому комп’ютері."; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     WindowButton { objectName: "transferRestore"; visible: !dataTransfer.plan.title && !dataTransfer.locked; text: "Вибрати файл"; primary: true; Layout.alignment: Qt.AlignLeft; onClicked: openDialog.open() }

     // An older copy made with its own password.
     PlainText { visible: dataTransfer.locked; text: "Цей файл захищено паролем. Введіть його."; color: theme.winText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      visible: dataTransfer.locked
      Layout.fillWidth: true
      TextField { id: oldPassword; echoMode: TextInput.Password; placeholderText: "Пароль"; Layout.fillWidth: true; Layout.preferredHeight: 34; font.family: theme.font; font.pixelSize: 14; color: theme.winText; placeholderTextColor: theme.winMuted; selectionColor: theme.winAccentFill; leftPadding: 10; rightPadding: 10; topPadding: 0; bottomPadding: 0; background: Rectangle { radius: 8; color: "transparent"; border.width: 1; border.color: parent.activeFocus ? theme.winAccentFill : theme.winBorderStrong } inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: openOld.clicked() }
      WindowButton { id: openOld; text: "Відкрити"; primary: true; Layout.preferredHeight: 34; onClicked: { dataTransfer.unlock(oldPassword.text); oldPassword.text = "" } }
      WindowButton { text: "Скасувати"; onClicked: dataTransfer.cancel() }
     }

     // What the file holds, before anything changes.
     PlainText { visible: !!dataTransfer.plan.title; text: "У файлі: " + (dataTransfer.plan.text || "") + "."; color: theme.winText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     PlainText { visible: !!dataTransfer.plan.title; text: dataTransfer.plan.title || ""; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     // Another account's file: its password brings the devices and groups too.
     PlainText { visible: dataTransfer.plan.lock === "closed"; text: "Пристрої й групи з цього файлу відкриваються паролем акаунта " + (dataTransfer.plan.email || "") + ". Без пароля перенесуться лише налаштування."; color: theme.winText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      visible: dataTransfer.plan.lock === "closed"
      Layout.fillWidth: true
      TextField { id: lockPassword; objectName: "transferPassword"; echoMode: TextInput.Password; placeholderText: "Пароль того акаунта"; Layout.fillWidth: true; Layout.preferredHeight: 34; font.family: theme.font; font.pixelSize: 14; color: theme.winText; placeholderTextColor: theme.winMuted; selectionColor: theme.winAccentFill; leftPadding: 10; rightPadding: 10; topPadding: 0; bottomPadding: 0; background: Rectangle { radius: 8; color: "transparent"; border.width: 1; border.color: parent.activeFocus ? theme.winAccentFill : theme.winBorderStrong } inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: openLock.clicked() }
      WindowButton { id: openLock; text: "Відкрити"; primary: true; Layout.preferredHeight: 34; onClicked: { dataTransfer.unlock(lockPassword.text); lockPassword.text = "" } }
     }
     PlainText { visible: !!dataTransfer.plan.title; text: "Поточні дані буде замінено, і станція перезапуститься."; color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     PlainText { visible: dataTransfer.message !== "" && (!!dataTransfer.plan.title || dataTransfer.locked); text: dataTransfer.message; color: dataTransfer.ok ? theme.winOkText : theme.winBadText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      visible: !!dataTransfer.plan.title
      Layout.fillWidth: true
      Item { Layout.fillWidth: true }
      WindowButton { text: "Скасувати"; onClicked: dataTransfer.cancel() }
      WindowButton { objectName: "transferConfirm"; primary: true; text: dataTransfer.plan.lock === "closed" ? "Перенести лише налаштування" : "Перенести"; enabled: !account.inFlight; onClicked: dataTransfer.restore() }
     }
    }
   }

   // Safety net: made by the station itself, shown in one line.
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    PlainText {
     text: dataTransfer.undoAvailable ? "Щось пішло не так після перенесення?" : (dataTransfer.lastAuto.when ? "Станція сама робить копію щодня. Остання: " + dataTransfer.lastAuto.when + "." : "Станція сама робить копію щодня.")
     color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    WindowButton { visible: dataTransfer.undoAvailable; objectName: "transferUndo"; text: "Повернути як було"; onClicked: dataTransfer.chooseUndo() }
    WindowButton { visible: !dataTransfer.undoAvailable && !!dataTransfer.lastAuto.when; objectName: "transferAuto"; text: "Повернути цю копію"; onClicked: dataTransfer.chooseLastAuto() }
   }
   RowLayout {
    Layout.fillWidth: true
    Item { Layout.fillWidth: true }
    WindowButton { visible: !root.inHub; text: "Закрити"; onClicked: root.closePanel() }
   }
  }
 }

 FileDialog {
  id: openDialog
  title: "Вибрати файл копії"
  fileMode: FileDialog.OpenFile
  currentFolder: dataTransfer.suggestedFolderUrl
  nameFilters: ["Копія FPV Uhyliant (*.fub)"]
  onAccepted: dataTransfer.chooseFile(selectedFile.toString())
 }
}
