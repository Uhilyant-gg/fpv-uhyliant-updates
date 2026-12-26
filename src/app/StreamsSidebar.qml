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
// red — none (no video, the camera cannot); blue — the station restarts the camera; no dot — switched off. The hint says what the dot means now.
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
 signal openOsdSettings()
 signal openAudio()
 // Another station of the group flies the camera (owner 2026-12-11): no video comes here, the camera's own tiles
 // (target capture, USB picture) are that station's; the reason why.
 property string readOnlyWhy: ""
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
  // The station's own camera reboot: blue as everywhere (it comes back by itself), never the red of a lost link.
  if (stream.kind === "main" && linkMonitor.rebooting === true) return theme.busy
  if (stream.kind === "main") return linkMonitor.lost ? root.red : (linkMonitor.held === true ? root.amber : root.green)
  if (slot < 0) return "transparent"
  if (stream.kind === "map") return root.green
  var win = extraWindows.windows[slot] || {}
  return win.state === "playing" ? root.green : (win.state === "error" ? root.red : root.amber)
 }
 // The dot in words, for the hints.
 function dotWord(dot, works, problem, none) {
  if (Qt.colorEqual(dot, root.green)) return " Крапка зелена — " + works + "."
  if (Qt.colorEqual(dot, root.amber)) return " Крапка жовта — " + problem + "."
  if (Qt.colorEqual(dot, theme.busy)) return " Крапка синя — камера перезапускається, відео повернеться саме."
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
  // number on the tile tells them apart. Only the map and the sound have their own icons.
  return kind === "map" || kind === "sound" ? kind : "main"
 }

 component Tile: Button {
  id: tile
  focusPolicy: Qt.NoFocus  // the space bar never presses the last clicked tile again
  property string iconKind: "main"
  property string label: ""  // a short word instead of the icon (owner: «OSD» as text, not an eye)
  property int number: 0
  property string mark: ""  // a small word beside the number: «USB» on camera 2 (owner 2026-12-16)
  property bool on: false
  property bool muted: false
  property bool settings: true
  property color dot: "transparent"
  property string hint: ""
  property string badge: ""  // a tiny word under the icon: the radio switch's position now («вгору»)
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
   PlainText {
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
    id: numberBadge
    visible: tile.number > 0
    anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 3
    width: 15; height: 15; radius: 5
    color: tile.on ? root.green : theme.hover
    PlainText { anchors.centerIn: parent; text: tile.number; color: tile.on ? theme.surface : root.fg; font.pixelSize: 10; font.bold: true }
   }
   Rectangle {
    objectName: "tileMark"
    visible: tile.mark !== ""
    anchors.right: numberBadge.left; anchors.rightMargin: 2; anchors.verticalCenter: numberBadge.verticalCenter
    width: markText.implicitWidth + 6; height: 13; radius: 4
    color: theme.cam2Line
    PlainText { id: markText; anchors.centerIn: parent; text: tile.mark; color: "#ffffff"; font.pixelSize: 8; font.bold: true }
   }
   PlainText {
    objectName: "tileBadge"
    visible: tile.badge !== ""
    anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 2
    text: tile.badge; color: theme.accent; font.pixelSize: 9; font.bold: true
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
    focusPolicy: Qt.NoFocus
    visible: tile.settings && (tile.hovered || hovered)
    anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 2
    width: 18; height: 18; padding: 0
    hoverEnabled: true
    background: Rectangle { radius: 9; color: parent.hovered ? theme.line : theme.pressed; border.color: theme.line }
    contentItem: PlainText { text: "⚙"; color: root.fg; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    onClicked: tile.settingsRequested()
   }
   TapHandler { acceptedButtons: Qt.RightButton; onTapped: if (tile.settings) tile.settingsRequested() }
  }
  HoverHint { text: tile.hint; delay: 500 }
 }

 readonly property var videoSources: extraWindows.sources.filter(function(x) { return x.kind !== "map" })
 readonly property var mapSource: extraWindows.sources.filter(function(x) { return x.kind === "map" })[0] || ({ id: "map", kind: "map", name: "Мапа", slot: -1 })

 component SourceTile: Tile {
  id: sourceTile
  property var source: ({})
  iconKind: root.iconFor(source.kind)
  number: source.number || 0
  mark: source.id === "uh-thermal" ? "USB" : ""
  // Camera 2 the drone had is not there now (owner 2026-12-23): its button stays in its place, dimmed, the reason in
  // its hint and in its window.
  readonly property bool lost: source.lost === true
  opacity: lost ? 0.5 : 1
  // Green = the camera sends this stream now (owner 2026-12-16, «якщо значок не зелений, то потік камера не надсилає»):
  // a closed window's stream is not sent, to save traffic; «Камера 2 · USB» also says why it does not.
  on: source.kind === "map" ? source.slot >= 0 : source.sending === true
  enabled: source.slot >= 0 || extraWindows.openCount < 3
  dot: root.dotFor(source, source.slot)
  // The map's ⚙ (owner 2026-12-10): its look — the base, layers over it, the dimming.
  settings: source.kind !== "map" || root.hasMapLook
  hint: (source.kind === "map" ? "Мапа (M). " : (source.number ? source.number + " · " : "") + (source.name || "") + ". ")
        + (source.why ? source.why.charAt(0).toUpperCase() + source.why.slice(1) + ". " : "")
        + (lost ? (source.slot >= 0 ? "Клік або U закриває вікно." : "Клік або U показує вікно; відео з’явиться саме, коли камера 2 повернеться.")
           : source.slot >= 0 ? "Клік" + (source.kind === "map" ? " або M" : (source.kind === "thermal" ? " або U" : "")) + " закриває" + (source.kind !== "map" ? ", камера перестане його надсилати." : ".")
                            : (enabled ? "Клік" + (source.kind === "map" ? " або M" : (source.kind === "thermal" ? " або U" : "")) + " показує у вікні" + (source.kind !== "map" ? ", камера почне надсилати." : ".") : "Вже відкрито три вікна."))
        + (source.kind === "thermal" && !lost ? " Shift+U — поміняти з камерою 1. ⚙ — пресет, назва." : "")
        + (source.kind === "map" && root.hasMapLook ? " ⚙ — вигляд мапи: супутник чи схема, шари, слід дрона, яскравість." : "")
        + root.dotWord(dot, source.kind === "map" ? "мапу показано" : "відео йде", "чекаю відео", "відео немає")
  onClicked: source.slot >= 0 ? extraWindows.close(source.slot) : extraWindows.open(source.id)
  onSettingsRequested: {
   if (source.kind === "map") {
    mapPopup.tileY = sourceTile.mapToItem(root, 0, 0).y
    mapPopup.open()
   } else {
    root.anchorAt(sourceTile)
    root.openStreamSettings(source)
   }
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
    id: mainTile
    objectName: "sideMain"
    on: true
    number: 1
    dot: root.readOnlyWhy !== "" ? "transparent" : root.dotFor({ kind: "main" }, 0)
    readonly property var stream: ({ id: extraWindows.mainId || streamWorkspace.state.primaryId || "", deviceId: extraWindows.mainDeviceId || "", name: extraWindows.mainName || "Кам 1", kind: "main", channel: 0 })
    hint: root.readOnlyWhy !== "" ? "Кам 1 — лише перегляд: відео з камери йде лише станції, що керує. " + root.readOnlyWhy : ((root.mainDetached ? "Кам 1 — на іншому дисплеї. Клік — повернути на польотний екран. ⚙ — картинка."
          : (Qt.application.screens.length > 1 ? "Кам 1 — на великому екрані. Клік — перенести на інший дисплей. ⚙ — картинка (яскравість, контраст…)."
                                               : "Кам 1 — на великому екрані. ⚙ — картинка (яскравість, контраст…)."))
          + " F11 — на весь екран, F — вписати чи заповнити, 1…0 — пресети."
          + root.dotWord(dot, "відео йде", "відео йде з втратами, станція чекає цілого кадру", "відео немає"))
    onClicked: if (root.mainDetached || (Qt.application.screens.length > 1 && root.canDetachMain)) root.detachMainRequested()
    onSettingsRequested: {
     root.anchorAt(mainTile)
     root.openStreamSettings(stream)
    }
   }
   Repeater {
    model: root.videoSources
    delegate: SourceTile {
     required property var modelData
     objectName: "sideStream"
     source: modelData
    }
   }
  }
 }

 // A side-panel menu beside its tile, moved up so its bottom stays on the screen (never above the top).
 function popupY(tileY, h) {
  var bottom = root.height - 6
  return Math.max(6, Math.min(tileY, bottom - h))
 }
 // Where the tile whose ⚙ opened a window of Main.qml («Картинка», «Звук з камери») stands, in this panel: that window
 // opens beside its tile, not at the top of the screen (owner 2026-12-16: «вікно звуку чомусь вгорі відкривається»).
 property real anchorTop: 6
 property real anchorBottom: 6
 function anchorAt(item) {
  var at = item.mapToItem(root, 0, 0).y
  root.anchorTop = at
  root.anchorBottom = at + item.height
 }
 readonly property bool hasZone: typeof cameraZone !== "undefined" && cameraZone !== null
 // The tiles' menus, for the flight screen's one «click outside / Esc closes» (FlightCatcher.qml).
 readonly property var menus: [mapPopup, targetPopup]

 // The map's look (owner 2026-12-10): the base, what is drawn over it (each layer by itself), the dimming.
 // Kept by the station; every open map window follows it at once.
 readonly property bool hasMapLook: typeof mapTiles !== "undefined" && mapTiles !== null
 // Owner 2026-12-21: «Основа» as a segment, layers and data as switches, the dimming as «Яскравість мапи».
 component Segment: Button {
  id: seg
  property bool picked: false
  Layout.fillWidth: true
  padding: 6
  contentItem: PlainText { text: seg.text; color: seg.picked ? theme.accent : root.fg; font.pixelSize: 12; font.bold: seg.picked; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
  background: Rectangle {
   radius: 8
   color: seg.picked ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16) : theme.hover
   border.color: seg.picked ? theme.accent : theme.lineStrong
   border.width: seg.picked ? 2 : 1
  }
 }
 component MapSwitch: RowLayout {
  id: sw
  property alias text: swText.text
  property alias checked: swSwitch.checked
  property alias switchName: swSwitch.objectName
  property string hint: ""
  signal toggled(bool on)
  Layout.fillWidth: true
  PlainText { id: swText; color: root.fg; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap
   HoverHint { text: sw.hint; delay: 500 } }
  Switch {
   id: swSwitch
   palette.dark: theme.accent  // on looked like off (Basic style, our theme's greys)
   onToggled: sw.toggled(checked)
  }
 }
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
  width: 340
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: 12 }
  contentItem: Flickable {
   objectName: "mapPopupScroll"
   implicitHeight: mapColumn.implicitHeight
   contentHeight: mapColumn.implicitHeight
   clip: true
   boundsBehavior: Flickable.StopAtBounds
   ScrollBar.vertical: ScrollBar { policy: mapPopup.availableHeight < mapColumn.implicitHeight - 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
  ColumnLayout {
   id: mapColumn
   width: mapPopup.availableWidth
   spacing: 8
   PlainText { text: "Мапа"; color: root.fg; font.pixelSize: 14; font.bold: true }
   RowLayout {
    spacing: 6
    Layout.fillWidth: true
    Repeater {
     model: root.hasMapLook ? mapTiles.baseChoices : []
     Segment {
      required property var modelData
      objectName: "mapBase_" + modelData.key
      text: modelData.name
      picked: mapTiles.baseMap === modelData.key
      highlighted: picked
      onClicked: mapTiles.setBaseMap(modelData.key)
      HoverHint { text: modelData.hint; delay: 500 }
     }
    }
   }
   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.hover }
   PlainText { text: "Шари мапи"; color: root.fg; font.pixelSize: 12; font.bold: true }
   Repeater {
    model: root.hasMapLook ? mapTiles.layerChoices : []
    MapSwitch {
     required property var modelData
     switchName: "mapLayer_" + modelData.key
     text: modelData.name
     hint: modelData.hint
     checked: mapTiles.layers.indexOf(modelData.key) >= 0
     onToggled: (on) => mapTiles.setLayer(modelData.key, on)
    }
   }
   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.hover }
   PlainText { text: "Дані польоту"; color: root.fg; font.pixelSize: 12; font.bold: true }
   MapSwitch {
    switchName: "mapTrail"
    text: "Слід дрона"
    hint: "Лінія, якою летів дрон: за GPS станції; без GPS-фіксації порожня."
    checked: root.hasMapLook && mapTiles.showTrail
    onToggled: (on) => mapTiles.setShowTrail(on)
   }
   RowLayout {
    spacing: 6
    Layout.fillWidth: true
    enabled: root.hasMapLook && mapTiles.showTrail
    opacity: enabled ? 1 : 0.5
    Repeater {
     model: [{ minutes: 2, name: "2 хв" }, { minutes: 10, name: "10 хв" }, { minutes: 0, name: "Весь політ" }]
     Segment {
      required property var modelData
      objectName: "mapTrailLen_" + modelData.minutes
      text: modelData.name
      picked: root.hasMapLook && mapTiles.trailMinutes === modelData.minutes
      highlighted: picked
      onClicked: mapTiles.setTrailMinutes(modelData.minutes)
     }
    }
   }
   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.hover }
   PlainText { text: "Додатково"; color: root.fg; font.pixelSize: 12; font.bold: true }
   MapSwitch {
    switchName: "mapObstacles"
    text: "Лінії електропередач і перешкоди"
    hint: "Лінії електропередач, щогли, вишки й димарі з OpenStreetMap. Потрібен інтернет; побачене лишається на ПК. Видно, коли мапа наближена."
    checked: root.hasMapLook && mapTiles.overlays.showObstacles
    onToggled: (on) => mapTiles.overlays.setShowObstacles(on)
   }
   PlainText { text: "Потрібен інтернет"; color: root.sub; font.pixelSize: 11; Layout.fillWidth: true }
   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.hover }
   PlainText { text: "Погода · збільшує трафік"; color: root.fg; font.pixelSize: 12; font.bold: true }
   Repeater {
    model: [{ key: "rain", name: "Опади" }, { key: "cloud", name: "Хмарність" }, { key: "wind", name: "Вітер" }]
    MapSwitch {
     required property var modelData
     switchName: "mapWeather_" + modelData.key
     text: modelData.name
     hint: "Дані Open-Meteo, оновлюються раз на 30 хв. Потрібен інтернет; без нього шар порожній."
     checked: root.hasMapLook && (modelData.key === "rain" ? mapTiles.overlays.showRain : (modelData.key === "cloud" ? mapTiles.overlays.showCloud : mapTiles.overlays.showWind))
     onToggled: (on) => mapTiles.overlays.setWeather(modelData.key, on)
    }
   }
   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.hover }
   RowLayout {
    Layout.fillWidth: true
    PlainText {
     text: "Яскравість мапи: " + brightSlider.value + " %"
     color: root.fg; font.pixelSize: 12; Layout.fillWidth: true
     HoverHint { text: "Для польотів уночі: темнішає лише сама мапа, а дрон, його слід, дім і точки лишаються яскравими."; delay: 500 }
    }
    Button {
     objectName: "mapBrightnessReset"
     text: "Скинути"
     flat: true
     contentItem: PlainText { text: parent.text; color: parent.enabled ? theme.accent : root.sub; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
     enabled: root.hasMapLook && mapTiles.brightness !== 100
     onClicked: mapTiles.setBrightness(100)
    }
   }
   Slider {
    id: brightSlider
    objectName: "mapBrightness"
    from: 30; to: 100; stepSize: 5; snapMode: Slider.SnapAlways
    value: root.hasMapLook ? mapTiles.brightness : 100
    Layout.fillWidth: true
    onMoved: mapTiles.setBrightness(value)
   }
   PlainText {
    text: "Діє в усіх вікнах мапи. Мапи Esri, перешкоди OpenStreetMap, погода Open-Meteo."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
  }
  }
 }

 // «Захват цілі» ⚙ (owner 2026-12-11; «Зона» removed 2026-12-16): capture on/off, «Що робить захват» (a followed
 // target or a fixed point on the screen, for the mouse and the radio alike, changeable in flight), then the held
 // target's frame — shape, colour, size (a slider: «ящик N м з 40 м»), opacity. No preview (owner: «живий перегляд не
 // потрібно»): a change shows on the video at once. Kept by the station (targetLook).
 readonly property bool hasLook: typeof targetLook !== "undefined" && targetLook !== null
 Popup {
  id: targetPopup
  objectName: "targetPopup"
  // Closed by a click outside or Esc through Main.qml's flightCatcher (FlightCatcher.qml).
  closePolicy: Popup.NoAutoClose
  x: root.width + 6
  // Beside its tile, but always whole on the screen (moved up; a window too low for it scrolls).
  property real tileY: 6
  y: root.popupY(tileY, height)
  margins: 6
  padding: 12
  width: 340
  readonly property real videoWidth: 1920
  readonly property real px: root.hasLook ? Math.max(targetLook.minPx, targetLook.sideFraction * videoWidth) : 14
   // Opaque (owner 2.1.13: the FC OSD showed through a half see-through menu).
  background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: 12 }
  contentItem: Flickable {
   objectName: "targetPopupScroll"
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
    PlainText { text: "Супровід об’єкта"; color: root.fg; font.pixelSize: 14; font.bold: true; Layout.fillWidth: true }
    Switch {
     objectName: "targetEnabled"
     palette.dark: theme.accent  // on looked like off (Basic style, our theme's greys)
     checked: root.hasLook && targetLook.enabled
     onToggled: targetLook.setEnabled(checked)
    }
   }
   PlainText {
    objectName: "targetHelp"
    text: root.hasLook && targetLook.enabled
          ? "Права кнопка миші на об’єкті у відео — станція веде його, також коли він рухається; ще раз права кнопка або Esc — відпустити. Рух тумблера на пульті перемагає мишу. T — вимкнути."
          : "Вимкнено: клік на відео нічого не бере на супровід. T — увімкнути."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }

   // --- what a capture does (owner 2026-12-16) ---
   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.hover }
   PlainText { text: "Що робить супровід"; color: root.fg; font.pixelSize: 12; font.bold: true }
   Repeater {
    model: root.hasLook ? targetLook.modeChoices : []
    RadioButton {
     required property var modelData
     objectName: "targetMode_" + modelData.key
     palette.windowText: root.fg  // readable on the dark menu
     text: modelData.name
     checked: targetLook.mode === modelData.key
     onToggled: if (checked) targetLook.setMode(modelData.key)
     Layout.fillWidth: true
    }
   }
   PlainText {
    objectName: "targetModeHint"
    text: {
     if (!root.hasLook) return ""
     var all = targetLook.modeChoices
     for (var i = 0; i < all.length; i++)
      if (all[i].key === targetLook.mode) return all[i].hint
     return ""
    }
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   PlainText {
    objectName: "targetInfo"
    visible: text !== ""
    text: root.hasZone ? cameraZone.info : ""
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }

   // --- the held target's mark ---
   Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.hover }
   PlainText { text: "Рамка об’єкта"; color: root.fg; font.pixelSize: 12; font.bold: true }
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
   RowLayout {
    spacing: 8
    PlainText { text: "Колір"; color: root.fg; font.pixelSize: 12; Layout.rightMargin: 4 }
    Repeater {
     model: root.hasLook ? targetLook.colourChoices : []
     // a round swatch; the chosen one has a ring (as the OSD's colour rows)
     Rectangle {
      required property var modelData
      objectName: "targetColour_" + modelData.key
      readonly property bool chosen: targetLook.colour === modelData.key
      width: 26; height: 26; radius: 13
      color: "transparent"
      border.color: chosen ? theme.accent : theme.line
      border.width: chosen ? 2 : 1
      Rectangle { anchors.centerIn: parent; width: 16; height: 16; radius: 8; color: modelData.hex }
      TapHandler { onTapped: targetLook.setColour(modelData.key) }
      HoverHint { text: modelData.name; delay: 400 }
     }
    }
   }
   PlainText {
    objectName: "targetSizeText"
    readonly property string m: root.hasLook ? targetLook.metres.toLocaleString(Qt.locale("uk_UA"), "f", targetLook.metres % 1 === 0 ? 0 : (targetLook.metres * 2 % 1 === 0 ? 1 : 2)) : "1"
    text: "Розмір: як ящик " + m + " м з 40 м · ≈" + Math.round(targetPopup.px) + " px на відео 1920"
    color: root.fg; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
    HoverHint { text: "Рамка завжди одного розміру — не підлаштовується під предмет, щоб не закривати його. Розмір — як ящик стільки-то метрів з 40 м (об’єктив 120°); найменше 12 px."; delay: 500 }
   }
   Slider {
    objectName: "targetMetres"
    from: root.hasLook ? targetLook.metresMin : 0.25; to: root.hasLook ? targetLook.metresMax : 8
    stepSize: 0.25; snapMode: Slider.SnapAlways
    value: root.hasLook ? targetLook.metres : 1
    Layout.fillWidth: true
    onMoved: targetLook.setMetres(value)
   }
   PlainText { text: "Прозорість рамки: " + (root.hasLook ? targetLook.opacity : 60) + " %"; color: root.fg; font.pixelSize: 12 }
   Slider {
    objectName: "targetOpacity"
    from: 20; to: 100; stepSize: 5; snapMode: Slider.SnapAlways
    value: root.hasLook ? targetLook.opacity : 60
    Layout.fillWidth: true
    onMoved: targetLook.setOpacity(value)
   }
   PlainText {
    text: "Загубився об’єкт — рамка жовта. Станція це все запам’ятовує."
    color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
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
   id: soundTile
   objectName: "sideSound"
   visible: cameraAudio.available
   iconKind: "sound"
   on: !cameraAudio.muted
   muted: cameraAudio.muted
   dot: cameraAudio.playing ? root.green : (on ? root.amber : "transparent")
   hint: "Звук (S): " + cameraAudio.text + ". " + (cameraAudio.muted ? "Клік або S — увімкнути." : "Клік або S — вимкнути.") + " ⚙ — гучність."
         + root.dotWord(dot, "звук грає", "звук від камери не йде", "звуку немає")
   onClicked: cameraAudio.toggleMute()
   onSettingsRequested: {
    root.anchorAt(soundTile)
    root.openAudio()
   }
  }
  SourceTile { objectName: "sideMap"; source: root.mapSource }
  // Target capture on/off (owner 2026-12-11): off = a right click on the video captures nothing. Its ⚙ — what a capture
  // does (the mode «Вести об'єкт» / «Точка на екрані») and the frame's look.
  Tile {
   id: targetTile
   objectName: "sideTarget"
   visible: root.hasLook && root.readOnlyWhy === ""
   iconKind: "target"
   on: root.hasLook && targetLook.enabled
   dot: !on || !root.hasZone || !cameraZone.hasTarget ? "transparent" : (cameraZone.searching ? root.amber : root.green)
   // The radio's capture switch (owner 2026-12-15): its position now, «посередині · захват», on the tile and in the hint.
   readonly property string radio: typeof controllerActions !== "undefined" && controllerActions ? controllerActions.targetPosition : ""
   readonly property string radioShort: radio.indexOf("·") >= 0 ? radio.split("·")[0].trim() : radio
   badge: radioShort
   hint: (radio !== "" ? "Тумблер на пульті: " + radio + ". " : "") + "Супровід об’єкта (T): " + (on ? "увімкнено — права кнопка миші на відео бере об’єкт на супровід (станція веде його, також коли він рухається), ще раз — відпускає. Клік або T — вимкнути."
                                    : "вимкнено — клік на відео нічого не бере на супровід. Клік або T — увімкнути.")
         + " Тумблер на пульті (три положення, «Пульт»): середина — взяти на супровід об’єкт під прицілом, вгору — відпустити (супровід вимкнено), вниз — нічого не змінює. Права кнопка миші працює в будь-якому положенні; кожен рух тумблера перемагає останній клік."
         + " ⚙ — що робить супровід (вести об’єкт чи точка на екрані), рамка об’єкта: форма, колір, розмір, прозорість."
         + root.dotWord(dot, "об’єкт на супроводі", "об’єкт загубився, шукаю", "")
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
