import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The picture of one stream (its ⚙ on the side panel): brightness, contrast, saturation, shadows,
// sharpness and anti-fog, for this stream's window only. Drawn on this PC's graphics card: no delay, the
// camera is not touched. Fit/fill is a button by the window's number; the quality presets are switched
// on the top bar (owner, 2026-12-02).
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property var stream: ({})
 property int revision: 0  // re-read after a change
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 // A stream of an Uhiles camera: its own picture first (owner, 2026-12-09: «ці налаштування мають бути на польотному
 // екрані в значку налаштування біля потоку»), then this PC's.
 readonly property bool ours: (stream.deviceId || "") !== "" && typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null
                              ? (connectionsRuntime.statuses, connectionsRuntime.oursFor(stream.deviceId)) : false
 implicitWidth: cameraBox.visible ? 440 : 360
 implicitHeight: column.implicitHeight + 24

 function value(key) { root.revision; return (extraWindows.display(stream.id || "") || {})[key] }
 function set(key, v) { extraWindows.setDisplay(stream.id, key, v); root.revision++ }

 component Setting: RowLayout {
  id: setting
  property string key: ""
  property string label: ""
  property int from: -100
  readonly property int current: Number(root.value(key) || 0)
  Layout.fillWidth: true
  spacing: 6
  Text { text: setting.label; color: root.fg; font.pixelSize: 13; Layout.preferredWidth: 92 }
  Slider {
   objectName: "picture_" + setting.key
   Layout.fillWidth: true
   from: setting.from; to: 100; stepSize: 5; snapMode: Slider.SnapAlways
   value: setting.current
   onMoved: root.set(setting.key, value)
  }
  Text { text: (setting.current > 0 ? "+" : "") + setting.current; color: setting.current !== 0 ? root.green : root.sub; font.pixelSize: 12; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 34 }
  Button {
   objectName: "pictureReset_" + setting.key
   enabled: setting.current !== 0
   flat: true; implicitWidth: 26; implicitHeight: 26; padding: 0
   text: "↺"
   contentItem: Text { text: parent.text; color: parent.enabled ? root.fg : theme.line; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   onClicked: root.set(setting.key, 0)
   HoverHint { text: "Як знімає камера." }
  }
 }

 ColumnLayout {
  id: column
  anchors.fill: parent
  anchors.margins: 12
  spacing: 6
  Text { text: stream.name || "Потік"; color: root.fg; font.pixelSize: 16; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
  CameraPictureBox {
   id: cameraBox
   // The CAMERA's id, never the stream's («Тести 2.1.3»: the stream's id has no camera, the block never showed).
   deviceId: root.ours ? (root.stream.deviceId || "") : ""
   watching: root.visible && root.ours
  }
  Rectangle { visible: cameraBox.visible; Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 4; color: theme.line }
  Text { text: cameraBox.visible ? "Лише на цьому ПК" : "Картинка"; color: cameraBox.visible ? root.fg : root.sub; font.pixelSize: cameraBox.visible ? 15 : 12; font.bold: cameraBox.visible }

  Setting { key: "brightness"; label: "Яскравість" }
  Setting { key: "contrast"; label: "Контраст" }
  Setting { key: "saturation"; label: "Насиченість" }
  Setting { key: "gamma"; label: "Тіні" }
  Setting { key: "sharpness"; label: "Різкість"; from: 0 }
  CheckBox {
   objectName: "pictureAntifog"
   text: "Антитуман"
   checked: root.value("antifog") === true
   onToggled: root.set("antifog", checked)
   contentItem: Text { leftPadding: parent.indicator.width + parent.spacing; text: parent.text; color: root.fg; font.pixelSize: 13; verticalAlignment: Text.AlignVCenter; wrapMode: Text.Wrap }
  }
  Text {
   text: cameraBox.visible ? "Відеокарта цього ПК: без затримки, камера й запис на ній не змінюються." : "Лише для цього потоку на цьому ПК."
   color: root.sub; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
  }
  RowLayout {
   Button {
    objectName: "pictureResetAll"
    text: "↺ Скинути все"
    enabled: root.value("adjusted") === true
    implicitHeight: 32
    background: Rectangle { radius: 7; color: parent.hovered ? theme.hover : theme.surface2; border.color: theme.line; opacity: parent.enabled ? 1 : 0.5 }
    contentItem: Text { text: parent.text; color: parent.enabled ? root.fg : root.sub; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 10; rightPadding: 10 }
    onClicked: { extraWindows.resetPicture(stream.id || ""); root.revision++ }
   }
   Item { Layout.fillWidth: true }
   Button {
    text: "Закрити"; flat: true; onClicked: root.closeRequested()
    contentItem: Text { text: parent.text; color: root.fg; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   }
  }
 }
}
