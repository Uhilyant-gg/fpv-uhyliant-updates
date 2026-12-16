import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «USB-пристрої» (owner 2026-12-16): every USB video device on the camera (camera_pip.devices: a grabber with a thermal
// or a day camera, a USB thermal core, a USB camera; unsupported ones with the reason), which one is used, how it is
// shown («Окремим вікном» = its own stream and window, «У кутку основного відео» = composed by the camera), its preset
// and what it really carries now. A grabber may be named (it cannot tell a thermal camera from a day one). Before
// (Uhiles ≤ 2.1.30) only the thermal picture composed by the camera into the corner of the main video. Shown only while a grabber is plugged in
// (camera_pip polls the camera). On/off (off = the camera does not read it: less CPU and heat, no 30-fps cap), the
// corner (a small screen: click a corner), «Мала»/«Велика», «На весь екран» (Shift+U in flight). Applied live, in flight
// too; corner, size and on/off kept per camera by the station and given back on reconnect. No palette: the thermal
// module sets its own. The same block in the camera ⚙ (home screen) and the flight screen's USB tile menu.
ColumnLayout {
 id: box
 objectName: "thermalPip"
 // The camera this block is for; "" = whichever camera is active (the flight screen).
 property string deviceId: ""
 Theme { id: theme }
 property color fg: theme.winText
 property color sub: theme.winText2
 readonly property bool known: typeof cameraPip !== "undefined" && cameraPip !== null
 readonly property bool mine: known && (deviceId === "" || cameraPip.cameraId === deviceId)
 readonly property bool shown: mine && cameraPip.available
 readonly property bool can: shown && cameraPip.supported && !cameraPip.busy
 readonly property bool on: shown && cameraPip.supported && cameraPip.enabled
 readonly property bool many: known && cameraPip.hasDevices
 readonly property bool inCorner: on && (!cameraPip.canStream || cameraPip.display === "corner")
 property string renaming: ""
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
   color: option.chosen ? theme.winAccentFill : (option.hovered ? Qt.lighter(theme.winTile, 1.1) : theme.winTile)
   border.width: 1
   border.color: option.chosen ? theme.winAccentFill : theme.winBorder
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

 // The devices the camera found: click = this one is used (one at a time).
 ColumnLayout {
  objectName: "usbDevices"
  visible: box.many
  Layout.fillWidth: true
  spacing: 4
  Repeater {
   model: box.many ? cameraPip.devices : []
   delegate: ColumnLayout {
    id: devRow
    required property var modelData
    Layout.fillWidth: true
    spacing: 2
    RowLayout {
     Layout.fillWidth: true
     spacing: 6
     Choice {
      objectName: "usbDevice-" + devRow.modelData.id
      text: devRow.modelData.name + (devRow.modelData.info !== "" ? "  ·  " + devRow.modelData.info : "")
      chosen: devRow.modelData.active
      enabled: devRow.modelData.ok && !devRow.modelData.active && box.known && !cameraPip.busy
      hint: devRow.modelData.active ? "Цей пристрій зараз використовується." : "Використовувати цей пристрій (одночасно — один)."
      Layout.preferredWidth: 100
      onClicked: cameraPip.setDevice(devRow.modelData.id)
     }
     Choice {
      objectName: "usbRename-" + devRow.modelData.id
      visible: devRow.modelData.renamable
      text: "✎"
      Layout.fillWidth: false
      Layout.preferredWidth: 32
      hint: "Назвати (граббер не знає, що за камера в нього: тепловізор чи денна)."
      onClicked: box.renaming = box.renaming === devRow.modelData.id ? "" : devRow.modelData.id
     }
    }
    TextField {
     objectName: "usbName-" + devRow.modelData.id
     visible: box.renaming === devRow.modelData.id
     Layout.fillWidth: true
     maximumLength: 24
     placeholderText: "Напр. «Тепловізор» або «Денна камера»; порожньо — як було"
     text: devRow.modelData.name
     font.family: theme.font; font.pixelSize: 13
     onAccepted: { cameraPip.rename(devRow.modelData.id, text); box.renaming = "" }
    }
    Text {
     visible: devRow.modelData.why !== ""
     text: devRow.modelData.why
     color: theme.winWarnText; font.family: theme.font; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
   }
  }
 }

 RowLayout {
  Layout.fillWidth: true
  spacing: 8
  ColumnLayout {
   spacing: 1
   Layout.fillWidth: true
   Text { text: box.many ? (cameraPip.deviceName || "USB-пристрій") : "Тепловізор у кадрі"; color: box.fg; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold; Layout.fillWidth: true }
   Text {
    text: box.known ? [cameraPip.usbName, cameraPip.usbInfo].filter(function (t) { return t !== "" }).join(" · ") : ""
    color: box.sub; font.family: theme.font; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true
   }
  }
  Switch {
   objectName: "thermalEnabled"
   palette.dark: theme.accent  // on looked like off (Basic style, our theme's greys)
   enabled: box.can
   checked: box.on
   onToggled: cameraPip.setEnabled(checked)
   HoverHint { text: "Вимкнений пристрій камера не читає: менше навантаження й нагріву, відео без обмеження 30 к/с. U у польоті."; delay: box.hintDelay }
  }
 }

 // How it is shown: its own window (the second stream) or composed into the main video's corner.
 ColumnLayout {
  objectName: "usbDisplay"
  visible: box.on && box.known && cameraPip.canStream
  Layout.fillWidth: true
  spacing: 4
  Text { text: "Показ:"; color: box.sub; font.family: theme.font; font.pixelSize: 12 }
  RowLayout {
   Layout.fillWidth: true
   spacing: 6
   Choice { objectName: "usbWindow"; text: "Окремим вікном"; chosen: box.known && cameraPip.display === "window"; enabled: box.can; hint: "Окремий потік у своєму вікні: камера не склеює картинку — менше навантаження, основне відео без обмеження 30 к/с."; onClicked: cameraPip.setDisplay("window") }
   Choice { objectName: "usbCorner"; text: "У кутку основного відео"; chosen: box.known && cameraPip.display === "corner"; enabled: box.can && !cameraPip.rawOnly; hint: box.known && cameraPip.rawOnly ? "Цей пристрій можна показати лише окремим вікном." : "Камера склеює картинку в кут основного відео: один потік, але відео до 30 к/с."; onClicked: cameraPip.setDisplay("corner") }
  }
 }

 // Its preset (Авто gives way first on a weak link: owner decision A).
 ColumnLayout {
  objectName: "usbPreset"
  visible: box.on && box.known && cameraPip.hasPreset && cameraPip.canStream && cameraPip.display === "window"
  Layout.fillWidth: true
  spacing: 4
  Text { text: "Пресет:"; color: box.sub; font.family: theme.font; font.pixelSize: 12 }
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
  Text {
   objectName: "usbStreamInfo"
   visible: text !== ""
   text: box.known ? cameraPip.streamInfo : ""
   color: box.sub; font.family: theme.font; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
 }
 Text {
  objectName: "thermalFpsNote"
  visible: text !== ""
  text: box.known && box.mine ? cameraPip.fpsNote : ""
  color: box.sub; font.family: theme.font; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }

 // Where: a small screen, its four corners clickable (the chosen one filled), and the size beside it.
 RowLayout {
  visible: box.inCorner
  Layout.fillWidth: true
  spacing: 12
  Rectangle {
   id: screen
   objectName: "thermalCorners"
   visible: box.known && cameraPip.hasCorner
   implicitWidth: 112; implicitHeight: 63
   radius: 6
   color: theme.winTile
   border.width: 1
   border.color: theme.winBorderStrong
   Repeater {
    model: [{c: "tl", t: "Зверху ліворуч"}, {c: "tr", t: "Зверху праворуч"}, {c: "bl", t: "Знизу ліворуч"}, {c: "br", t: "Знизу праворуч"}]
    delegate: Rectangle {
     id: spot
     required property var modelData
     objectName: "thermalCorner-" + modelData.c
     readonly property bool chosen: box.known && cameraPip.corner === modelData.c
     readonly property bool large: box.known && cameraPip.large
     width: large ? 46 : 34; height: large ? 26 : 19
     x: modelData.c[1] === "l" ? 4 : screen.width - width - 4
     y: modelData.c[0] === "t" ? 4 : screen.height - height - 4
     radius: 3
     color: chosen ? theme.winAccentFill : (cornerMouse.containsMouse ? theme.winAccentBg : "transparent")
     border.width: 1
     border.color: chosen ? theme.winAccentFill : theme.winBorderStrong
     MouseArea {
      id: cornerMouse
      anchors.fill: parent
      hoverEnabled: true
      enabled: box.can
      cursorShape: Qt.PointingHandCursor
      onClicked: cameraPip.setCorner(spot.modelData.c)
     }
     HoverHint { text: spot.modelData.t; delay: box.hintDelay }
    }
   }
  }
  ColumnLayout {
   Layout.fillWidth: true
   spacing: 6
   Text { text: box.known && cameraPip.hasCorner ? "Кут — клік на екрані. Розмір:" : "Розмір:"; color: box.sub; font.family: theme.font; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
   RowLayout {
    Layout.fillWidth: true
    spacing: 6
    Choice { objectName: "thermalSmall"; text: "Мала"; chosen: box.known && !cameraPip.large; enabled: box.can; hint: "Чверть ширини кадру."; onClicked: cameraPip.setLarge(false) }
    Choice { objectName: "thermalLarge"; text: "Велика"; chosen: box.known && cameraPip.large; enabled: box.can; hint: "Близько половини висоти кадру."; onClicked: cameraPip.setLarge(true) }
   }
  }
 }
 Choice {
  objectName: "thermalFull"
  visible: box.on
  text: box.known && cameraPip.swapped ? "⇄ Тепловізор на весь екран: увімкнено" : "⇄ Тепловізор на весь екран"
  chosen: box.known && cameraPip.swapped
  enabled: box.can
  hint: "Тепловізор великий посередині кадру, відео з камери — довкола. Ще раз — назад. У польоті: Shift+U."
  Layout.fillWidth: true
  onClicked: cameraPip.setFull(!cameraPip.swapped)
 }
 Text {
  objectName: "thermalMessage"
  visible: text !== ""
  text: box.known && box.mine ? cameraPip.message : ""
  color: theme.winWarnText; font.family: theme.font; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
}
