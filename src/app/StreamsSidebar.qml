import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Left strip of the flight screen: one square tile per source, no captions. Video streams at the
// top (only those the camera has now), sound, map and OSD at the bottom. A tile shows what the
// source is (an icon) and its number (1 is the main video; the same number is on its window).
// The name, what a click does and the settings appear under the mouse.
//   click — show in a window / close it (a closed stream is paused: no bitrate);
//   ⚙ in the tile's corner (under the mouse) or the right button — this source's settings.
// Dot in the corner, ONE meaning on every tile (owner 2026-12-10): green — works, amber — a problem (waiting, losses),
// red — none (no video, the camera cannot); no dot — switched off. The hint says what the dot means now.
// Every hint starts with the tile's name and its key.
// The camera's streams come and go here by themselves.
Rectangle {
 Theme { id: theme }
 id: root
 // The main video to another display and back (was in the flight-screen menu, owner 2026-12-02).
 signal detachMainRequested()
 property bool mainDetached: false
 property bool canDetachMain: false
 signal openStreamSettings(var stream)
 signal arrangeOsd()
 signal openOsdSettings()
 signal openAudio()
 property bool osdArranging: false
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property color red: theme.bad
 implicitWidth: 64
 color: theme.surface2
 border.color: theme.surface2

 // Green: works; amber: a problem; red: none; transparent: switched off.
 function dotFor(stream, slot) {
  if (stream.kind === "main") return linkMonitor.lost ? root.red : (linkMonitor.held === true ? root.amber : root.green)
  if (slot < 0) return "transparent"
  if (stream.kind === "map" || stream.kind === "zone") return root.green
  var win = extraWindows.windows[slot] || {}
  return win.state === "playing" ? root.green : (win.state === "error" ? root.red : root.amber)
 }
 // The dot in words, for the hints.
 function dotWord(dot, works, problem, none) {
  if (Qt.colorEqual(dot, root.green)) return " Крапка зелена — " + works + "."
  if (Qt.colorEqual(dot, root.amber)) return " Крапка жовта — " + problem + "."
  if (Qt.colorEqual(dot, root.red)) return " Крапка червона — " + none + "."
  return ""
 }
 // M — the map's window on/off (Main.qml), like a click on its tile.
 function toggleMap() {
  var map = root.mapSource
  if (map.slot >= 0) extraWindows.close(map.slot)
  else if (extraWindows.openCount < 3) extraWindows.open(map.id)
 }
 function iconFor(kind) {
  // Owner decision (2026-12-02): every video stream, thermal included, has the same camera icon; the
  // number on the tile tells them apart. Only the map, the zone and the sound have their own icons.
  return kind === "map" || kind === "sound" || kind === "zone" ? kind : "main"
 }

 component Tile: Button {
  id: tile
  property string iconKind: "main"
  property string label: ""  // a short word instead of the icon (owner: «OSD» as text, not an eye)
  property int number: 0
  property bool on: false
  property bool muted: false
  property bool settings: true
  property color dot: "transparent"
  property string hint: ""
  signal settingsRequested()
  Layout.alignment: Qt.AlignHCenter
  implicitWidth: 50
  implicitHeight: 50
  padding: 0
  hoverEnabled: true
  opacity: enabled ? 1 : 0.4
  background: Rectangle {
   radius: 12
   color: tile.on ? theme.okTint : (tile.hovered ? theme.surface2 : theme.surface2)
   border.color: tile.on ? root.green : (tile.hovered ? theme.line : theme.hover)
   border.width: tile.on ? 1.5 : 1
  }
  contentItem: Item {
   Text {
    visible: tile.label !== ""
    anchors.centerIn: parent
    text: tile.label
    color: tile.on ? root.green : (tile.hovered ? root.fg : root.sub)
    font.pixelSize: 14; font.bold: true
    font.strikeout: tile.muted
   }
   SidebarIcon {
    visible: tile.label === ""
    anchors.centerIn: parent
    width: 26; height: 26
    kind: tile.iconKind
    muted: tile.muted
    color: tile.on ? root.green : (tile.hovered ? root.fg : root.sub)
   }
   Rectangle { // the source's number, the same as on its window
    visible: tile.number > 0
    anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 3
    width: 15; height: 15; radius: 5
    color: tile.on ? root.green : theme.hover
    Text { anchors.centerIn: parent; text: tile.number; color: tile.on ? theme.surface : root.fg; font.pixelSize: 10; font.bold: true }
   }
   Rectangle { // state dot
    visible: tile.dot.a > 0
    anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 4
    width: 8; height: 8; radius: 4
    color: tile.dot
    border.color: theme.surface2; border.width: 1
   }
   Button { // settings, only under the mouse
    objectName: "sideSettings"
    visible: tile.settings && (tile.hovered || hovered)
    anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 2
    width: 18; height: 18; padding: 0
    hoverEnabled: true
    background: Rectangle { radius: 9; color: parent.hovered ? theme.line : theme.pressed; border.color: theme.line }
    contentItem: Text { text: "⚙"; color: root.fg; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    onClicked: tile.settingsRequested()
   }
   TapHandler { acceptedButtons: Qt.RightButton; onTapped: if (tile.settings) tile.settingsRequested() }
  }
  HoverHint { text: tile.hint; delay: 500 }
 }

 readonly property var videoSources: extraWindows.sources.filter(function(x) { return x.kind !== "map" })
 readonly property var mapSource: extraWindows.sources.filter(function(x) { return x.kind === "map" })[0] || ({ id: "map", kind: "map", name: "Мапа", slot: -1 })
 // «Зона» sits in the bottom group with the map and the OSD (owner 2026-12-10): a switch, not a stream.
 readonly property var zoneSource: ({ id: "zone", kind: "zone", name: "Зона", slot: -1 })

 component SourceTile: Tile {
  id: sourceTile
  property var source: ({})
  // «Зона» is the camera's own window in the video (Uhiles 0.2.14+, owner 2026-12-10): the ONLY zoom window. The tile
  // switches it; when the camera cannot show it (older firmware, USB first, …) a click opens the ⚙ that says why.
  readonly property bool isZone: source.kind === "zone"
  readonly property bool onCamera: isZone && root.hasZone && root.zoneModel.available === true
  iconKind: root.iconFor(source.kind)
  number: source.number || 0
  on: isZone ? onCamera && root.zoneModel.enabled : source.slot >= 0
  enabled: isZone || on || extraWindows.openCount < 3
  muted: isZone && !onCamera
  dot: isZone ? (!on ? (root.hasZone && root.zoneModel.enabled && !onCamera ? root.red : "transparent") : (root.zoneModel.mode === "problem" ? root.amber : root.green))
              : root.dotFor(source, source.slot)
  // The map's ⚙ (owner 2026-12-10): its look — the base, layers over it, the dimming.
  settings: source.kind !== "map" || root.hasMapLook
  hint: isZone
        ? "Зона (Z). Збільшена ціль у куті відео: камера вирізає її з повної роздільності сенсора (є в записі й трансляції). Клік (ліва кнопка) на відео — захопити ціль, вікно відкривається; клік на ціль, на вікно або Esc — відпустити. Колесо над вікном — збільшення. "
          + (onCamera ? "Клік або Z — " + (root.zoneModel.enabled ? "вимкнути" : "увімкнути") + ". ⚙ — збільшення, розмір, кут." : "")
          + (root.zoneModel.message !== "" ? " " + root.zoneModel.message : "")
          + root.dotWord(dot, "зона працює", "камера не може показати зону зараз", "камера не показує зону")
        : (source.kind === "map" ? "Мапа (M). " : (source.number ? source.number + " · " : "") + (source.name || "") + ". ")
        + (source.slot >= 0 ? "Клік" + (source.kind === "map" ? " або M" : "") + " закриває" + (source.kind !== "map" ? ", потік стане на паузу." : ".")
                            : (enabled ? "Клік" + (source.kind === "map" ? " або M" : "") + " показує у вікні." : "Вже відкрито три вікна."))
        + (source.kind === "map" && root.hasMapLook ? " ⚙ — вигляд мапи: супутник чи схема, дороги, назви, затемнення." : "")
        + root.dotWord(dot, source.kind === "map" ? "мапу показано" : "відео йде", "чекаю відео", "відео немає")
  onClicked: isZone ? (onCamera ? root.zoneModel.toggle() : settingsRequested())
                    : (source.slot >= 0 ? extraWindows.close(source.slot) : extraWindows.open(source.id))
  onSettingsRequested: {
   if (isZone) {
    zonePopup.tileY = sourceTile.mapToItem(root, 0, 0).y
    zonePopup.open()
   } else if (source.kind === "map") {
    mapPopup.tileY = sourceTile.mapToItem(root, 0, 0).y
    mapPopup.open()
   } else root.openStreamSettings(source)
  }
 }

 // Top: the video streams — the main one, then the camera's others (only those it has now).
 Flickable {
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  anchors.bottom: bottomGroup.top
  anchors.topMargin: 7; anchors.bottomMargin: 7
  contentHeight: list.implicitHeight
  clip: true
  ColumnLayout {
   id: list
   width: parent.width
   spacing: 7
   Tile {
    objectName: "sideMain"
    on: true
    number: 1
    dot: root.dotFor({ kind: "main" }, 0)
    readonly property var stream: ({ id: extraWindows.mainId || streamWorkspace.state.primaryId || "", deviceId: extraWindows.mainDeviceId || "", name: extraWindows.mainName || "Кам 1", kind: "main", channel: 0 })
    hint: (root.mainDetached ? "Кам 1 — на іншому дисплеї. Клік — повернути на польотний екран. ⚙ — картинка."
          : (Qt.application.screens.length > 1 ? "Кам 1 — на великому екрані. Клік — перенести на інший дисплей. ⚙ — картинка (яскравість, контраст…)."
                                               : "Кам 1 — на великому екрані. ⚙ — картинка (яскравість, контраст…)."))
          + " F11 — на весь екран, F — вписати чи заповнити, 1…0 — пресети."
          + root.dotWord(dot, "відео йде", "відео йде з втратами, станція чекає цілого кадру", "відео немає")
    onClicked: if (root.mainDetached || (Qt.application.screens.length > 1 && root.canDetachMain)) root.detachMainRequested()
    onSettingsRequested: root.openStreamSettings(stream)
   }
   Repeater {
    model: root.videoSources
    delegate: SourceTile {
     required property var modelData
     objectName: "sideStream"
     source: modelData
    }
   }
   // A USB camera plugged into the drone's camera (our firmware): its picture small in the corner of the same
   // stream, composed on the camera. Shown only while one is plugged in (owner, 2026-12-07).
   Tile {
    id: usbTile
    objectName: "sideUsbPip"
    visible: root.hasPip && cameraPip.available
    label: "USB"
    on: root.hasPip && cameraPip.supported && cameraPip.enabled
    muted: root.hasPip && cameraPip.available && !cameraPip.supported
    dot: root.hasPip && cameraPip.active ? root.green : (on ? root.amber : "transparent")
    hint: !root.hasPip ? "" : cameraPip.usbName + " (U)" + (cameraPip.supported
          ? " — мала картинка в кутку відео. Клік або U — " + (cameraPip.enabled ? "сховати" : "показати") + ". ⚙ — поміняти місцями, розмір."
          : " — " + cameraPip.message) + root.dotWord(dot, "картинка є", "чекаю картинку з USB-камери", "картинки немає")
    onClicked: if (cameraPip.supported) cameraPip.toggle(); else pipPopup.open()
    onSettingsRequested: pipPopup.open()
   }
  }
 }

 // A side-panel menu beside its tile, moved up so its bottom stays on the screen (never above the top).
 function popupY(tileY, h) {
  var bottom = root.height - 6
  return Math.max(6, Math.min(tileY, bottom - h))
 }
 readonly property bool hasPip: typeof cameraPip !== "undefined" && cameraPip !== null
 readonly property bool hasZone: typeof cameraZone !== "undefined" && cameraZone !== null
 // The tiles' menus, for the flight screen's one «click outside / Esc closes» (FlightCatcher.qml).
 readonly property var menus: [zonePopup, pipPopup, mapPopup, targetPopup]
 readonly property var zoneModel: hasZone ? cameraZone : ({ enabled: false, active: false, message: "", zoom: 4, size: 30, place: "br", busy: false, info: "", autoZoom: true, autoZoomNow: true })

 // The zone composed on the camera: the same menu as the USB picture's (owner, 2026-12-10).
 Popup {
  id: zonePopup
  objectName: "zonePopup"
  // Closed by a click outside or Esc through Main.qml's flightCatcher (FlightCatcher.qml; owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  x: root.width + 6
  // Beside its tile, but always whole on the screen (owner 2.1.13: opened from the bottom tile it ran off the
  // screen, «Кут» cut off): moved up; a window too low for it scrolls (margins keep Qt's popup inside the window).
  property real tileY: 6
  y: root.popupY(tileY, height)
  margins: 6
  padding: 12
  width: 320
  readonly property bool can: root.hasZone && cameraZone.available && cameraZone.enabled && !cameraZone.busy
  // Opaque (owner 2.1.13: the FC OSD showed through the half see-through menu, it could not be read).
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: 12 }
  contentItem: Flickable {
   objectName: "zonePopupScroll"
   implicitHeight: zoneColumn.implicitHeight
   contentHeight: zoneColumn.implicitHeight
   clip: true
   boundsBehavior: Flickable.StopAtBounds
   ScrollBar.vertical: ScrollBar { policy: zonePopup.availableHeight < zoneColumn.implicitHeight - 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
  ColumnLayout {
   id: zoneColumn
   width: zonePopup.availableWidth
   spacing: 8
   Text { text: "Зона у відео"; color: root.fg; font.pixelSize: 14; font.bold: true }
   // No on/off switch here (owner 2026-12-10): a click on the «Зона» tile switches it.
   // «Збільшення: Авто» (owner 2026-12-10, default): the station picks it so the target takes about a third of the
   // window; the pilot's own zoom (this slider, the wheel, the remote) stops it until the next target.
   RowLayout {
    Layout.fillWidth: true
    Text {
     text: "Збільшення: ×" + zoomSlider.value.toLocaleString(Qt.locale("uk_UA"), "f", 1)
     color: root.fg; font.pixelSize: 12; Layout.fillWidth: true
    }
    Text { text: root.zoneModel.autoZoom ? "Авто" : "вручну"; color: root.sub; font.pixelSize: 12 }
    Switch {
     objectName: "zoneAutoZoom"
     palette.dark: theme.accent  // on looked like off (Basic style, our theme's greys)
     checked: root.zoneModel.autoZoom === true
     enabled: root.hasZone && cameraZone.available
     onToggled: cameraZone.setAutoZoom(checked)
    }
   }
   Text {
    objectName: "zoneAutoPaused"
    visible: root.zoneModel.autoZoom === true && root.zoneModel.autoZoomNow !== true
    text: "Ви змінили збільшення самі: «Авто» повернеться з новою ціллю."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Slider {
    id: zoomSlider
    objectName: "zoneZoom"
    from: 2; to: 6; stepSize: 0.5; snapMode: Slider.SnapAlways
    value: root.zoneModel.zoom
    enabled: zonePopup.can
    Layout.fillWidth: true
    onPressedChanged: if (!pressed) cameraZone.setZoom(value)
   }
   Text { text: "Розмір вікна: " + zoneSize.value + " %"; color: root.fg; font.pixelSize: 12 }
   Slider {
    id: zoneSize
    objectName: "zoneSize"
    from: 20; to: 50; stepSize: 5; snapMode: Slider.SnapAlways
    value: root.zoneModel.size
    enabled: zonePopup.can
    Layout.fillWidth: true
    onPressedChanged: if (!pressed) cameraZone.setSize(value)
   }
   Text { text: "Кут"; color: root.fg; font.pixelSize: 12 }
   RowLayout {
    spacing: 6
    Repeater {
     model: [{ key: "tl", text: "↖" }, { key: "tr", text: "↗" }, { key: "bl", text: "↙" }, { key: "br", text: "↘" }]
     Button {
      required property var modelData
      objectName: "zonePlace_" + modelData.key
      text: modelData.text
      implicitWidth: 44
      enabled: zonePopup.can
      highlighted: root.zoneModel.place === modelData.key
      onClicked: cameraZone.setPlace(modelData.key)
     }
    }
   }
   Text {
    text: "Вікно стоїть у цьому куті впритул до країв відео. Або перетягніть його в інший кут, коли розставляєте OSD."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    objectName: "zoneInfo"
    visible: text !== ""
    text: root.zoneModel.info
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    objectName: "zoneMessage"
    visible: text !== ""
    text: root.zoneModel.message
    color: root.amber; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    text: "Вікно є лише з ціллю: клік (ліва кнопка) на відео — захопити (вимкнену зону клік вмикає сам), станція тримає ціль сама; клік на іншу ціль — захопити її, на ту саму, на вікно або Esc — відпустити. Ціль зникла в кадрі — станція шукає її, скільки треба; вийшла з кадру — 2 с «ціль за кадром», потім відпускається. Колесо над вікном — збільшення. Z — увімкнути чи вимкнути зону. Вікно саме не рухається."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
  }
 }

 // The map's look (owner 2026-12-10): the base, what is drawn over it (each layer by itself), the dimming.
 // Kept by the station; every open map window follows it at once.
 readonly property bool hasMapLook: typeof mapTiles !== "undefined" && mapTiles !== null
 Popup {
  id: mapPopup
  objectName: "mapPopup"
  // Closed by a click outside or Esc through Main.qml's flightCatcher (FlightCatcher.qml; owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  x: root.width + 6
  property real tileY: 6
  y: root.popupY(tileY, height)
  margins: 6
  padding: 12
  width: 300
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: 12 }
  contentItem: ColumnLayout {
   spacing: 8
   Text { text: "Мапа"; color: root.fg; font.pixelSize: 14; font.bold: true }
   Text { text: "Основа"; color: root.fg; font.pixelSize: 12 }
   RowLayout {
    spacing: 6
    Layout.fillWidth: true
    Repeater {
     model: root.hasMapLook ? mapTiles.baseChoices : []
     Button {
      required property var modelData
      objectName: "mapBase_" + modelData.key
      text: modelData.name
      Layout.fillWidth: true
      highlighted: mapTiles.baseMap === modelData.key
      onClicked: mapTiles.setBaseMap(modelData.key)
      HoverHint { text: modelData.hint; delay: 500 }
     }
    }
   }
   Text { text: "Що показати на мапі"; color: root.fg; font.pixelSize: 12 }
   Repeater {
    model: root.hasMapLook ? mapTiles.layerChoices : []
    CheckBox {
     required property var modelData
     objectName: "mapLayer_" + modelData.key
     palette.windowText: root.fg  // readable on the dark menu
     text: modelData.name
     checked: mapTiles.layers.indexOf(modelData.key) >= 0
     onToggled: mapTiles.setLayer(modelData.key, checked)
     Layout.fillWidth: true
     HoverHint { text: modelData.hint; delay: 500 }
    }
   }
   Text {
    text: "Затемнення мапи: " + dimSlider.value + " %"
    color: root.fg; font.pixelSize: 12
    HoverHint { text: "Для польотів уночі: темнішає лише сама мапа, а дрон, його слід, дім і точки лишаються яскравими."; delay: 500 }
   }
   Slider {
    id: dimSlider
    objectName: "mapDim"
    from: 0; to: 70; stepSize: 5; snapMode: Slider.SnapAlways
    value: root.hasMapLook ? mapTiles.dim : 0
    Layout.fillWidth: true
    onMoved: mapTiles.setDim(value)
   }
   Text {
    text: "Діє одразу в усіх вікнах мапи; станція це запам’ятовує. Мапи — Esri; те, що вже бачили, лишається на цьому ПК."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
 }

 // The held target's box (owner 2026-12-11): capture on/off, shape, size as «a box N m at 40 m», opacity; a live
 // preview of a 1920 px wide video at its real size and enlarged. Kept by the station (targetLook).
 readonly property bool hasLook: typeof targetLook !== "undefined" && targetLook !== null
 Popup {
  id: targetPopup
  objectName: "targetPopup"
  // Closed by a click outside or Esc through Main.qml's flightCatcher (FlightCatcher.qml).
  closePolicy: Popup.NoAutoClose
  x: root.width + 6
  property real tileY: 6
  y: root.popupY(tileY, height)
  margins: 6
  padding: 12
  width: 330
  readonly property real videoWidth: 1920
  readonly property real px: root.hasLook ? Math.max(targetLook.minPx, targetLook.sideFraction * videoWidth) : 14
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: 12 }
  contentItem: Flickable {
   implicitHeight: targetColumn.implicitHeight
   contentHeight: targetColumn.implicitHeight
   clip: true
   boundsBehavior: Flickable.StopAtBounds
   ScrollBar.vertical: ScrollBar { policy: targetPopup.availableHeight < targetColumn.implicitHeight - 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
  ColumnLayout {
   id: targetColumn
   width: targetPopup.availableWidth
   spacing: 8
   RowLayout {
    Layout.fillWidth: true
    Text { text: "Захват цілі"; color: root.fg; font.pixelSize: 14; font.bold: true; Layout.fillWidth: true }
    Switch {
     objectName: "targetEnabled"
     palette.dark: theme.accent
     checked: root.hasLook && targetLook.enabled
     onToggled: targetLook.setEnabled(checked)
    }
   }
   Text {
    text: root.hasLook && targetLook.enabled ? "Клік (ліва кнопка) на відео захоплює ціль. T — вимкнути."
                                             : "Вимкнено: клік на відео нічого не захоплює. T — увімкнути."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   // Live preview: the same mark over a piece of a picture, as on a 1920 px wide video and three times larger.
   RowLayout {
    spacing: 6
    Layout.fillWidth: true
    Repeater {
     model: [{ k: 1, t: "як на екрані" }, { k: 3, t: "збільшено ×3" }]
     ColumnLayout {
      required property var modelData
      spacing: 2
      Layout.fillWidth: true
      Rectangle {
       objectName: "targetPreview" + modelData.k
       Layout.fillWidth: true
       Layout.preferredHeight: 84
       color: "#202020"; radius: 6; clip: true
       Image {
        // a 1920 px wide picture, enlarged k times round the target's spot
        source: "setup-field.jpg"
        fillMode: Image.Stretch
        width: targetPopup.videoWidth * modelData.k; height: width * 9 / 16
        x: parent.width / 2 - width * 0.47; y: parent.height / 2 - height * 0.37
        smooth: true
       }
       TargetMark {
        objectName: "targetPreviewMark" + modelData.k
        side: targetPopup.px * modelData.k
        x: (parent.width - side) / 2; y: (parent.height - side) / 2
        shape: root.hasLook ? targetLook.shape : "corners"
        markOpacity: root.hasLook ? targetLook.opacity / 100 : 0.6
       }
      }
      Text { text: modelData.t; color: root.sub; font.pixelSize: 10; Layout.alignment: Qt.AlignHCenter }
     }
    }
   }
   Text { text: "Форма"; color: root.fg; font.pixelSize: 12 }
   Flow {
    spacing: 6
    Layout.fillWidth: true
    Repeater {
     model: root.hasLook ? targetLook.shapeChoices : []
     Button {
      required property var modelData
      objectName: "targetShape_" + modelData.key
      text: modelData.name
      highlighted: targetLook.shape === modelData.key
      onClicked: targetLook.setShape(modelData.key)
     }
    }
   }
   Text {
    objectName: "targetSizeText"
    readonly property string m: root.hasLook ? targetLook.metres.toLocaleString(Qt.locale("uk_UA"), "f", targetLook.metres % 1 === 0 ? 0 : (targetLook.metres * 2 % 1 === 0 ? 1 : 2)) : "1"
    text: "Розмір: як ящик " + m + " м з 40 м · ≈" + Math.round(targetPopup.px) + " px на відео 1920"
    color: root.fg; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    HoverHint { text: "Рамка завжди одного розміру — не підлаштовується під предмет, щоб не закривати його. Розмір — як ящик стільки-то метрів з 40 м (об’єктив 120°); найменше 12 px."; delay: 500 }
   }
   RowLayout {
    spacing: 6
    Repeater {
     model: root.hasLook ? targetLook.presets : []
     Button {
      required property var modelData
      objectName: "targetPreset_" + String(modelData).replace(".", "_")
      text: modelData.toLocaleString(Qt.locale("uk_UA"), "f", modelData % 1 === 0 ? 0 : 1) + " м"
      implicitWidth: 54
      highlighted: Math.abs(targetLook.metres - modelData) < 0.001
      onClicked: targetLook.setMetres(modelData)
     }
    }
   }
   Slider {
    objectName: "targetMetres"
    from: root.hasLook ? targetLook.metresMin : 0.25; to: root.hasLook ? targetLook.metresMax : 8
    stepSize: 0.25; snapMode: Slider.SnapAlways
    value: root.hasLook ? targetLook.metres : 1
    Layout.fillWidth: true
    onMoved: targetLook.setMetres(value)
   }
   Text { text: "Прозорість рамки: " + (root.hasLook ? targetLook.opacity : 60) + " %"; color: root.fg; font.pixelSize: 12 }
   Slider {
    objectName: "targetOpacity"
    from: 20; to: 100; stepSize: 5; snapMode: Slider.SnapAlways
    value: root.hasLook ? targetLook.opacity : 60
    Layout.fillWidth: true
    onMoved: targetLook.setOpacity(value)
   }
   Button {
    objectName: "targetReset"
    text: "Як із заводу: кутики · 1 м · 60 %"
    Layout.fillWidth: true
    onClicked: targetLook.reset()
   }
   Text {
    text: "Зелена — ціль тримається; жовта — загубилась («шукаю…» або «ціль за кадром»). Станція це запам’ятовує."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
  }
 }

 Popup {
  id: pipPopup
  objectName: "pipPopup"
  // Closed by a click outside or Esc through Main.qml's flightCatcher (FlightCatcher.qml; owner 2.1.14).
  closePolicy: Popup.NoAutoClose
  x: root.width + 6
  y: root.popupY(usbTile.mapToItem(root, 0, 0).y, height)
  margins: 6
  padding: 12
  width: 300
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: 12 }
  contentItem: ColumnLayout {
   spacing: 8
   Text { text: root.hasPip ? cameraPip.usbName : ""; color: root.fg; font.pixelSize: 14; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
   Text { visible: text !== ""; text: root.hasPip ? cameraPip.usbInfo : ""; color: root.sub; font.pixelSize: 11 }
   Switch {
    objectName: "pipEnabled"
    palette.dark: theme.accent  // on looked like off (Basic style, our theme's greys)
    text: "Мала картинка в кутку відео"
    enabled: root.hasPip && cameraPip.supported && !cameraPip.busy
    checked: root.hasPip && cameraPip.enabled
    onToggled: cameraPip.setEnabled(checked)
   }
   Button {
    objectName: "pipSwap"
    text: root.hasPip && cameraPip.swapped ? "⇄ Повернути: дрон — великий" : "⇄ Поміняти місцями"
    enabled: root.hasPip && cameraPip.supported && cameraPip.enabled && !cameraPip.busy
    highlighted: root.hasPip && cameraPip.swapped
    Layout.fillWidth: true
    onClicked: cameraPip.swap()
   }
   Text { text: "Розмір малої картинки: " + sizeSlider.value + " %"; color: root.fg; font.pixelSize: 12 }
   Slider {
    id: sizeSlider
    objectName: "pipSize"
    from: 15; to: 50; stepSize: 5; snapMode: Slider.SnapAlways
    value: root.hasPip ? cameraPip.size : 30
    enabled: root.hasPip && cameraPip.supported && cameraPip.enabled && !cameraPip.busy
    Layout.fillWidth: true
    onPressedChanged: if (!pressed) cameraPip.setSize(value)
   }
   Text {
    objectName: "pipMessage"
    visible: text !== ""
    text: root.hasPip ? cameraPip.message : ""
    color: root.amber; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    text: "Картинку склеює сама камера: у відео один потік."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
 }

 // Bottom: sound, map, OSD.
 ColumnLayout {
  id: bottomGroup
  anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
  anchors.bottomMargin: 8
  spacing: 7
  Rectangle { Layout.alignment: Qt.AlignHCenter; Layout.preferredWidth: 34; Layout.preferredHeight: 1; color: theme.hover }
  // Sound from the camera's microphone: only once the camera sent some (Uhiles 0.2.8+). Click = on/off (S).
  Tile {
   objectName: "sideSound"
   visible: cameraAudio.available
   iconKind: "sound"
   on: !cameraAudio.muted
   muted: cameraAudio.muted
   dot: cameraAudio.playing ? root.green : (on ? root.amber : "transparent")
   hint: "Звук (S): " + cameraAudio.text + ". " + (cameraAudio.muted ? "Клік або S — увімкнути." : "Клік або S — вимкнути.") + " ⚙ — гучність."
         + root.dotWord(dot, "звук грає", "звук від камери не йде", "звуку немає")
   onClicked: cameraAudio.toggleMute()
   onSettingsRequested: root.openAudio()
  }
  SourceTile { objectName: "sideMap"; source: root.mapSource }
  SourceTile { objectName: "sideZone"; source: root.zoneSource }
  // Target capture on/off (owner 2026-12-11): off = a left click on the video captures nothing. ⚙ — the box's look.
  Tile {
   id: targetTile
   objectName: "sideTarget"
   visible: root.hasLook
   iconKind: "target"
   on: root.hasLook && targetLook.enabled
   dot: !on || !root.hasZone || !cameraZone.hasTarget ? "transparent" : (cameraZone.searching ? root.amber : root.green)
   hint: "Захват цілі (T): " + (on ? "увімкнено — клік (ліва кнопка) на відео захоплює ціль. Клік або T — вимкнути."
                                    : "вимкнено — клік на відео нічого не захоплює. Клік або T — увімкнути.")
         + " ⚙ — форма, розмір і прозорість рамки."
         + root.dotWord(dot, "ціль тримається", "ціль загубилась, шукаю", "")
   onClicked: targetLook.toggle()
   onSettingsRequested: {
    targetPopup.tileY = targetTile.mapToItem(root, 0, 0).y
    targetPopup.open()
   }
  }
  // OSD: shown or hidden (O); ⚙ — all the OSD settings.
  Tile {
   objectName: "sideOsd"
   label: "OSD"
   on: station.osdEnabled
   muted: !station.osdEnabled
   hint: "OSD (O): " + (station.osdEnabled ? "показано. Клік або O — сховати." : "сховано. Клік або O — показати.") + " ⚙ — налаштування OSD."
   onClicked: station.setOSDEnabled(!station.osdEnabled)
   onSettingsRequested: root.openOsdSettings()
  }
  // Arranging the OSD right on the flight screen.
  Tile {
   objectName: "sideOsdArrange"
   iconKind: "move"
   settings: false
   on: root.osdArranging
   hint: "Розставити OSD (P): " + (root.osdArranging ? "розставляєте зараз. Клік або P — готово." : "перетягуйте елементи OSD прямо на польотному екрані. Клік або P — почати.")
   onClicked: root.arrangeOsd()
  }
  Tile {
   objectName: "sideLandingZone"
   iconKind: "landing"
   settings: false
   on: landingZoneRuntime.enabled
   hint: "Імовірна зона приземлення (L): " + (landingZoneRuntime.enabled ? "увімкнено. Клік або L — вимкнути" : "вимкнено. Клік або L — увімкнути")
         + ". Показує приблизну область, де може опинитися дрон у разі втрати тяги. Не впливає на керування дроном."
   onClicked: landingZoneRuntime.toggle()
  }
 }
}
