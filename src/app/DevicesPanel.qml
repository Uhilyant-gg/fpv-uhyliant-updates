import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 signal activateDevice(string deviceId)
 property color fg: theme.text
 property color muted: theme.textDim
 property color surface: theme.surface2
 property color raised: theme.hover
 property color accent: theme.ok
 property color blue: theme.accent
 property color amber: theme.warn
 property color line: theme.line
 property color danger: theme.bad
 property var selectedFound: null
 property var selectedSaved: null
 property string authHost: ""
 property string authName: ""
 function value(v) { return v === undefined || v === null || v === "" ? "Не визначено" : v }
 function lastActivity(timestamp) { return !timestamp ? "Ще не спостерігалася" : Qt.formatDateTime(new Date(Number(timestamp) * 1000), "dd.MM.yyyy hh:mm") }
 function selectFound(item) { selectedFound = item }
 function readiness(item) { return item ? devicesModel.onboardingReadiness(item.host) : ({ready:false,stageable:false,reason:""}) }
 function readySaved(item) { if (!item) return false; for (var i = 0; i < devicesModel.homeItems.length; i++) if (devicesModel.homeItems[i].host === item.host) return true; return false }
 // Found cameras that are not saved yet: the saved ones are already on the left.
 readonly property var newFound: devicesModel.discovered.filter(function(found) {
  for (var i = 0; i < devicesModel.items.length; i++) if (devicesModel.items[i].host === found.host) return false
  return true
 })
 function savedStateText(item) { return item.onboardingState === "pending-firmware" ? "Потрібна перевірка прошивки" : (item.onboardingState === "pending-video" ? "Потрібна перевірка відео" : item.healthLabel) }

 Rectangle { anchors.fill: parent; color: theme.surface }
 ColumnLayout {
  anchors.fill: parent
  anchors.margins: 20
  spacing: 14
  RowLayout {
   Layout.fillWidth: true
   ColumnLayout { spacing: 3; Text { text: "Пристрої"; color: fg; font.pixelSize: 26; font.bold: true } Text { text: "Станція шукає камери сама. «Додати» з’являється, коли знайдено нову."; color: muted; font.pixelSize: 13 } }
   Item { Layout.fillWidth: true }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested(); HoverHint { text: "Повернутися до попереднього екрана." } }
  }
  Rectangle {
   Layout.fillWidth: true; height: 74; radius: 16; color: theme.surface2
   RowLayout {
    anchors.fill: parent; anchors.margins: 12; spacing: 10
    Button { text: devicesModel.scanning ? "Скасувати" : "Шукати ще раз"; font.bold: true; Layout.preferredHeight: 44; onClicked: devicesModel.scanning ? devicesModel.cancelDiscovery() : devicesModel.discoverOpenIPC(); HoverHint { text: devicesModel.scanning ? "Зупинити поточний пошук." : "Автоматично перевірити доступні безпечні приватні мережі." } }
    Button { text: "Додатково: вручну"; flat: true; Layout.preferredHeight: 44; onClicked: manualPopup.open(); HoverHint { text: "Перевірити камеру безпосередньо за приватною IPv4-адресою." } }
    Item { Layout.fillWidth: true }
    ColumnLayout { visible: devicesModel.scanning; spacing: 3; Text { text: devicesModel.scanStage; color: fg; horizontalAlignment: Text.AlignRight; Layout.fillWidth: true; font.pixelSize: 12 } ProgressBar { from: 0; to: Math.max(1, devicesModel.scanTotal); value: devicesModel.scanDone; Layout.preferredWidth: 230 } Text { text: devicesModel.foundCount + " знайдено"; color: muted; font.pixelSize: 11; horizontalAlignment: Text.AlignRight; Layout.fillWidth: true } }
   }
  }
  SplitView {
   Layout.fillWidth: true; Layout.fillHeight: true; orientation: Qt.Horizontal
   Rectangle {
    SplitView.preferredWidth: 310; SplitView.minimumWidth: 250; color: surface; radius: 16
    ColumnLayout {
     anchors.fill: parent; anchors.margins: 12; spacing: 10
     RowLayout { Layout.fillWidth: true; Text { text: "МОЇ ПРИСТРОЇ"; color: muted; font.bold: true; font.pixelSize: 11 } Item { Layout.fillWidth: true } Text { text: devicesModel.count; color: muted } }
     ListView {
      id: savedList; Layout.fillWidth: true; Layout.fillHeight: true; spacing: 7; clip: true; model: devicesModel.items
      section.property: "deviceGroupLabel"; section.criteria: ViewSection.FullString
      section.delegate: Text { required property string section; width: savedList.width; height: 24; verticalAlignment: Text.AlignVCenter; text: section; color: muted; font.bold: true; font.pixelSize: 11 }
      delegate: Rectangle {
       required property var modelData
       width: savedList.width; height: 66; radius: 12
       color: selectedSaved && selectedSaved.id === modelData.id ? raised : "transparent"
       border.color: modelData.active ? accent : "transparent"
       MouseArea { anchors.fill: parent; onClicked: selectedSaved = modelData }
       Column { anchors.fill: parent; anchors.margins: 8; spacing: 2; Text { text: modelData.name; color: fg; font.bold: true; elide: Text.ElideRight; width: parent.width } Text { text: modelData.deviceTypeLabel + (modelData.versionLabel && modelData.versionLabel !== "Не спостерігалася" ? " · " + modelData.versionLabel : ""); color: muted; font.pixelSize: 11; elide: Text.ElideRight; width: parent.width } Text { text: savedStateText(modelData) + " · " + lastActivity(modelData.lastObservedAt); color: modelData.onboardingState === "ready" && modelData.health === "ready" ? accent : (modelData.health === "problem" ? danger : amber); font.pixelSize: 11; elide: Text.ElideRight; width: parent.width } }
      }
     }
     RowLayout { Layout.fillWidth: true; Button { text: "Зробити активною"; Layout.fillWidth: true; enabled: selectedSaved !== null && selectedSaved.onboardingState === "ready"; onClicked: root.activateDevice(selectedSaved.id); HoverHint { text: "Вибрати лише перевірену камеру як активну для FPV." } } Button { text: "⋯"; enabled: selectedSaved !== null; onClicked: savedDetails.open(); HoverHint { text: "Показати збережені відомості про камеру." } } }
    }
   }
   Item { SplitView.preferredWidth: 12 }
   Rectangle {
    SplitView.fillWidth: true; color: surface; radius: 16
    ColumnLayout {
     anchors.fill: parent; anchors.margins: 14; spacing: 10
     RowLayout { Layout.fillWidth: true; Text { text: "ЗНАЙДЕНІ"; color: muted; font.bold: true; font.pixelSize: 11 } Item { Layout.fillWidth: true } Text { text: root.newFound.length === 0 ? "" : "Оберіть камеру для продовження"; color: muted; font.pixelSize: 11 } }
     ListView {
      id: foundList; visible: root.newFound.length > 0; Layout.fillWidth: true; Layout.fillHeight: true; spacing: 8; clip: true; model: root.newFound
      delegate: Rectangle {
       required property var modelData
       width: foundList.width; height: 78; radius: 13
       color: selectedFound && selectedFound.host === modelData.host ? raised : theme.surface2
       MouseArea { anchors.fill: parent; onClicked: root.selectFound(modelData) }
       RowLayout { anchors.fill: parent; anchors.margins: 12; Text { text: modelData.name && modelData.name !== modelData.host && modelData.name.indexOf(modelData.host) < 0 ? modelData.name : (modelData.openipc ? "Нова камера OpenIPC" : "Пристрій у мережі"); color: fg; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true } Text { text: root.readiness(modelData).ready ? (root.readySaved(modelData) ? "Готова · додана" : "Готова") : (root.readiness(modelData).stageable ? root.readiness(modelData).reason : (modelData.authRequired ? "Потрібен логін" : "Кандидат")); color: root.readiness(modelData).ready ? accent : muted; elide: Text.ElideRight; Layout.maximumWidth: 260 } }
      }
     }
     Item { visible: root.newFound.length === 0; Layout.fillWidth: true; Layout.fillHeight: true
      ColumnLayout { visible: !devicesModel.scanning; anchors.centerIn: parent; width: Math.min(parent.width, 420); spacing: 6
       Text { text: devicesModel.discovered.length > 0 ? "Нових камер не знайдено" : "Нічого не знайдено"; color: fg; font.pixelSize: 18; font.bold: true; Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap }
       Text { text: "Станція шукала в мережах цього ПК. Якщо камера ввімкнена, спробуйте ще раз або додайте її вручну в «Додатково»."; color: muted; Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap } } }
     RowLayout {
      Layout.fillWidth: true
      visible: root.newFound.length > 0
      Button {
        text: selectedFound === null ? "Оберіть камеру зі списку" : (root.readiness(selectedFound).ready ? (root.readySaved(selectedFound) ? "Вже на головному екрані" : "Додати на головний екран") : (root.readiness(selectedFound).stageable ? (root.readiness(selectedFound).state === "pending-firmware" ? "Підготувати прошивку" : "Зберегти для перевірки") : "Перевірити доступ"))
        font.bold: true
        enabled: selectedFound !== null && ((root.readiness(selectedFound).ready && !root.readySaved(selectedFound)) || root.readiness(selectedFound).stageable || (!selectedFound.openipc || !selectedFound.identityVerified))
        onClicked: {
         var state = root.readiness(selectedFound)
         if (state.ready) {
          var id = devicesModel.addDiscovered(selectedFound.host, selectedFound.name, true)
          if (id !== "") { selectedSaved = null; selectedFound = null }
         } else if (state.stageable) {
          devicesModel.stageDiscovered(selectedFound.host)
         } else {
          root.authHost = selectedFound.host; root.authName = selectedFound.name; authPopup.open()
         }
        }
        HoverHint { text: selectedFound !== null && !root.readiness(selectedFound).stageable && selectedFound.openipc ? root.readiness(selectedFound).reason : "Прошивка та відео мають бути підтверджені до появи камери на головному екрані." }
      }
       Text { visible: selectedFound !== null && selectedFound.openipc && selectedFound.identityVerified && !root.readiness(selectedFound).stageable; text: root.readiness(selectedFound).reason; color: muted; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      Button { text: "Відомості"; flat: true; enabled: selectedFound !== null; onClicked: detailsPopup.open(); HoverHint { text: "Показати спостережену ідентичність та технічні відомості." } }
      Item { Layout.fillWidth: true }
     }
    }
   }
  }
 }

 Popup {
  id: manualPopup
  anchors.centerIn: parent; width: Math.min(500, root.width - 40); modal: true; padding: 20
  property string verifiedHost: ""
  property string addedHost: ""
  function invalidateEvidence(hostText) { verifiedHost = ""; addedHost = ""; devicesModel.invalidateManualIp(hostText) }
  background: Rectangle { color: theme.surface; radius: 18; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 13
   Text { text: "Вказати IP"; color: fg; font.pixelSize: 22; font.bold: true }
   Text { text: "Введіть адресу камери. Решту програма перевірить автоматично."; color: muted; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   TextField { id: manualIp; Layout.fillWidth: true; placeholderText: "192.168.1.50"; inputMethodHints: Qt.ImhFormattedNumbersOnly; onTextEdited: manualPopup.invalidateEvidence(text); HoverHint { text: "Приватна IPv4-адреса камери для прямої перевірки." } }
   Connections { target: devicesModel; function onManualChanged() { if (devicesModel.manualStatus === "verified") manualPopup.verifiedHost = devicesModel.manualResult.host || ""; if (devicesModel.manualStatus === "added") manualPopup.addedHost = devicesModel.manualResult.host || "" } }
   Text { visible: devicesModel.manualBusy; text: "Перевіряємо камеру…"; color: blue }
   Text { visible: !devicesModel.manualBusy && devicesModel.manualMessage !== ""; text: devicesModel.manualMessage; color: devicesModel.manualStatus === "added" || devicesModel.manualStatus === "verified" ? accent : muted; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.bold: true }
   Text { visible: devicesModel.manualError !== ""; text: devicesModel.manualError; color: danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Rectangle { visible: devicesModel.manualStatus === "verified" && manualPopup.verifiedHost !== "" && manualIp.text.trim() === manualPopup.verifiedHost && devicesModel.manualResult.openipc === true && devicesModel.manualResult.identityVerified === true; Layout.fillWidth: true; height: 104; radius: 12; color: theme.okTint; Column { anchors.fill: parent; anchors.margins: 10; spacing: 4; Text { text: "OpenIPC підтверджено"; color: accent; font.bold: true } Text { text: "Платформа / SoC: " + value((devicesModel.manualResult.identity || {}).platform) + " / " + value((devicesModel.manualResult.identity || {}).soc); color: fg } Text { text: "Сенсор: " + value((devicesModel.manualResult.identity || {}).sensor); color: fg } Text { text: "Прошивка: " + value((devicesModel.manualResult.identity || {}).firmware); color: fg } } }
   Rectangle { visible: devicesModel.manualStatus === "added" && manualPopup.addedHost !== ""; Layout.fillWidth: true; height: 48; radius: 12; color: theme.okTint; Text { anchors.centerIn: parent; text: "Камеру " + manualPopup.addedHost + " додано на головний екран"; color: accent; font.bold: true } }
   RowLayout {
    Layout.fillWidth: true
    Button { text: devicesModel.manualBusy ? "Перевірка…" : "Перевірити"; enabled: !devicesModel.manualBusy; onClicked: devicesModel.inspectManualIp(manualIp.text); HoverHint { text: "Перевірити доступність, OpenIPC та спостережену ідентичність камери." } }
    Button {
     text: devicesModel.manualStatus === "added" ? "Додано" : (devicesModel.manualStatus === "staged" ? "На перевірці" : "Перевірити готовність")
     enabled: !devicesModel.manualBusy && devicesModel.manualStatus === "verified" && manualPopup.verifiedHost !== "" && manualIp.text.trim() === manualPopup.verifiedHost && devicesModel.manualResult.camera === true && devicesModel.manualResult.openipc === true && devicesModel.manualResult.identityVerified === true
     onClicked: { var id = devicesModel.addDiscovered(manualPopup.verifiedHost, "OpenIPC " + manualPopup.verifiedHost, true); if (id !== "") { selectedSaved = null; manualPopup.addedHost = manualPopup.verifiedHost } }
     HoverHint { text: "Головний екран покаже камеру лише після підтвердження сумісної прошивки та відеопотоку." }
    }
    Item { Layout.fillWidth: true }
    Button { text: "Закрити"; flat: true; onClicked: manualPopup.close() }
   }
  }
 }

 Popup {
  id: authPopup
  anchors.centerIn: parent; width: Math.min(440, root.width - 40); modal: true; padding: 20
  background: Rectangle { color: theme.surface; radius: 18; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 12
   Text { text: "Доступ до камери"; color: fg; font.pixelSize: 22; font.bold: true }
   Text { text: root.authHost; color: muted }
   TextField { id: authUser; Layout.fillWidth: true; text: "root"; placeholderText: "Логін" }
   TextField { id: authPassword; Layout.fillWidth: true; placeholderText: "Пароль"; echoMode: TextInput.Password }
   Text { visible: devicesModel.manualError !== ""; text: devicesModel.manualError; color: danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   RowLayout {
    Layout.fillWidth: true
    Button {
     text: "Перевірити й додати"; font.bold: true
     onClicked: { var added = devicesModel.authenticateAndAdd(root.authHost, root.authName, authUser.text, authPassword.text); authPassword.text = ""; if (added !== "") authPopup.close() }
     HoverHint { text: "Дані доступу використовуються лише для перевірки цієї сесії." }
    }
    Item { Layout.fillWidth: true }
    Button { text: "Скасувати"; flat: true; onClicked: { authPassword.text = ""; authPopup.close() } }
   }
  }
 }

 Popup {
  id: detailsPopup
  anchors.centerIn: parent; width: Math.min(540, root.width - 40); modal: true; padding: 20
  background: Rectangle { color: theme.surface; radius: 18; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 9
   Text { text: "Відомості про камеру"; color: fg; font.pixelSize: 21; font.bold: true }
   Text { text: "Адреса  " + (selectedFound ? selectedFound.host : ""); color: fg }
   Text { text: "OpenIPC  " + (selectedFound && selectedFound.openipc ? "підтверджено" : "не підтверджено"); color: selectedFound && selectedFound.openipc ? accent : muted }
   Text { text: "Платформа / SoC  " + value(selectedFound ? selectedFound.identity.platform : "") + " / " + value(selectedFound ? selectedFound.identity.soc : ""); color: fg }
   Text { text: "Сенсор  " + value(selectedFound ? selectedFound.identity.sensor : ""); color: fg }
   Text { text: "Прошивка  " + value(selectedFound ? selectedFound.identity.firmware : ""); color: fg }
   Button { text: "Закрити"; Layout.alignment: Qt.AlignRight; onClicked: detailsPopup.close() }
  }
 }

 Popup {
  id: savedDetails
  anchors.centerIn: parent; width: Math.min(500, root.width - 40); modal: true; padding: 20
  background: Rectangle { color: theme.surface; radius: 18; border.color: theme.lineStrong }
  ColumnLayout {
   width: parent.width; spacing: 9
   Text { text: selectedSaved ? selectedSaved.name : "Камера"; color: fg; font.pixelSize: 21; font.bold: true }
   Text { text: selectedSaved ? selectedSaved.host : ""; color: muted }
   Text { visible: selectedSaved && selectedSaved.onboardingState !== "ready"; text: selectedSaved ? root.savedStateText(selectedSaved) : ""; color: amber; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Text { text: selectedSaved && selectedSaved.openipcIdentity.verified ? "OpenIPC підтверджено" : "OpenIPC не підтверджено"; color: selectedSaved && selectedSaved.openipcIdentity.verified ? accent : muted }
   Text { visible: selectedSaved && selectedSaved.openipcIdentity.verified; text: "Платформа / SoC  " + value(selectedSaved ? selectedSaved.openipcIdentity.platform : "") + " / " + value(selectedSaved ? selectedSaved.openipcIdentity.soc : ""); color: fg }
   Text { visible: selectedSaved && selectedSaved.openipcIdentity.verified; text: "Сенсор  " + value(selectedSaved ? selectedSaved.openipcIdentity.sensor : ""); color: fg }
   Button { text: "Закрити"; Layout.alignment: Qt.AlignRight; onClicked: savedDetails.close() }
  }
 }
}
