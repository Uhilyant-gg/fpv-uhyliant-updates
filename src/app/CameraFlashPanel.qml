import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Прошивка без мережі» (owner, 2026-12-04): a USB-UART adapter or a CH341A programmer with a clip, for someone who
// never did it — one step on the screen at a time, with a picture, the station checking each step by itself.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 readonly property bool known: typeof cameraFlash !== "undefined" && cameraFlash !== null
 // Flashing: only its own end closes the window (owner 2.1.14: no click outside, Esc breaks nothing off).
 readonly property bool closeBlocked: known && cameraFlash.busy
 readonly property var steps: known ? cameraFlash.steps : []
 readonly property var cur: known && cameraFlash.step < steps.length ? steps[cameraFlash.step] : ({})
 property bool logOpen: false

 // After flashing the station looks for the camera by itself (owner, 2.0.45): the search runs again every
 // 20 s for 4 minutes; the camera it finds is saved by the search itself and is named here.
 readonly property bool devicesKnown: typeof devicesModel !== "undefined" && devicesModel !== null
 property var idsBefore: ({})  // id → what the station knew of it before the search
 property int tries: 0
 readonly property int maxTries: 12
 property string foundName: ""
 property string foundId: ""
 // After it is found the station prepares it by itself (camera_prepare): own password, agent, guard.
 function prepText() {
  var t = typeof cameraPrepare !== "undefined" && cameraPrepare !== null ? cameraPrepare.stateText(foundId) : ""
  if (t !== "") return t
  var home = devicesModel.homeItems || []
  for (var i = 0; i < home.length; i++) if (home[i].id === foundId) return "підготовлено, камера на головному екрані."
  return "готую камеру…"
 }
 readonly property bool restored: known && cameraFlash.restored  // a saved copy went back: nothing to look for
 readonly property bool searching: cur.key === "done" && !restored && foundName === "" && tries < maxTries
 function startSearch() {
  if (!devicesKnown) return
  var before = ({}); var items = devicesModel.items || []
  for (var i = 0; i < items.length; i++) before[items[i].id] = deviceKey(items[i])
  idsBefore = before; tries = 0; foundName = ""; searchTimer.restart()
 }
 // A re-flashed camera the station knew keeps its id (same address): it counts as found when what the
 // station read from it changed.
 function deviceKey(d) {
  var identity = d.openipcIdentity || {}
  return [d.host || "", d.onboardingState || "", identity.verified === true, identity.firmware || "", identity.version || ""].join("|")
 }
 function lookForNew() {
  var items = devicesModel.items || []
  for (var i = 0; i < items.length; i++) {
   var d = items[i]
   if (d.archived || idsBefore[d.id] === deviceKey(d)) continue
   foundName = d.displayName || d.name || d.host; foundId = d.id; searchTimer.stop()
   // «Додавання камери» goes on by itself: preparation, video, the home screen (owner, 2026-12-05).
   if (typeof cameraAdd !== "undefined" && cameraAdd !== null) cameraAdd.adapterFlashed(d.id)
   return true
  }
  return false
 }
 onCurChanged: if (cur.key === "done" && !restored && tries === 0 && foundName === "" && !searchTimer.running) startSearch()
 Timer {
  id: searchTimer
  interval: 20000; repeat: true
  onTriggered: {
   if (root.lookForNew()) return
   root.tries += 1
   if (root.tries >= root.maxTries) { stop(); return }
   if (!devicesModel.scanning) devicesModel.discoverOpenIPC()
  }
 }
 Connections { target: root.devicesKnown ? devicesModel : null; function onChanged() { if (root.searching) root.lookForNew() } }
 Component.onCompleted: if (known) cameraFlash.open()
 Component.onDestruction: if (known) cameraFlash.close()

 function actionText(key) {
  if (known && !cameraFlash.messageOk && cameraFlash.message !== "") return "Спробувати ще раз"
  var t = {wires: "Готово, далі", boot: "Почати", network: "Перевірити зв’язок", backup: "Зберегти копію",
           flash: "Прошити", driver: "Перевірити", clip: "Перевірити прищепку", done: "Знайти камеру"}
  return t[key] || "Далі"
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  WindowHeader {
   icon: "download"
   title: "Прошивка без мережі"
   closable: !(root.known && cameraFlash.busy)
   closeName: "flashClose"
   onCloseRequested: root.closeRequested()
  }
  PlainText {
   visible: root.known && cameraFlash.way === ""
   text: !root.known ? "" : "Для камери " + cameraFlash.models + ", яка ще не в мережі, має заводську прошивку або не запускається. Станція веде крок за кроком і перед записом зберігає рідну прошивку."
   color: theme.winText2; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
  }

  // Choosing the way: what is plugged in is marked by itself.
  Repeater {
   model: root.known && cameraFlash.way === "" ? [
    {way: "uart", title: "Через USB-UART адаптер", text: "Для більшості випадків: заводська прошивка, зламана система, забутий пароль. Адаптер коштує близько 100 грн.",
     seen: root.known && cameraFlash.adapters.length ? "Бачу адаптер: " + cameraFlash.adapters[0].label : "Адаптер ще не вставлено"},
    {way: "clip", title: "Програматором CH341A з прищепкою", text: "Останній спосіб — для камери, яка зовсім не запускається.",
     seen: root.known && cameraFlash.programmerSeen ? (cameraFlash.driverMissing ? "Програматор CH341A вставлено, але у Windows немає його драйвера" : "Бачу програматор CH341A") : "Програматор ще не вставлено"}
   ] : []
   Rectangle {
    required property var modelData
    objectName: "flashWay_" + modelData.way
    Layout.fillWidth: true
    implicitHeight: wayCol.implicitHeight + 24
    radius: 10; color: theme.winTile
    border.color: root.known && cameraFlash.suggestion === modelData.way ? theme.winOkFill : theme.winBorder
    border.width: root.known && cameraFlash.suggestion === modelData.way ? 2 : 1
    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: cameraFlash.begin(modelData.way) }
    ColumnLayout {
     id: wayCol
     anchors.fill: parent; anchors.margins: 12; spacing: 4
     PlainText { text: modelData.title + " ›"; color: theme.winText; font.family: theme.font; font.pixelSize: 15; font.weight: Font.DemiBold }
     PlainText { text: modelData.text; color: theme.winText2; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
     PlainText { text: modelData.seen; objectName: "flashSeen_" + modelData.way; wrapMode: Text.Wrap; Layout.fillWidth: true; color: modelData.seen.indexOf("Бачу") === 0 ? theme.winOkText : (modelData.seen.indexOf("немає") > 0 ? theme.winWarnText : theme.winText2); font.family: theme.font; font.pixelSize: 13 }
    }
   }
  }

  // The steps: numbers on top, the current one below.
  Flow {
   visible: root.known && cameraFlash.way !== ""
   Layout.fillWidth: true
   spacing: 6
   Repeater {
    model: root.steps
    Rectangle {
     required property var modelData
     width: stepLabel.implicitWidth + 16; height: 24; radius: 12
     color: modelData.state === "active" ? theme.winAccentFill : (modelData.state === "done" ? theme.winOkBg : theme.winTile)
     PlainText { id: stepLabel; anchors.centerIn: parent; text: (modelData.state === "done" ? "✓ " : (modelData.index + 1) + " ") + (modelData.state === "active" ? modelData.title : ""); color: modelData.state === "active" ? "#ffffff" : theme.winText; font.family: theme.font; font.pixelSize: 13 }
    }
   }
  }

  Rectangle {
   objectName: "flashStep"
   visible: root.known && cameraFlash.way !== ""
   Layout.fillWidth: true
   // A small window: the words and the picture scroll inside the card; the message and the buttons always stay in sight.
   Layout.fillHeight: true; Layout.minimumHeight: 0; Layout.maximumHeight: implicitHeight
   implicitHeight: stepBody.implicitHeight + stepFoot.implicitHeight + 38
   radius: 10; color: theme.winTile; border.color: theme.winBorder
   Flickable {
    id: stepFlick
    objectName: "flashStepScroll"
    anchors { left: parent.left; right: parent.right; top: parent.top; bottom: stepFoot.top; leftMargin: 14; rightMargin: 14; topMargin: 14; bottomMargin: 10 }
    clip: true
    contentWidth: width; contentHeight: stepBody.implicitHeight
    boundsBehavior: Flickable.StopAtBounds
    readonly property string shownStep: root.known ? cameraFlash.way + cameraFlash.step : ""
    onShownStepChanged: contentY = 0
    // The bar stands in the card's margin and covers nothing.
    ScrollBar.vertical: ScrollBar { parent: stepFlick.parent; anchors { right: parent.right; rightMargin: 2; top: stepFlick.top; bottom: stepFlick.bottom } policy: stepFlick.contentHeight > stepFlick.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
   ColumnLayout {
    id: stepBody
    width: stepFlick.width; spacing: 10
    PlainText { objectName: "flashStepTitle"; text: (cameraFlash.step + 1) + ". " + (root.cur.title || ""); color: theme.winText; font.family: theme.font; font.pixelSize: 17; font.weight: Font.DemiBold; wrapMode: Text.Wrap; Layout.fillWidth: true }
    PlainText { text: root.cur.body || ""; color: theme.winText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true; lineHeight: 1.15 }
    // One picture for each step that needs hands (owner, 2.0.45 tests: like the real devices;
    // drawn by tools/build_flash_art.py).
    Image {
     objectName: "flashPicture"
     readonly property string kind: ({uart: {adapter: "adapter", wires: "uart", network: "network"}, clip: {need: "ch341a", driver: "ch341a", clip: "clip"}}[cameraFlash.way] || {})[root.cur.key] || ""
     visible: kind !== ""
     source: kind !== "" ? "flashart/" + kind + ".png" : ""
     Layout.fillWidth: true
     Layout.maximumWidth: 760
     Layout.preferredHeight: sourceSize.width > 0 ? Math.min(width, 760) * sourceSize.height / sourceSize.width : 0
     fillMode: Image.PreserveAspectFit
     smooth: true; mipmap: true
    }
    CheckBox {
     objectName: "flashVoltage"
     visible: root.cur.key === "voltage"
     text: "Зрозуміло, продовжити"
     checked: cameraFlash.voltageConfirmed
     onToggled: cameraFlash.confirmVoltage(checked)
    }
    // Only when the camera itself did not name its chip (owner, 2026-12-25).
    CheckBox {
     objectName: "flashChip"
     visible: root.cur.key === "flash" && cameraFlash.chipToConfirm !== ""
     enabled: !cameraFlash.busy
     text: "Звірено: чип камери — " + cameraFlash.chipToConfirm
     checked: cameraFlash.chipConfirmed
     onToggled: cameraFlash.confirmChip(checked)
    }
    PlainText {
     visible: root.cur.key === "flash" && cameraFlash.chipToConfirm !== ""
     text: "Камера не називає свого чипа. Його назва — на самому чипі (часто під радіатором) або в описі від продавця. Якщо там інша назва чи ви не певні, не прошивайте."
     color: theme.winText2; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    WindowButton { objectName: "flashDriver"; visible: root.cur.key === "driver"; text: "Поставити драйвер (CH341 від WCH)"; onClicked: cameraFlash.openDriverTool() }
    // A saved copy of this very camera can go back instead of a new firmware.
    PlainText {
     visible: copiesFlow.visible
     text: "Або поверніть збережену копію цієї камери: налаштування, ключі й група лишаться."
     color: theme.winText2; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Flow {
     id: copiesFlow
     visible: root.cur.key === "flash" && cameraFlash.copies.length > 0
     Layout.fillWidth: true
     spacing: 8
     Repeater {
      model: copiesFlow.visible ? cameraFlash.copies : []
      WindowButton {
       required property string modelData
       required property int index
       objectName: "flashCopy_" + index
       enabled: !cameraFlash.busy
       text: "Повернути копію: " + modelData
       onClicked: cameraFlash.restoreCopy(index)
      }
     }
    }
   }
   }
   ColumnLayout {
    id: stepFoot
    anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 14 }
    spacing: 10
    ProgressBar {
     visible: cameraFlash.busy
     Layout.fillWidth: true
     indeterminate: cameraFlash.progress < 0
     value: Math.max(0, cameraFlash.progress)
    }
    PlainText {
     objectName: "flashMessage"
     visible: text !== ""
     text: cameraFlash.message
     color: cameraFlash.messageOk ? theme.winOkText : theme.winBadText
     font.family: theme.font; font.pixelSize: 14; font.bold: !cameraFlash.messageOk; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    PlainText {
     objectName: "flashSearch"
     visible: root.cur.key === "done" && !root.restored
     text: root.foundName !== "" ? "✓ Камеру знайдено: " + root.foundName + " · " + root.prepText()
          : (root.searching ? "Шукаю камеру в мережі… (спроба " + (root.tries + 1) + " з " + root.maxTries + ")"
          : "Камеру не знайдено. Перевірте, що вона ввімкнена й у тій самій мережі, що й комп’ютер, і натисніть «Шукати ще раз».")
     color: root.foundName !== "" ? theme.winOkText : (root.searching ? theme.winText2 : theme.winWarnText)
     font.family: theme.font; font.pixelSize: 14; font.bold: root.foundName !== ""; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    PlainText {
     visible: cameraFlash.backupPath !== ""
     text: "Рідна прошивка збережена на комп’ютері."
     color: theme.winText2; font.family: theme.font; font.pixelSize: 13
     MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: cameraFlash.openBackupFolder() }
    }
    RowLayout {
     Layout.fillWidth: true
     WindowButton { text: "‹ Назад"; enabled: !cameraFlash.busy; onClicked: cameraFlash.back() }
     Item { Layout.fillWidth: true }
     WindowButton {
      objectName: "flashNext"
      primary: true
      enabled: !cameraFlash.busy && !root.searching
      text: root.cur.key === "done" ? (root.foundName !== "" || root.restored ? "Готово" : (root.searching ? "Шукаю…" : "Шукати ще раз")) : root.actionText(root.cur.key)
      onClicked: root.cur.key === "done" ? (root.foundName !== "" || root.restored ? root.closeRequested() : root.startSearch()) : cameraFlash.next()
     }
    }
   }
  }

  // What the camera printed: for support, folded.
  WindowButton {
   visible: root.known && cameraFlash.way === "uart" && cameraFlash.log !== ""
   text: root.logOpen ? "Журнал камери ▾" : "Журнал камери ▸"
   onClicked: root.logOpen = !root.logOpen
  }
  ScrollView {
   visible: root.logOpen && root.known && cameraFlash.way === "uart"
   Layout.fillWidth: true
   Layout.preferredHeight: 160
   TextArea { readOnly: true; rightPadding: theme.scrollGutter; text: cameraFlash.log; color: theme.winText2; font.family: theme.mono; font.pixelSize: 13; wrapMode: TextEdit.WrapAnywhere }
  }
  Item { Layout.fillHeight: true }
 }
}
