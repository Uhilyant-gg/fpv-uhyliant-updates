import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Камера 2 · USB» in its ⚙ (owner 2026-12-16, «в налаштуваннях камери юсб те ж саме що і в основній камері»): the same
// window as the main camera's ⚙, with what applies to a USB camera — its name, its preset (Авто / Мінімум / Баланс /
// Максимум, as the main camera's on the top bar) and whether the camera sends it now. The device is picked by itself
// (the first one the camera can use); another one only when several are plugged in. No corner, size or «Показ»: the
// camera composes nothing any more, the USB camera is always its own stream and window.
ColumnLayout {
 id: box
 objectName: "usbCameraBox"
 Theme { id: theme }
 property color fg: theme.winText
 property color sub: theme.winText2
 readonly property bool known: typeof cameraPip !== "undefined" && cameraPip !== null
 readonly property bool shown: known && cameraPip.available
 readonly property bool can: shown && cameraPip.supported && !cameraPip.busy
 readonly property bool many: known && cameraPip.devices.length > 1
 readonly property int hintDelay: 600
 visible: shown
 Layout.fillWidth: true
 spacing: 8

 component Choice: Button {
  id: option
  property bool chosen: false
  property string hint: ""
  implicitHeight: 32
  padding: 0
  Layout.fillWidth: true
  Layout.preferredWidth: 10
  background: Rectangle {
   radius: 8
   color: option.chosen ? theme.cam2Line : (option.hovered ? Qt.lighter(theme.winTile, 1.1) : theme.winTile)
   border.width: 1
   border.color: option.chosen ? theme.cam2Line : theme.winBorder
   opacity: option.enabled ? 1 : 0.5
  }
  contentItem: Text {
   text: option.text
   color: option.chosen ? "#ffffff" : box.fg
   font.family: theme.font; font.pixelSize: 13
   font.weight: option.chosen ? Font.DemiBold : Font.Normal
   horizontalAlignment: Text.AlignHCenter
   verticalAlignment: Text.AlignVCenter
   elide: Text.ElideRight
  }
  HoverHint { text: option.hint; delay: box.hintDelay }
 }

 // The status line: sending or not, and why (the tile on the side panel is green only while it sends).
 Rectangle {
  Layout.fillWidth: true
  implicitHeight: state.implicitHeight + 16
  radius: 8
  color: box.known && cameraPip.sending ? theme.winAccentBg : theme.winWarnBg
  Text {
   id: state
   objectName: "usbSending"
   anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 10 }
   text: !box.known ? "" : (cameraPip.sending ? "надсилає" + (cameraPip.streamInfo !== "" ? " · " + cameraPip.streamInfo : "")
                                              : cameraPip.notSendingWhy)
   color: box.known && cameraPip.sending ? theme.cam2Text : theme.winWarnText
   font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap
  }
 }

 // «Назва», as the main camera's: the window, the side panel and the recording use it.
 RowLayout {
  Layout.fillWidth: true
  spacing: 8
  Text { text: "Назва"; color: box.fg; font.family: theme.font; font.pixelSize: 14 }
  TextField {
   objectName: "usbCameraName"
   Layout.fillWidth: true
   maximumLength: 24
   placeholderText: "Напр. «Тепловізор» або «Денна камера»"
   text: box.known ? cameraPip.ownName : ""
   font.family: theme.font; font.pixelSize: 14
   verticalAlignment: TextInput.AlignVCenter
   color: box.fg; placeholderTextColor: theme.winMuted
   implicitHeight: 32
   background: Rectangle { radius: 8; color: theme.winTile; border.width: 1; border.color: parent.activeFocus ? theme.cam2Line : theme.winBorder }
   onEditingFinished: if (box.known && text !== cameraPip.ownName) cameraPip.setName(text)
   HoverHint { text: "Як назвати цю камеру у вікні, на панелі й у записі. Порожньо — «Камера 2 · USB»."; delay: box.hintDelay }
  }
 }
 Text { // the device and its format; the size and frame rate are in the status line
  objectName: "usbDevice"
  text: box.known ? [cameraPip.usbName, cameraPip.usbInfo.split(" · ").pop()].filter(function (t) { return t !== "" }).join(" · ") : ""
  color: box.sub; font.family: theme.font; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true
 }

 // Its preset (Авто gives way first on a weak link: owner decision A).
 ColumnLayout {
  objectName: "usbPreset"
  visible: box.known && cameraPip.hasPreset
  Layout.fillWidth: true
  spacing: 4
  Text { text: "Пресет"; color: box.fg; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
  RowLayout {
   Layout.fillWidth: true
   spacing: 6
   Repeater {
    model: [{p: "auto", t: "Авто", h: "Слідкує за каналом: на слабкому каналі першим знижується цей потік (бітрейт, кадри, пауза), основне відео — потім. Повертається сам."},
            {p: "min", t: "Мінімум", h: "≈0,15 Мбіт/с, 10 к/с: найменше навантаження на канал."},
            {p: "bal", t: "Баланс", h: "≈0,4 Мбіт/с, 25 к/с."},
            {p: "max", t: "Максимум", h: "≈1 Мбіт/с, 25 к/с, повна роздільність пристрою."}]
    delegate: Choice {
     required property var modelData
     objectName: "usbPreset-" + modelData.p
     text: modelData.t
     hint: modelData.h
     chosen: box.known && cameraPip.preset === modelData.p
     enabled: box.can
     onClicked: cameraPip.setPreset(modelData.p)
    }
   }
  }
 }

 // Several devices plugged in: which one is this camera (one at a time); unsupported ones with the reason.
 ColumnLayout {
  objectName: "usbDevices"
  visible: box.many
  Layout.fillWidth: true
  spacing: 4
  Text { text: "Пристрій"; color: box.fg; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
  Repeater {
   model: box.many ? cameraPip.devices : []
   delegate: ColumnLayout {
    id: devRow
    required property var modelData
    Layout.fillWidth: true
    spacing: 2
    Choice {
     objectName: "usbDevice-" + devRow.modelData.id
     text: devRow.modelData.name + (devRow.modelData.info !== "" ? "  ·  " + devRow.modelData.info : "")
     chosen: devRow.modelData.active
     enabled: devRow.modelData.ok && !devRow.modelData.active && box.known && !cameraPip.busy
     hint: devRow.modelData.active ? "Цей пристрій зараз використовується." : "Використовувати цей пристрій (одночасно — один)."
     onClicked: cameraPip.setDevice(devRow.modelData.id)
    }
    Text {
     visible: devRow.modelData.why !== ""
     text: devRow.modelData.why
     color: theme.winWarnText; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
   }
  }
 }
 Text {
  objectName: "usbMessage"
  visible: text !== ""
  text: box.known ? cameraPip.message : ""
  color: theme.winWarnText; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
}
