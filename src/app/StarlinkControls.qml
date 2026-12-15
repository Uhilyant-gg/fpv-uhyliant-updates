import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The Starlink window's buttons (owner 2026-12-11: M11 reboot, M12 router reboot, M15, M18, M20–M24). Which dish
// gets a command is always written; anything that may cut the link asks first and says what happens, plus
// «ДРОН У ПОВІТРІ!» while the drone is or may be armed (starlink_control.py).
Rectangle {
 id: root
 Theme { id: theme }
 objectName: "starlinkControls"
 readonly property var ctl: typeof starlinkDish !== "undefined" && starlinkDish && starlinkDish.control ? starlinkDish.control : null
 readonly property var targets: ctl ? (ctl.targets || []) : []
 readonly property var t: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? (telemetryRuntime.fields || ({})) : ({})
 readonly property bool fresh: t.connected === true && t.health !== "stale"
 readonly property bool armedKnown: fresh && t.armed === true
 // As «Вийти» asks (Main.qml mayBeArmed): known armed, or the flight controller was seen and its data are gone.
 readonly property bool mayBeArmed: fresh ? t.armed !== false : (typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true)
 visible: targets.length > 0
 Layout.fillWidth: true
 implicitHeight: column.implicitHeight + 20
 radius: theme.radius
 color: theme.surface2
 border.color: theme.line

 function ask(key, value) {
  var q = ctl.question(key, value)
  if (!q || !q.title) { ctl.run(key, value); return }
  confirm.q = q; confirm.key = key; confirm.value = value
  confirm.open()
 }

 ColumnLayout {
  id: column
  anchors.fill: parent
  anchors.margins: 10
  spacing: 6
  Text { text: "Керування антеною"; color: theme.text; font.pixelSize: 15; font.bold: true }
  // Which dish: one written plainly, two = the pilot picks (owner: never a guess).
  RowLayout {
   spacing: 6
   Text { text: root.targets.length > 1 ? "Кому:" : "Команди йдуть на:"; color: theme.textDim; font.pixelSize: 13 }
   Text {
    objectName: "starlinkControlTarget"
    visible: root.targets.length === 1
    text: root.ctl ? root.ctl.targetText : ""
    color: theme.text; font.pixelSize: 13; font.bold: true
   }
   Repeater {
    model: root.targets.length > 1 ? root.targets : []
    Button {
     required property var modelData
     objectName: "starlinkTarget-" + modelData.side
     text: modelData.text
     checkable: true
     checked: root.ctl && root.ctl.target === modelData.side
     highlighted: checked
     onClicked: root.ctl.setTarget(modelData.side)
    }
   }
  }
  Repeater {
   model: root.ctl ? root.ctl.actions : []
   RowLayout {
    id: row
    required property var modelData
    objectName: "starlinkAction-" + modelData.key
    Layout.fillWidth: true
    spacing: 10
    ColumnLayout {
     Layout.fillWidth: true
     Layout.preferredWidth: 100  // the words wrap; the button keeps its room
     spacing: 1
     Text {
      text: row.modelData.title + (row.modelData.state ? ": " + row.modelData.state : "")
      color: row.modelData.locked ? theme.textDim : theme.text; font.pixelSize: 13; font.bold: true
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
     objectName: "starlinkActionButton-" + row.modelData.key
     visible: row.modelData.kind === "button"
     enabled: !row.modelData.busy && !row.modelData.locked
     text: row.modelData.button || ""
     Layout.preferredHeight: theme.target
     onClicked: root.ask(row.modelData.key, null)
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
