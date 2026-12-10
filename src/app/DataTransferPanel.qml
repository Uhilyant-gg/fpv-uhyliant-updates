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
   spacing: 14
   Text { text: "Перенесення даних"; color: theme.text; font.pixelSize: theme.title; font.bold: true }
   Text { text: "Щоб перенести станцію на інший комп’ютер: тут натисніть «Зберегти у файл», там — «Перенести з файлу»."; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }

   // 1. Save.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: saveBox.implicitHeight + 32
    radius: 12; color: theme.surface2; border.color: theme.line
    ColumnLayout {
     id: saveBox
     anchors.fill: parent; anchors.margins: 16
     spacing: 10
     Text { text: "Зберегти у файл"; color: theme.text; font.pixelSize: 17; font.bold: true }
     Text { objectName: "transferOverview"; text: root.capital(dataTransfer.overview) + ". На флешку, якщо вона вставлена."; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      visible: dataTransfer.needsPassword
      Layout.fillWidth: true
      Text { text: "Введіть пароль свого акаунта (один раз на цьому комп’ютері):"; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      TextField { id: accountPassword; objectName: "transferAccountPassword"; echoMode: TextInput.Password; placeholderText: "Пароль акаунта"; Layout.preferredWidth: 220; Layout.preferredHeight: theme.target; inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: saveLocked.clicked() }
      Button { id: saveLocked; text: "Зберегти"; Layout.preferredHeight: theme.target; onClicked: { dataTransfer.saveWithPassword(accountPassword.text); accountPassword.text = "" } }
     }
     RowLayout {
      Layout.fillWidth: true
      PrimaryButton { objectName: "transferSave"; big: false; text: "Зберегти у файл"; visible: !dataTransfer.needsPassword; onClicked: dataTransfer.save() }
      Text { visible: dataTransfer.message !== "" && !dataTransfer.plan.title; objectName: "transferMessage"; text: dataTransfer.message; color: dataTransfer.ok ? theme.ok : theme.bad; font.pixelSize: 13; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
      Item { visible: dataTransfer.message === "" || !!dataTransfer.plan.title; Layout.fillWidth: true }
      Button { visible: dataTransfer.ok && dataTransfer.savedFolder !== ""; text: "Відкрити папку"; flat: true; onClicked: dataTransfer.openFolder() }
     }
    }
   }

   // 2. Move from a file.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: loadBox.implicitHeight + 32
    radius: 12; color: theme.surface2; border.color: dataTransfer.plan.title ? theme.accent : theme.line
    ColumnLayout {
     id: loadBox
     anchors.fill: parent; anchors.margins: 16
     spacing: 10
     Text { text: "Перенести з файлу"; color: theme.text; font.pixelSize: 17; font.bold: true }
     Text { visible: !dataTransfer.plan.title && !dataTransfer.locked; text: "Виберіть файл, збережений на іншому комп’ютері."; color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Button { objectName: "transferRestore"; visible: !dataTransfer.plan.title && !dataTransfer.locked; text: "Вибрати файл"; Layout.preferredHeight: theme.target; onClicked: openDialog.open() }

     // An older copy made with its own password.
     Text { visible: dataTransfer.locked; text: "Цей файл захищено паролем. Введіть його."; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      visible: dataTransfer.locked
      Layout.fillWidth: true
      TextField { id: oldPassword; echoMode: TextInput.Password; placeholderText: "Пароль"; Layout.fillWidth: true; Layout.preferredHeight: theme.target; inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: openOld.clicked() }
      Button { id: openOld; text: "Відкрити"; Layout.preferredHeight: theme.target; onClicked: { dataTransfer.unlock(oldPassword.text); oldPassword.text = "" } }
      Button { text: "Скасувати"; flat: true; onClicked: dataTransfer.cancel() }
     }

     // What the file holds, before anything changes.
     Text { visible: !!dataTransfer.plan.title; text: "У файлі: " + (dataTransfer.plan.text || "") + "."; color: theme.text; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Text { visible: !!dataTransfer.plan.title; text: dataTransfer.plan.title || ""; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     // Another account's file: its password brings the devices and groups too.
     Text { visible: dataTransfer.plan.lock === "closed"; text: "Пристрої й групи з цього файлу відкриваються паролем акаунта " + (dataTransfer.plan.email || "") + ". Без пароля перенесуться лише налаштування."; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      visible: dataTransfer.plan.lock === "closed"
      Layout.fillWidth: true
      TextField { id: lockPassword; objectName: "transferPassword"; echoMode: TextInput.Password; placeholderText: "Пароль того акаунта"; Layout.fillWidth: true; Layout.preferredHeight: theme.target; inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: openLock.clicked() }
      Button { id: openLock; text: "Відкрити"; Layout.preferredHeight: theme.target; onClicked: { dataTransfer.unlock(lockPassword.text); lockPassword.text = "" } }
     }
     Text { visible: !!dataTransfer.plan.title; text: "Поточні дані буде замінено, і станція перезапуститься."; color: theme.warn; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Text { visible: dataTransfer.message !== "" && (!!dataTransfer.plan.title || dataTransfer.locked); text: dataTransfer.message; color: dataTransfer.ok ? theme.ok : theme.bad; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      visible: !!dataTransfer.plan.title
      Layout.fillWidth: true
      Item { Layout.fillWidth: true }
      Button { text: "Скасувати"; flat: true; onClicked: dataTransfer.cancel() }
      PrimaryButton { objectName: "transferConfirm"; big: false; text: dataTransfer.plan.lock === "closed" ? "Перенести лише налаштування" : "Перенести"; enabled: !account.inFlight; onClicked: dataTransfer.restore() }
     }
    }
   }

   // Safety net: made by the station itself, shown in one line.
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    Text {
     text: dataTransfer.undoAvailable ? "Щось пішло не так після перенесення?" : (dataTransfer.lastAuto.when ? "Станція сама робить копію щодня. Остання: " + dataTransfer.lastAuto.when + "." : "Станція сама робить копію щодня.")
     color: theme.textFaint; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    Button { visible: dataTransfer.undoAvailable; objectName: "transferUndo"; text: "Повернути як було"; flat: true; onClicked: dataTransfer.chooseUndo() }
    Button { visible: !dataTransfer.undoAvailable && !!dataTransfer.lastAuto.when; objectName: "transferAuto"; text: "Повернути цю копію"; flat: true; onClicked: dataTransfer.chooseLastAuto() }
   }
   RowLayout {
    Layout.fillWidth: true
    Item { Layout.fillWidth: true }
    Button { visible: !root.inHub; text: "Закрити"; flat: true; onClicked: root.closePanel() }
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
