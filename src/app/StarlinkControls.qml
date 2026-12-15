import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The Starlink window's buttons (owner 2026-12-11: M11 reboot, M12 router reboot, M15, M18, M20–M24). Which dish
// gets a command is always written; EVERY command asks first and says what happens and for how long, plus
// «ДРОН У ПОВІТРІ!» while the drone is or may be armed (starlink_control.py). Never blocked in flight (owner 2026-12-15).
// mode «main»: the folded «Керування антеною» block (dangerous ones red, last); «target»: the big «Дрон / ПК» switch
// (only with two dishes); «sky»: just «Скинути мапу неба», placed by the map.
Rectangle {
 id: root
 Theme { id: theme }
 objectName: "starlinkControls-" + mode
 property string mode: "main"
 property bool open: false
 readonly property var ctl: typeof starlinkDish !== "undefined" && starlinkDish && starlinkDish.control ? starlinkDish.control : null
 readonly property var targets: ctl ? (ctl.targets || []) : []
 readonly property var t: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? (telemetryRuntime.fields || ({})) : ({})
 readonly property bool fresh: t.connected === true && t.health !== "stale"
 readonly property bool armedKnown: fresh && t.armed === true
 // As «Вийти» asks (Main.qml mayBeArmed): known armed, or the flight controller was seen and its data are gone.
 readonly property bool mayBeArmed: fresh ? t.armed !== false : (typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true)
 visible: mode === "target" ? targets.length > 1 : targets.length > 0
 Layout.fillWidth: true
 readonly property bool framed: mode === "main"
 implicitHeight: column.implicitHeight + (framed ? 20 : 0)
 radius: theme.radius
 color: framed ? theme.surface2 : "transparent"
 border.color: framed ? theme.line : "transparent"
 function shows(key) { return mode === "sky" ? key === "skyMap" : (mode === "main" && open && key !== "skyMap") }

 function ask(key, value) {
  var q = ctl.question(key, value)
  if (!q || !q.title) { ctl.run(key, value); return }
  confirm.q = q; confirm.key = key; confirm.value = value
  confirm.open()
 }

 ColumnLayout {
  id: column
  anchors.fill: parent
  anchors.margins: root.framed ? 10 : 0
  spacing: 6
  // The big «Дрон / ПК» switch: which dish the commands go to (never a guess).
  ColumnLayout {
   visible: root.mode === "target"
   Layout.fillWidth: true
   spacing: 4
   RowLayout {
    Layout.fillWidth: true
    spacing: 8
    Repeater {
     model: root.mode === "target" ? root.targets : []
     Button {
      required property var modelData
      objectName: "starlinkTarget-" + modelData.side
      text: modelData.side === "drone" ? "Дрон" : "ПК"
      font.pixelSize: 16; font.bold: true
      checkable: true
      checked: root.ctl && root.ctl.target === modelData.side
      highlighted: checked
      Layout.fillWidth: true
      Layout.preferredHeight: 44
      onClicked: root.ctl.setTarget(modelData.side)
     }
    }
   }
   Text {
    objectName: "starlinkTargetCaption"
    text: "Команди йдуть на: " + (root.ctl ? root.ctl.targetText : "")
    color: theme.textDim; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
   }
  }
  // The block is folded: the dangerous buttons are not under the thumb by accident.
  Text {
   visible: root.mode === "main"
   objectName: "starlinkControlsToggle"
   text: (root.open ? "▾ " : "▸ ") + "Керування антеною"
   color: root.open ? theme.text : theme.accent; font.pixelSize: 15; font.bold: true
   TapHandler { onTapped: root.open = !root.open }
   HoverHandler { cursorShape: Qt.PointingHandCursor }
  }
  Text {
   objectName: "starlinkControlTarget"
   visible: root.mode === "main" && root.open
   text: "Команди йдуть на: " + (root.ctl ? root.ctl.targetText : "")
   color: theme.textDim; font.pixelSize: 13
  }
  Repeater {
   model: root.ctl ? root.ctl.actions : []
   ColumnLayout {
    id: row
    required property var modelData
    objectName: "starlinkAction-" + modelData.key
    visible: root.shows(modelData.key)
    Layout.fillWidth: true
    spacing: 6
    // The dangerous ones come last, under their own red heading.
    Text {
     visible: row.modelData.key === "reboot"
     text: "Небезпечні дії: зв’язок може зникнути"
     color: theme.bad; font.pixelSize: 13; font.bold: true
     Layout.topMargin: 10
    }
    RowLayout {
     Layout.fillWidth: true
     spacing: 10
     ColumnLayout {
      Layout.fillWidth: true
      Layout.preferredWidth: 100  // the words wrap; the button keeps its room
      spacing: 1
      Text {
       text: row.modelData.title + (row.modelData.state ? ": " + row.modelData.state : "")
       color: row.modelData.locked ? theme.textDim : (row.modelData.danger ? theme.bad : theme.text); font.pixelSize: 13; font.bold: true
       wrapMode: Text.Wrap; Layout.fillWidth: true
      }
      Text {
       objectName: "starlinkActionNote-" + row.modelData.key
       readonly property string note: row.modelData.busy ? (row.modelData.key === "speed" ? "Іде тест… (≈30 с)" : "Надсилаю…")
                                      : (row.modelData.result || row.modelData.reason || row.modelData.hint)
       visible: note !== ""
       text: note
       color: row.modelData.busy ? theme.textDim : (row.modelData.result ? (row.modelData.ok ? theme.ok : theme.bad) : theme.textDim)
       font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
      }
     }
     Button {
      id: actionButton
      objectName: "starlinkActionButton-" + row.modelData.key
      visible: row.modelData.kind === "button"
      enabled: !row.modelData.busy && !row.modelData.locked
      text: row.modelData.button || ""
      Layout.preferredHeight: theme.target
      onClicked: root.ask(row.modelData.key, null)
      contentItem: Text { text: actionButton.text; font: actionButton.font; color: row.modelData.danger ? "white" : theme.text; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; opacity: actionButton.enabled ? 1 : 0.5 }
      background: Rectangle {
       radius: 7
       color: row.modelData.danger ? theme.bad : actionButton.palette.button
       border.color: row.modelData.danger ? theme.bad : theme.line
       opacity: actionButton.enabled ? 1 : 0.5
      }
     }
     Switch {
      objectName: "starlinkActionSwitch-" + row.modelData.key
      visible: row.modelData.kind === "toggle"
      enabled: !row.modelData.busy && !row.modelData.locked
      checked: row.modelData.value === true
      // The switch shows what the dish says: a click only asks; the dish's answer moves it.
      onToggled: { var want = checked; checked = Qt.binding(function () { return row.modelData.value === true }); root.ask(row.modelData.key, want) }
     }
     Row {
      visible: row.modelData.kind === "choice"
      spacing: 4
      Repeater {
       model: row.modelData.kind === "choice" ? row.modelData.choices : []
       Button {
        required property var modelData
        text: modelData.text
        enabled: !row.modelData.busy && !row.modelData.locked
        highlighted: row.modelData.value === modelData.value
        onClicked: if (row.modelData.value !== modelData.value) root.ask(row.modelData.key, modelData.value)
       }
      }
     }
    }
   }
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
