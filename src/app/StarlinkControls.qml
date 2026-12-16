import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The Starlink window's buttons (owner 2026-12-11: M11 reboot, M12 router reboot, M15, M18, M20–M24), as the approved
// design's card «Керування антеною» (docs/design/windows-concept/3-starlink-full.html): which dish gets a command is
// always written; EVERY command asks first and says what happens and for how long, plus «ДРОН У ПОВІТРІ!» while the
// drone is or may be armed (starlink_control.py). Never blocked in flight (owner 2026-12-15).
// mode «main»: the card (the target «Дрон / ПК» when there are two dishes, the buttons, the answers); «sky»: just the
// button «Скинути мапу», placed by the sky map.
Rectangle {
 id: root
 Theme { id: theme }
 objectName: "starlinkControls-" + mode
 property string mode: "main"
 readonly property var ctl: typeof starlinkDish !== "undefined" && starlinkDish && starlinkDish.control ? starlinkDish.control : null
 readonly property var targets: ctl ? (ctl.targets || []) : []
 readonly property var t: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? (telemetryRuntime.fields || ({})) : ({})
 readonly property bool fresh: t.connected === true && t.health !== "stale"
 readonly property bool armedKnown: fresh && t.armed === true
 // As «Вийти» asks (Main.qml mayBeArmed): known armed, or the flight controller was seen and its data are gone.
 readonly property bool mayBeArmed: fresh ? t.armed !== false : (typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true)
 visible: targets.length > 0
 Layout.fillWidth: mode === "main"
 Layout.fillHeight: mode === "main"
 Layout.preferredWidth: mode === "main" ? 10 : -1
 readonly property bool framed: mode === "main"
 implicitWidth: mode === "sky" ? skyRow.implicitWidth : 10
 implicitHeight: mode === "sky" ? skyRow.implicitHeight : column.implicitHeight + 16
 radius: 10
 color: "transparent"
 border.width: framed ? 1 : 0
 border.color: theme.winBorder
 // Short words for the buttons and their answers.
 readonly property var shortTitle: ({reboot: "Перезавантажити", rf: "Тиша в ефірі", gps: "Ігнорувати GPS", deferral: "Відкладати оновлення",
                                     snow: "Танення снігу", speed: "Тест швидкості (≈30 с)", ping: "Пінг з роутера", routerReboot: "Перезавантажити роутер"})
 function label(a) { return root.shortTitle[a.key] || a.title }
 // «Сон вимк.»: a switch is a button that says its state; a click only asks, the dish's answer moves it.
 function buttonText(a) { return a.kind === "toggle" ? root.label(a) + (a.value === true ? " увімк." : " вимк.") : root.label(a) }
 readonly property string droneState: armedKnown ? "у повітрі · обережно" : (mayBeArmed ? "може бути в повітрі" : "на землі · можна")

 readonly property var shown: root.mode === "main" && ctl ? ctl.actions.filter(function (a) { return a.key !== "skyMap" }) : []
 // What the dish lets us only read (its settings need a Starlink login): no button that cannot work.
 readonly property var readOnly: shown.filter(function (a) { return a.locked === true })
 function readValue(a) {
  if (a.kind === "toggle") return a.value === true ? "увімкнено" : "вимкнено"
  var found = (a.choices || []).filter(function (c) { return c.value === a.value })
  return found.length ? found[0].text : "—"
 }

 function ask(key, value) {
  var q = ctl.question(key, value)
  if (!q || !q.title) { ctl.run(key, value); return }
  confirm.q = q; confirm.key = key; confirm.value = value
  confirm.open()
 }

 // «Скинути мапу» stands by the map itself.
 Row {
  id: skyRow
  visible: root.mode === "sky"
  Repeater {
   model: root.mode === "sky" && root.ctl ? root.ctl.actions.filter(function (a) { return a.key === "skyMap" }) : []
   Item {
    id: skyItem
    required property var modelData
    objectName: "starlinkAction-" + modelData.key
    implicitWidth: skyButton.implicitWidth; implicitHeight: skyButton.implicitHeight
    WindowButton {
     id: skyButton
     objectName: "starlinkActionButton-" + skyItem.modelData.key
     text: "Скинути мапу"
     hint: skyItem.modelData.hint || ""
     enabled: !skyItem.modelData.busy && !skyItem.modelData.locked
     onClicked: root.ask(skyItem.modelData.key, null)
    }
   }
  }
 }

 ColumnLayout {
  id: column
  visible: root.mode === "main"
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.topMargin: 8
  spacing: 4
  RowLayout {
   Layout.fillWidth: true
   spacing: 6
   Icon { name: "settings"; size: 15; color: theme.winText2 }
   Text { text: "Керування антеною"; color: theme.winText; font.family: theme.font; font.pixelSize: 12; font.weight: Font.DemiBold; Layout.fillWidth: true }
  }
  KeyValueGrid {
   rows: [{k: "Команди йдуть на", v: root.ctl ? root.ctl.targetText : "", obj: "starlinkTargetCaption"},
          {k: "Дрон", v: root.droneState, obj: "starlinkControlTarget", level: root.armedKnown ? "bad" : (root.mayBeArmed ? "warn" : "")}]
  }
  // The big «Дрон / ПК» switch (only with two dishes): which dish the commands go to (never a guess).
  Flow {
   visible: root.targets.length > 1
   Layout.fillWidth: true
   spacing: 6
   Repeater {
    model: root.targets.length > 1 ? root.targets : []
    WindowButton {
     required property var modelData
     objectName: "starlinkTarget-" + modelData.side
     readonly property bool checked: root.ctl && root.ctl.target === modelData.side
     text: modelData.side === "drone" ? "Дрон" : "ПК"
     primary: checked
     onClicked: root.ctl.setTarget(modelData.side)
    }
   }
  }
  Flow {
   Layout.fillWidth: true
   Layout.topMargin: 2
   spacing: 6
   Repeater {
    model: root.shown.filter(function (a) { return a.locked !== true })
    Row {
     id: row
     required property var modelData
     objectName: "starlinkAction-" + modelData.key
     spacing: 4
     readonly property bool free: !modelData.busy && !modelData.locked
     WindowButton {
      objectName: "starlinkActionButton-" + row.modelData.key
      visible: row.modelData.kind === "button"
      enabled: row.free
      text: root.label(row.modelData)
      danger: row.modelData.danger === true
      hint: row.modelData.hint || ""
      onClicked: root.ask(row.modelData.key, null)
     }
     WindowButton {
      objectName: "starlinkActionSwitch-" + row.modelData.key
      visible: row.modelData.kind === "toggle"
      enabled: row.free
      text: root.buttonText(row.modelData)
      danger: row.modelData.danger === true
      hint: row.modelData.hint || ""
      readonly property bool on: row.modelData.value === true
      onClicked: root.ask(row.modelData.key, !on)
     }
     Text {
      visible: row.modelData.kind === "choice"
      text: root.label(row.modelData) + ":"
      color: theme.winText2; font.family: theme.font; font.pixelSize: 11
      height: 22; verticalAlignment: Text.AlignVCenter
     }
     Repeater {
      model: row.modelData.kind === "choice" ? row.modelData.choices : []
      WindowButton {
       required property var modelData
       objectName: "starlinkActionChoice-" + row.modelData.key + "-" + modelData.value
       enabled: row.free
       text: modelData.text
       primary: row.modelData.value === modelData.value
       onClicked: if (row.modelData.value !== modelData.value) root.ask(row.modelData.key, modelData.value)
      }
     }
    }
   }
  }
  KeyValueGrid {
   objectName: "starlinkReadOnly"
   visible: root.readOnly.length > 0
   rows: root.readOnly.map(function (a) { return {k: root.label(a), v: root.readValue(a), obj: "starlinkReadOnly-" + a.key} })
  }
  Text {
   objectName: "starlinkReadOnlyHint"
   visible: root.readOnly.length > 0
   text: "Змінюються лише в застосунку Starlink."
   color: theme.winText2; font.family: theme.font; font.pixelSize: 11
   wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  // What a command answered, or why the dish does not take it.
  Repeater {
   model: root.shown.filter(function (a) { return a.locked !== true })
   RowLayout {
    id: noteRow
    required property var modelData
    readonly property string note: modelData.busy ? (modelData.key === "speed" ? "Іде тест… (≈30 с)" : "Надсилаю…") : (modelData.result || modelData.reason || "")
    visible: note !== ""
    Layout.fillWidth: true
    spacing: 4
    Text { text: root.label(noteRow.modelData) + ":"; color: theme.winText; font.family: theme.font; font.pixelSize: 11; font.weight: Font.DemiBold; Layout.alignment: Qt.AlignTop }
    Text {
     objectName: "starlinkActionNote-" + noteRow.modelData.key
     text: noteRow.note
     color: noteRow.modelData.busy ? theme.winText2 : (noteRow.modelData.result ? (noteRow.modelData.ok ? theme.winOkText : theme.winBadText) : theme.winText2)
     font.family: theme.font; font.pixelSize: 11
     wrapMode: Text.Wrap; Layout.fillWidth: true
    }
   }
  }
  Text {
   objectName: "starlinkControlsAir"
   text: "У повітрі команди — лише після підтвердження"
   color: root.mayBeArmed ? theme.winWarnText : theme.winText2
   font.family: theme.font; font.pixelSize: 11
   wrapMode: Text.Wrap; Layout.fillWidth: true
  }
 }

 Dialog {
  id: confirm
  objectName: "starlinkConfirm"
  property var q: ({})
  property string key: ""
  property var value: null
  parent: Overlay.overlay
  anchors.centerIn: parent
  modal: true
  // A question: only its buttons answer it (owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  title: q.title || ""
  // A compact card in the middle (owner 2026-12-15: the window ran across the whole screen, the buttons far apart).
  width: Math.min(460, Overlay.overlay ? Overlay.overlay.width - 40 : 460)
  padding: 20
  background: Rectangle { color: theme.glass; border.color: confirm.q.risky ? theme.bad : theme.accent; radius: 12 }
  header: Text {
   text: confirm.title
   color: theme.text; font.pixelSize: 17; font.bold: true
   wrapMode: Text.Wrap
   leftPadding: 20; rightPadding: 20; topPadding: 20
  }
  contentItem: ColumnLayout {
   spacing: 14
   Text {
    objectName: "starlinkConfirmArmed"
    visible: root.mayBeArmed && confirm.q.risky === true
    text: root.armedKnown ? "ДРОН У ПОВІТРІ!" : "Дрон може бути в повітрі!"
    color: theme.bad; font.pixelSize: 20; font.bold: true
   }
   Text {
    objectName: "starlinkConfirmText"
    text: confirm.q.text || ""
    color: theme.text; font.pixelSize: 15; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
   RowLayout {
    Layout.fillWidth: true
    spacing: 10
    Item { Layout.fillWidth: true }
    Button {
     objectName: "starlinkConfirmCancel"
     text: "Скасувати"
     Layout.preferredHeight: theme.target
     onClicked: confirm.close()
    }
    Button {
     objectName: "starlinkConfirmGo"
     text: confirm.q.button || "Так"
     Layout.preferredHeight: theme.target
     Layout.minimumWidth: 90
     onClicked: { confirm.close(); root.ctl.run(confirm.key, confirm.value) }
     contentItem: Text { text: parent.text; font: parent.font; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
     background: Rectangle { radius: 7; color: confirm.q.risky ? theme.bad : theme.accent }
    }
   }
  }
 }
}
