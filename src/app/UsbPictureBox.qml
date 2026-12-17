import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Camera 2's picture (owner 2026-12-17): the rows of the main camera's «Картинка» (CameraPictureBox), adapted to the
// USB device — only what the device itself has (usb_picture.py), set on the camera, so it is in the recording and
// the broadcast too. «Авто» = the device's own (for white balance, exposure and focus: the device decides itself).
// What the device cannot do of brightness / contrast / saturation is done by THIS PC for camera 2's window, under
// «Лише на цьому ПК · не в записі» (extra_windows' pcBrightness…, PictureEffect), never doubling a device control.
ColumnLayout {
 id: box
 objectName: "usbPicture"
 property string streamId: ""  // camera 2's stream: this PC's own levels are kept with its window
 property bool watching: false
 property int revision: 0  // bumped by the panel after a PC level changed
 Theme { id: theme }
 property color fg: theme.winText
 property color sub: theme.winText2
 property color red: theme.winBadText
 readonly property bool known: typeof usbPicture !== "undefined" && usbPicture !== null
 readonly property var view: known ? (usbPicture.revision, usbPicture.view()) : ({})
 readonly property var rows: view.rows || []
 readonly property var pcKeys: view.pcKeys || []
 readonly property var display: (box.revision, typeof extraWindows !== "undefined" && extraWindows && streamId !== "" ? extraWindows.display(streamId) : ({}))
 readonly property int labelWidth: 182  // «Компенсація засвітки» whole
 readonly property int hintDelay: 600
 onWatchingChanged: if (known) usbPicture.watch(watching)
 Component.onCompleted: if (known && watching) usbPicture.watch(true)
 Component.onDestruction: if (known) usbPicture.watch(false)
 Layout.fillWidth: true
 spacing: 6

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

 // A control's name with a fixed slot after it: «…» while the camera takes a click, a red ⚠ when it did not.
 component Label: RowLayout {
  id: label
  property string key: ""
  property string text: ""
  property string hint: ""
  property bool applying: false
  property string why: ""
  spacing: 2
  Layout.preferredWidth: box.labelWidth - 6
  Layout.maximumWidth: box.labelWidth - 6
  Text {
   objectName: "usbPictureLabel-" + label.key
   text: label.text; color: box.fg; font.family: theme.font; font.pixelSize: 14; elide: Text.ElideRight
   Layout.fillWidth: true
   HoverHint { text: label.hint; delay: box.hintDelay }
  }
  Text {
   text: label.why !== "" ? "⚠" : (label.applying ? "…" : "")
   color: label.why !== "" ? box.red : theme.cam2Text
   font.family: theme.font; font.pixelSize: 14; font.bold: true
   horizontalAlignment: Text.AlignHCenter
   Layout.preferredWidth: 14
   HoverHint { text: label.why !== "" ? label.why : "Застосовую на камері…"; delay: box.hintDelay }
  }
 }

 // A level: slider, the value and «Авто». ``send(value)`` / ``auto()`` do the rest.
 component Level: RowLayout {
  id: level
  property string key: ""
  property string label: ""
  property string hint: ""
  property real from: 0
  property real to: 100
  property real step: 1
  property real value: 0
  property bool isAuto: true
  property string text: ""
  property bool applying: false
  property string why: ""
  property string autoHint: ""
  signal send(int value)
  signal auto()
  Layout.fillWidth: true
  spacing: 6
  Label { key: level.key; text: level.label; hint: level.hint; applying: level.applying; why: level.why }
  Slider {
   id: slider
   objectName: "usbPictureSlider-" + level.key
   from: level.from; to: level.to; stepSize: level.step
   implicitHeight: 34
   Layout.fillWidth: true
   Binding on value { when: !slider.pressed; value: level.value; restoreMode: Binding.RestoreNone }
   onMoved: sendLater.restart()
   onPressedChanged: if (!pressed && sendLater.running) { sendLater.stop(); sendLater.triggered() }
   Timer { id: sendLater; interval: 150; onTriggered: level.send(Math.round(slider.value)) }
   HoverHint { text: level.hint; delay: box.hintDelay }
  }
  Text {
   text: level.isAuto && !slider.pressed ? "авто" : (slider.pressed ? String(Math.round(slider.value)) : level.text)
   color: level.isAuto && !slider.pressed ? box.sub : box.fg; font.family: theme.font; font.pixelSize: 13; horizontalAlignment: Text.AlignRight
   Layout.preferredWidth: 48
  }
  Choice {
   objectName: "usbPictureAuto-" + level.key
   text: "Авто"; chosen: level.isAuto
   hint: level.autoHint
   Layout.fillWidth: false
   Layout.preferredWidth: 56
   onClicked: level.auto()
  }
 }

 RowLayout {
  Layout.fillWidth: true
  visible: box.rows.length > 0
  Text {
   text: "Картинка камери 2"; color: box.fg; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold; Layout.fillWidth: true
   HoverHint { text: "Змінюється на самому пристрої камери 2: видно й на екрані, і в записі, і в трансляції. Лише ті налаштування, які має цей пристрій."; delay: box.hintDelay }
  }
  Choice {
   objectName: "usbPictureReset"
   text: "Як у пристрою"
   hint: "Повернути все, як задумав виробник пристрою."
   Layout.fillWidth: false
   Layout.preferredWidth: 120
   onClicked: usbPicture.resetAll()
  }
 }
 Text {
  objectName: "usbPictureMessage"
  visible: box.known && (box.view.message || "") !== "" || (!box.view.known && box.known && !box.view.old)
  text: (box.view.message || "") !== "" ? "⚠ " + box.view.message : "Читаю налаштування камери 2…"
  color: (box.view.message || "") !== "" ? box.red : box.sub
  font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }

 // The device's own settings, one group.
 Rectangle {
  visible: box.rows.length > 0
  Layout.fillWidth: true
  Layout.preferredHeight: deviceRows.implicitHeight + 12
  radius: 10
  color: "transparent"
  border.color: theme.winBorder
  ColumnLayout {
   id: deviceRows
   anchors.fill: parent
   anchors.margins: 6
   spacing: 4
   Repeater {
    model: box.rows
    delegate: Item {
     id: rowItem
     required property var modelData
     objectName: "usbPictureRow-" + modelData.key
     Layout.fillWidth: true
     implicitHeight: modelData.kind === "switch" ? switchRow.implicitHeight : levelRow.implicitHeight
     Level {
      id: levelRow
      visible: rowItem.modelData.kind === "level"
      anchors { left: parent.left; right: parent.right }
      key: rowItem.modelData.key
      label: rowItem.modelData.label
      hint: rowItem.modelData.hint
      from: rowItem.modelData.min; to: rowItem.modelData.max; step: rowItem.modelData.step
      value: rowItem.modelData.value
      isAuto: rowItem.modelData.auto
      text: rowItem.modelData.text
      applying: rowItem.modelData.applying
      why: rowItem.modelData.failed
      autoHint: rowItem.modelData.autoKey !== "" ? "Пристрій підбирає сам." : "Як задумав виробник пристрою."
      onSend: function (v) { usbPicture.set(rowItem.modelData.key, v) }
      onAuto: usbPicture.set(rowItem.modelData.key, "auto")
     }
     RowLayout {
      id: switchRow
      visible: rowItem.modelData.kind === "switch"
      anchors { left: parent.left; right: parent.right }
      spacing: 3
      Label { key: rowItem.modelData.key; text: rowItem.modelData.label; hint: rowItem.modelData.hint; applying: rowItem.modelData.applying; why: rowItem.modelData.failed }
      Repeater {
       model: [{v: "auto", t: "Авто"}, {v: 1, t: "Увімк."}, {v: 0, t: "Вимк."}]
       Choice {
        required property var modelData
        objectName: "usbPictureOption-" + rowItem.modelData.key + "-" + modelData.v
        text: modelData.t
        chosen: modelData.v === "auto" ? rowItem.modelData.auto : (!rowItem.modelData.auto && rowItem.modelData.value === modelData.v)
        hint: rowItem.modelData.hint
        onClicked: usbPicture.set(rowItem.modelData.key, modelData.v)
       }
      }
     }
    }
   }
  }
 }

 // What the device cannot do: this PC's video card, for camera 2's window only.
 ColumnLayout {
  objectName: "usbPicturePc"
  visible: box.pcKeys.length > 0 && box.streamId !== ""
  Layout.fillWidth: true
  spacing: 4
  Text {
   objectName: "usbPicturePcTitle"
   text: "Лише на цьому ПК · не в записі"
   color: theme.winWarnText; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold
   Layout.fillWidth: true
   HoverHint { text: box.view.old ? "Прошивка камери ще не вміє налаштовувати пристрій камери 2: оновіть Uhiles. Поки що це робить відеокарта цього ПК — лише у вікні камери 2, не в записі й не в трансляції камери." : "Пристрій камери 2 не має цих налаштувань: їх робить відеокарта цього ПК — лише у вікні камери 2, не в записі й не в трансляції камери."; delay: box.hintDelay }
  }
  Repeater {
   model: [{key: "pcBrightness", t: "Яскравість", h: "Світліше чи темніше вікно камери 2 на цьому ПК."},
           {key: "pcContrast", t: "Контраст", h: "Різниця між світлим і темним у вікні камери 2 на цьому ПК."},
           {key: "pcSaturation", t: "Насиченість", h: "Сила кольорів у вікні камери 2 на цьому ПК; ліворуч до кінця — чорно-біле."}]
   delegate: Level {
    required property var modelData
    objectName: "usbPicturePcRow-" + modelData.key
    visible: box.pcKeys.indexOf(modelData.key) >= 0
    key: modelData.key
    label: modelData.t
    hint: modelData.h
    from: -100; to: 100; step: 1
    value: box.display[modelData.key] || 0
    isAuto: !(box.display[modelData.key] || 0)
    text: String(box.display[modelData.key] || 0)
    autoHint: "Як надсилає камера 2."
    onSend: function (v) { extraWindows.setDisplay(box.streamId, modelData.key, v); box.revision++ }
    onAuto: { extraWindows.setDisplay(box.streamId, modelData.key, 0); box.revision++ }
   }
  }
 }
}
