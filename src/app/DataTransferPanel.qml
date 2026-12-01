import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

// «Перенесення даних»: the station's name, what it keeps, one file to save or restore everything
// (encrypted with the account's key: no separate password), and the automatic copies.
Item {
 id: root
 objectName: "dataTransferPanel"
 Theme { id: theme }
 signal closeRequested()
 property string nameMessage: ""
 function clearSensitiveFields() { otherPassword.text = ""; dataTransfer.cancel() }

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

   // The station's name, seen by the group.
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    Text { text: "Станція"; color: theme.textDim; font.pixelSize: 14 }
    TextField { id: stationField; objectName: "stationName"; text: account.stationName; placeholderText: "Наприклад, Станція 1"; maximumLength: 40; Layout.fillWidth: true; Layout.preferredHeight: theme.target }
    Button {
     objectName: "stationNameSave"
     visible: stationField.text !== account.stationName
     text: "Зберегти"
     Layout.preferredHeight: theme.target
     onClicked: root.nameMessage = account.saveStationName(stationField.text) ? "" : "Не вдалося зберегти."
    }
   }
   Text { text: root.nameMessage || "Назву станції бачать пілоти вашої групи."; color: root.nameMessage ? theme.bad : theme.textFaint; font.pixelSize: 12 }

   // What is on this station: all of it goes into the file.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: what.implicitHeight + 28
    radius: 10; color: theme.surface2; border.color: theme.line
    ColumnLayout {
     id: what
     anchors.fill: parent; anchors.margins: 14
     spacing: 10
     Text { text: "Що є на цій станції — усе піде у файл"; color: theme.text; font.pixelSize: 15; font.bold: true }
     Flow {
      Layout.fillWidth: true
      spacing: 8
      Repeater {
       model: dataTransfer.summary
       delegate: Rectangle {
        required property string modelData
        radius: 14; color: theme.surface; border.color: theme.line
        implicitWidth: chip.implicitWidth + 22; implicitHeight: chip.implicitHeight + 10
        Text { id: chip; anchors.centerIn: parent; text: "✓ " + parent.modelData; color: theme.text; font.pixelSize: 13 }
       }
      }
     }
     Text { text: "Паролі камер і ключі у файл не потрапляють. Відео польотів і чорні скриньки переносіть папкою."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
   }

   // Save and restore.
   RowLayout {
    Layout.fillWidth: true
    spacing: 12
    Button {
     objectName: "transferSave"
     text: "Зберегти у файл"; font.bold: true
     Layout.preferredHeight: theme.target
     onClicked: dataTransfer.save()
     background: Rectangle { radius: theme.radius; color: parent.hovered ? theme.accentHover : theme.accent }
     contentItem: Text { text: parent.text; font: parent.font; color: theme.onAccent; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 10; rightPadding: 10 }
    }
    Button { objectName: "transferRestore"; text: "Відновити з файлу"; Layout.preferredHeight: theme.target; onClicked: openDialog.open() }
    Item { Layout.fillWidth: true }
   }
   Text { text: "Куди: " + dataTransfer.suggestedFolder + " — флешку станція знайде сама. Файл шифрується паролем вашого акаунта."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    visible: dataTransfer.message !== ""
    Layout.fillWidth: true
    Text { objectName: "transferMessage"; text: dataTransfer.message; color: dataTransfer.ok ? theme.ok : theme.bad; font.pixelSize: 13; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
    Button { visible: dataTransfer.ok && dataTransfer.savedFolder !== ""; text: "Відкрити папку"; flat: true; onClicked: dataTransfer.openFolder() }
   }

   // A copy of another account: its own password opens it.
   Rectangle {
    visible: dataTransfer.lockedEmail !== ""
    Layout.fillWidth: true
    implicitHeight: locked.implicitHeight + 28
    radius: 10; color: theme.surface2; border.color: theme.warn
    ColumnLayout {
     id: locked
     anchors.fill: parent; anchors.margins: 14
     spacing: 8
     Text { text: "Це копія іншого акаунта (" + dataTransfer.lockedEmail + "). Введіть його пароль."; color: theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      Layout.fillWidth: true
      TextField { id: otherPassword; objectName: "transferPassword"; echoMode: TextInput.Password; placeholderText: "Пароль того акаунта"; Layout.fillWidth: true; Layout.preferredHeight: theme.target; inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText; onAccepted: openLocked.clicked() }
      Button { id: openLocked; text: "Відкрити"; Layout.preferredHeight: theme.target; onClicked: { dataTransfer.unlock(otherPassword.text); otherPassword.text = "" } }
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
     Text { text: (dataTransfer.plan.items || []).join(" · "); color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Text { text: "Поточні дані буде замінено, і станція перезапуститься. Теперішній стан станція збереже сама — 7 днів його можна повернути."; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     RowLayout {
      Layout.fillWidth: true
      Item { Layout.fillWidth: true }
      Button { text: "Скасувати"; flat: true; onClicked: dataTransfer.cancel() }
      Button { objectName: "transferConfirm"; text: "Відновити"; enabled: !account.inFlight; Layout.preferredHeight: theme.target; onClicked: dataTransfer.restore() }
     }
    }
   }

   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line }
   // Automatic copies: made by themselves (daily, before an update or a restore), the last 7 kept.
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    Text {
     text: dataTransfer.lastAuto.when ? "Автоматична копія: " + dataTransfer.lastAuto.when + " ✓" : "Автоматична копія з’явиться сама протягом дня."
     color: dataTransfer.lastAuto.when ? theme.text : theme.textDim; font.pixelSize: 14; Layout.fillWidth: true
    }
    Button { visible: dataTransfer.undoAvailable; objectName: "transferUndo"; text: "Повернути як було"; flat: true; onClicked: dataTransfer.chooseUndo() }
    Button { visible: !!dataTransfer.lastAuto.when; objectName: "transferAuto"; text: "Відновити"; flat: true; onClicked: dataTransfer.chooseLastAuto() }
   }
   Text { text: "Станція робить її сама щодня, перед оновленням і перед відновленням; зберігаються останні 7."; color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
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
