import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
// «Оновлення» (owner, 2026-12-04, after the UI audit): one line of state. A new version is looked for and downloaded
// by itself, never in flight (owner 2026-12-10); the only button is «Перезапустити й оновити». The guarded updater
// checks the signature and SHA-256 by itself.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 readonly property string st: updater.updateState
 // Installing: only its own end closes the window (the download goes on by itself, the window may close).
 readonly property bool closeBlocked: st === "installing"
 function stateText() {
  if (st === "download") return "Завантажую версію " + updater.availableVersion + ": " + updater.progress + "%"
  if (st === "installing") return "Встановлюю…"
  if (updater.busy) return "Перевіряю…"
  if (st === "ready") return "Версію " + updater.availableVersion + " завантажено й перевірено. Перезапустіть станцію, щоб оновитися."
  if (st === "available") return "Вийшла версія " + updater.availableVersion + ": завантажу сам, щойно закінчиться політ."
  if (st === "current" && updater.skippedVersion) return "Версія " + updater.skippedVersion + " не запустилася на цьому комп’ютері, станція повернула попередню. Чекаю на наступну версію."
  if (st === "current") return "У вас найновіша версія."
  if (st === "error" || st === "blocked") return updater.updateStatus
  return "Ще не перевірено."
 }
 ColumnLayout {
  anchors.fill: parent
  spacing: 12
  RowLayout {
   Layout.fillWidth: true
   ColumnLayout {
    PlainText { text: "Оновлення"; color: fg; font.pixelSize: 22; font.bold: true }
    PlainText { text: "Зараз встановлено: " + updater.currentVersion; color: sub }
   }
   Item { Layout.fillWidth: true }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  PlainText {
   objectName: "updateState"
   text: root.stateText()
   color: st === "error" || st === "blocked" ? theme.bad : (st === "ready" || st === "available" ? theme.ok : fg)
   font.pixelSize: 15; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  ProgressBar { Layout.fillWidth: true; from: 0; to: 100; value: updater.progress; indeterminate: updater.progress <= 0; visible: updater.busy }
  Button {
   objectName: "updateAction"
   highlighted: true
   visible: st === "ready" && updater.installReady
   enabled: !updater.busy
   text: "⟳ Перезапустити й оновити"
   onClicked: updater.install()
   HoverHint { text: "Станція сама перевіряє підпис оновлення й цілісність файлу; встановлює лише перевірену версію, новішу за поточну." }
  }
  WinCheckBox {
   objectName: "testChannel"
   text: "Отримувати тестові версії"
   checked: updater.testChannel
   enabled: !updater.busy
   onToggled: updater.setTestChannel(checked)
   hint: "Вимкнено: станція бере лише перевірені (стабільні) версії. Увімкнено: також нові версії, які ще перевіряються."
  }
  PlainText { visible: updater.releaseNotes.length > 0; text: "Що нового:"; color: sub; font.bold: true }
  ListView {
   Layout.fillWidth: true; Layout.fillHeight: true; model: updater.releaseNotes; clip: true
   delegate: PlainText { required property string modelData; width: ListView.view.width; text: "• " + modelData; color: fg; wrapMode: Text.WordWrap }
  }
 }
}
