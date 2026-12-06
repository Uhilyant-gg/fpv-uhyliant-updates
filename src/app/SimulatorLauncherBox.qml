import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Камера-симулятор» (owner, 2026-12-05): the station starts the virtual camera (virtual_camera_launch), the pilot
// adds it the normal way. Only when the station runs from the project folder; purple like the flight screen's
// «Сценарії», so it is never taken for a real camera.
Rectangle {
 id: root
 objectName: "simulatorLauncherBox"
 signal searchRequested()
 signal manualRequested()
 Theme { id: theme }
 readonly property bool known: typeof simulatorLauncher !== "undefined" && simulatorLauncher !== null
 readonly property string phase: known ? simulatorLauncher.state : "unavailable"
 readonly property color violet: "#b28cff"
 Layout.fillWidth: true
 implicitHeight: box.implicitHeight + 24
 radius: theme.radius
 color: theme.dark ? "#1f1533" : "#f1eafe"
 border.color: violet
 border.width: 1

 ColumnLayout {
  id: box
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  anchors.margins: 12
  spacing: 8
  RowLayout {
   Layout.fillWidth: true
   Text { text: "◈"; color: root.violet; font.pixelSize: 18 }
   Text { text: "Камера-симулятор"; color: theme.text; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true }
   StatusChip {
    level: root.phase === "running" ? "ready" : (root.phase === "error" || root.phase === "no_wsl" ? "problem" : (root.known && simulatorLauncher.busy ? "attention" : "unknown"))
    label: ({ running: "Працює", starting: "Вмикається", preparing: "Готую", stopping: "Вимикаю", installing_wsl: "Ставлю WSL", no_wsl: "Немає WSL", restart: "Перезапуск ПК", error: "Помилка" })[root.phase] || "Вимкнена"
   }
  }
  Text {
   text: "Несправжня камера для перевірки станції без дрона (лише на ПК розробника). Станція її запускає, а додаєте ви — як справжню."
   color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Text {
   objectName: "simulatorLine"
   visible: text !== ""
   text: root.known ? simulatorLauncher.line : ""
   color: root.phase === "error" || root.phase === "no_wsl" ? theme.bad : theme.text
   font.pixelSize: 13; font.bold: root.phase === "running"
   wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  ProgressBar {
   visible: root.known && simulatorLauncher.busy
   indeterminate: !root.known || simulatorLauncher.progress < 0
   value: root.known ? Math.max(0, simulatorLauncher.progress) : 0
   Layout.fillWidth: true
  }
  Text {
   visible: root.phase === "running"
   text: "Тепер додайте її, як справжню: «Шукати» (пошук сам перевіряє адресу симулятора) або «Вказати IP» (адреса вже вписана). Далі все як завжди: підготовка, відео, головний екран."
   color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  RowLayout {
   spacing: 8
   PrimaryButton {
    objectName: "simulatorStart"
    big: false
    visible: root.phase === "idle" || root.phase === "error"
    text: root.phase === "error" ? "Спробувати ще раз" : "Запустити"
    onClicked: simulatorLauncher.launch(false)
    HoverHint { text: "Станція сама перевірить WSL, один раз завантажить чистий Ubuntu для камери (окремо від вашого), поставить програми й увімкне камеру." }
   }
   PrimaryButton {
    objectName: "simulatorInstallWsl"
    big: false
    visible: root.phase === "no_wsl"
    text: "Встановити WSL"
    onClicked: simulatorLauncher.installWsl()
    HoverHint { text: "Windows один раз спитає дозволу («Так»). Потім перезапустіть ПК." }
   }
   PrimaryButton {
    objectName: "simulatorSearch"
    big: false
    visible: root.phase === "running"
    text: "Шукати"
    onClicked: root.searchRequested()
   }
   Button {
    objectName: "simulatorManual"
    visible: root.phase === "running"
    text: "Вказати IP"
    onClicked: root.manualRequested()
   }
   Button {
    objectName: "simulatorStop"
    visible: root.phase === "running" || root.phase === "starting"
    text: "Зупинити"
    onClicked: simulatorLauncher.halt()
   }
   Button {
    objectName: "simulatorReset"
    visible: root.phase === "running"
    text: "Скинути до заводського"
    onClicked: simulatorLauncher.factoryReset()
    HoverHint { text: "Камера як нова: без пароля (чекає першого налаштування), без ID, агента й сторожа станції." }
   }
  }
 }
}
