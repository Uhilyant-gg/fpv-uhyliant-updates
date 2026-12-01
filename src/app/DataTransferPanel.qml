import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

// «Перенесення даних»: what goes into the file (settings open, 🔒 devices and servers with the
// account's password), save and restore, and the automatic copies.
Item {
 id: root
 objectName: "dataTransferPanel"
 Theme { id: theme }
 signal closeRequested()
 component Chips: Flow {
  id: chips
  property var items: []
  property Theme look: Theme {}
  Layout.fillWidth: true
  spacing: 8
  Repeater {
   model: chips.items
   delegate: Rectangle {
    required property string modelData
    radius: 14; color: chips.look.surface; border.color: chips.look.line
    implicitWidth: chip.implicitWidth + 22; implicitHeight: chip.implicitHeight + 10
    Text { id: chip; anchors.centerIn: parent; text: parent.modelData; color: chips.look.text; font.pixelSize: 13 }
   }
  }
 }
 function clearSensitiveFields() { oldPassword.text = ""; lockPassword.text = ""; accountPassword.text = ""; dataTransfer.cancel() }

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
   spacing: 14
   Text { text: "Перенесення даних"; color: theme.text; font.pixelSize: 21; font.bold: true }

   // What is on this station: all of it goes into the file, in two parts.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: what.implicitHeight + 28
    radius: 10; color: theme.surface2; border.color: theme.line
    ColumnLayout {
     id: what
     anchors.fill: parent; anchors.margins: 14
     spacing: 10
     Text { text: "Піде у файл"; color: theme.text; font.pixelSize: 15; font.bold: true }
     Chips { objectName: "transferChips"; items: dataTransfer.summary.concat(dataTransfer.lockedSummary) }
     Text { text: "🔒 — відкривається лише паролем вашого акаунта. Не переносяться: паролі пристроїв, власний сервер групи, відео польотів."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
   }

   // Save and restore.
   RowLayout {
    Layout.fillWidth: true
    spacing: 12
    PrimaryButton { objectName: "transferSave"; big: false; text: "Зберегти у файл"; onClicked: dataTransfer.save() }
    Button { objectName: "transferRestore"; text: "Відновити з файлу"; Layout.preferredHeight: theme.target; onClicked: openDialog.open() }
    Item { Layout.fillWidth: true }
   }
   Text { text: "Куди: " + dataTransfer.suggestedFolder; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   // Once on this PC: the account's password locks the 🔒 part.
   RowLayout {
    visible: dataTransfer.needsPassword
    Layout.fillWidth: true
    Text { text: "Пароль акаунта для 🔒 (один раз на цьому ПК):"; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    TextField { id: accountPassword; objectName: "transferAccountPassword"; echoMode: TextInput.Password; placeholderText: "Пароль акаунта"; Layout.preferredWidth: 220; Layout.preferredHeight: theme.target; inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: saveLocked.clicked() }
    Button { id: saveLocked; text: "Зберегти"; Layout.preferredHeight: theme.target; onClicked: { dataTransfer.saveWithPassword(accountPassword.text); accountPassword.text = "" } }
   }
   RowLayout {
    visible: dataTransfer.message !== ""
    Layout.fillWidth: true
    Text { objectName: "transferMessage"; text: dataTransfer.message; color: dataTransfer.ok ? theme.ok : theme.bad; font.pixelSize: 13; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
    Button { visible: dataTransfer.ok && dataTransfer.savedFolder !== ""; text: "Відкрити папку"; flat: true; onClicked: dataTransfer.openFolder() }
   }

   // An older copy made with its own password (one locked part).
   Rectangle {
    visible: dataTransfer.locked
    Layout.fillWidth: true
    implicitHeight: oldLocked.implicitHeight + 28
    radius: 10; color: theme.surface2; border.color: theme.warn
    ColumnLayout {
     id: oldLocked
     anchors.fill: parent; anchors.margins: 14
     spacing: 8
     Text { text: dataTransfer.lockedEmail !== "" ? "Цю копію зроблено акаунтом " + dataTransfer.lockedEmail + " або до зміни пароля. Введіть пароль, з яким її збережено." : "Це старіша копія з окремим паролем. Введіть пароль цієї копії."; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      Layout.fillWidth: true
      TextField { id: oldPassword; echoMode: TextInput.Password; placeholderText: "Пароль копії"; Layout.fillWidth: true; Layout.preferredHeight: theme.target; inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: openOld.clicked() }
      Button { id: openOld; text: "Відкрити"; Layout.preferredHeight: theme.target; onClicked: { dataTransfer.unlock(oldPassword.text); oldPassword.text = "" } }
      Button { text: "Скасувати"; flat: true; onClicked: dataTransfer.cancel() }
     }
    }
   }

   // What a copy holds, before anything changes.
   Rectangle {
    visible: !!dataTransfer.plan.title
    Layout.fillWidth: true
    implicitHeight: plan.implicitHeight + 28
    radius: 10; color: theme.surface2; border.color: theme.accent
    ColumnLayout {
     id: plan
     anchors.fill: parent; anchors.margins: 14
     spacing: 8
     Text { text: dataTransfer.plan.title || ""; color: theme.text; font.pixelSize: 15; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Text { text: "Відновиться: " + (dataTransfer.plan.items || []).concat(dataTransfer.plan.lockedItems || []).join(" · "); color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     // The 🔒 part of another account: its password opens it, or only the settings are restored.
     RowLayout {
      visible: dataTransfer.plan.lock === "closed"
      Layout.fillWidth: true
      Text { text: "🔒 Пристрої й сервери — пароль акаунта " + (dataTransfer.plan.email || "") + ":"; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      TextField { id: lockPassword; objectName: "transferPassword"; echoMode: TextInput.Password; placeholderText: "Пароль акаунта"; Layout.preferredWidth: 200; Layout.preferredHeight: theme.target; inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: openLock.clicked() }
      Button { id: openLock; text: "Відкрити"; Layout.preferredHeight: theme.target; onClicked: { dataTransfer.unlock(lockPassword.text); lockPassword.text = "" } }
     }
     Text { text: "Поточні дані буде замінено, станція перезапуститься. Повернути як було можна протягом 7 днів."; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      Layout.fillWidth: true
      Item { Layout.fillWidth: true }
      Button { text: "Скасувати"; flat: true; onClicked: dataTransfer.cancel() }
      Button { objectName: "transferConfirm"; text: dataTransfer.plan.lock === "closed" ? "Відновити лише налаштування" : "Відновити"; enabled: !account.inFlight; Layout.preferredHeight: theme.target; onClicked: dataTransfer.restore() }
     }
    }
   }

   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line }
   // Automatic copies: made by themselves (daily, before an update or a restore), the last 7 kept.
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    Text {
     text: dataTransfer.lastAuto.when ? "Автокопія: " + dataTransfer.lastAuto.when + " ✓" : "Автокопія з’явиться сама протягом дня."
     color: dataTransfer.lastAuto.when ? theme.text : theme.textDim; font.pixelSize: 14; Layout.fillWidth: true
    }
    Button { visible: dataTransfer.undoAvailable; objectName: "transferUndo"; text: "Повернути як було"; flat: true; onClicked: dataTransfer.chooseUndo() }
    Button { visible: !!dataTransfer.lastAuto.when; objectName: "transferAuto"; text: "Відновити"; flat: true; onClicked: dataTransfer.chooseLastAuto() }
   }
   Text { text: "Щодня, перед оновленням і перед відновленням; останні 7."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    Layout.fillWidth: true
    Item { Layout.fillWidth: true }
    Button { text: "Закрити"; flat: true; onClicked: { root.clearSensitiveFields(); root.closeRequested() } }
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
