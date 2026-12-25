import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Archived cameras: restore them to the home screen, or delete them for good. Built for many cameras (owner,
// 2026-12-05, option «А»): a counter, search by name or ID, a filter, one compact row per camera (newest first),
// a click unfolds the details, checkboxes act on several at once. The window keeps its size; the list scrolls.
Popup {
 Theme { id: theme }
 id: root
 objectName: "archiveDialog"
 property string confirmId: ""
 // A lost camera is taken back only after a question (owner, 2026-12-05): it may have been changed.
 property string restoreId: ""
 property string openId: ""
 // "all" / "lost" / "manual"
 // The filter as the pilot left it (owner, 2026-12-08); the search text is not kept.
 property string filter: "all"
 // Read once, not bound: writing the pilot's choice back would change the binding it came from (a binding loop).
 Component.onCompleted: if (typeof uiPreferences !== "undefined" && uiPreferences && ["all", "lost", "manual"].indexOf(uiPreferences.ui.archiveFilter) >= 0) filter = uiPreferences.ui.archiveFilter
 property string query: ""
 // id → true; only the rows shown count («what you see is what you act on»).
 property var selected: ({})
 // "" / "restore" / "delete": the one confirmation for the selected cameras.
 property string bulk: ""
 // archivedItems says when to read, archivedList() is the list itself, read once (devices.py says why).
 readonly property var allItems: devicesModel.archivedItems.length ? devicesModel.archivedList() : []
 readonly property int lostTotal: allItems.filter(function (x) { return x.lost }).length
 readonly property var shown: {
  var q = root.query.trim().toLowerCase()
  var f = root.filter
  return root.allItems.filter(function (x) {
   if (f === "lost" && !x.lost) return false
   if (f === "manual" && x.lost) return false
   if (!q) return true
   return String(x.displayName || "").toLowerCase().indexOf(q) >= 0
     || String(x.code || "").toLowerCase().indexOf(q) >= 0
     || String(x.id || "").toLowerCase().indexOf(q) >= 0
  })
 }
 readonly property var selectedItems: shown.filter(function (x) { return !!root.selected[x.id] })
 readonly property int selectedLost: selectedItems.filter(function (x) { return x.lost }).length
 readonly property bool allShownSelected: shown.length > 0 && selectedItems.length === shown.length
 property color fg: theme.text
 property color sub: theme.textDim
 property color red: theme.bad
 modal: true
 // A click outside or Esc closes it (owner 2.1.14), not while «Повернути / Видалити?» waits: only its buttons then.
 focus: true
 closePolicy: confirmId !== "" || restoreId !== "" || bulk !== "" ? Popup.NoAutoClose : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
 padding: 16
 width: Math.min(780, parent ? parent.width - 40 : 780)
 height: Math.min(620, parent ? parent.height - 48 : 620)
 anchors.centerIn: parent
 background: Rectangle { color: theme.surface; border.color: theme.accent; radius: 12 }
 onClosed: { confirmId = ""; restoreId = ""; bulk = ""; selected = ({}) }
 // A small checkbox in the station's colours (the default one is a black square on the dark theme).
 component Tick: CheckBox {
  id: tick
  padding: 0
  spacing: 8
  indicator: Rectangle {
   x: tick.leftPadding; y: (tick.height - height) / 2
   width: 18; height: 18; radius: 4
   color: tick.checked ? theme.accent : theme.surface
   border.color: tick.checked ? theme.accent : theme.lineStrong
   PlainText { anchors.centerIn: parent; visible: tick.checked; text: "✓"; color: theme.onAccent; font.pixelSize: 13; font.bold: true }
  }
  contentItem: PlainText { leftPadding: tick.text ? 18 + tick.spacing : 18; text: tick.text; color: theme.text; font.pixelSize: 13; verticalAlignment: Text.AlignVCenter }
 }
 onFilterChanged: { bulk = ""; if (typeof uiPreferences !== "undefined" && uiPreferences) uiPreferences.remember("archiveFilter", filter) }
 onQueryChanged: bulk = ""

 function toggle(id) {
  var next = Object.assign({}, selected)
  if (next[id]) delete next[id]
  else next[id] = true
  selected = next
  bulk = ""
 }
 function selectShown(on) {
  var next = {}
  if (on) shown.forEach(function (x) { next[x.id] = true })
  selected = next
  bulk = ""
 }
 function ids(items) { return items.map(function (x) { return x.id }) }
 function rotateLost(items) {
  if (typeof cameraPasswords === "undefined" || cameraPasswords === null) return
  items.forEach(function (x) { if (x.lost) cameraPasswords.rotate(x.id) })
 }
 function restoreSelected() {
  var items = selectedItems.slice()
  devicesModel.restoreMany(ids(items))
  rotateLost(items)
  selected = ({}); bulk = ""
 }
 function deleteSelected() {
  devicesModel.deleteManyArchived(ids(selectedItems))
  selected = ({}); bulk = ""
 }
 function whenOf(item) { return (item.archiveInfo || {}).at || item.archivedAt || 0 }
 function shortWhen(item) {
  var s = whenOf(item)
  return s ? new Date(s * 1000).toLocaleString(Qt.locale("uk_UA"), "dd.MM.yy HH:mm") : ""
 }
 // Who moved it, from which PC and when (owner, 2026-12-05).
 function whoText(item) {
  var info = item.archiveInfo || {}
  var s = whenOf(item)
  var when = s ? new Date(s * 1000).toLocaleString(Qt.locale("uk_UA"), "d MMMM yyyy, HH:mm") : ""
  var parts = [(item.lost ? "Втрачено" : "В архіві") + (when ? " " + when : "")]
  if (info.by) parts.push(info.by)
  if (info.pc) parts.push("ПК «" + info.pc + "»")
  return parts.join(" · ")
 }
 function positionText(item) {
  var p = (item.archiveInfo || {}).position || {}
  if (!p.mgrs) return item.lost ? "Остання точка дрона невідома (не було GPS)" : ""
  return "Остання точка: " + p.mgrs + (p.ageS > 0 ? " (за " + p.ageS + " с до натискання)" : "")
 }
 function accessText(item) {
  return item.lost && typeof cameraLost !== "undefined" && cameraLost !== null ? cameraLost.accessText(item.id) : ""
 }

 contentItem: ColumnLayout {
  spacing: 10
  RowLayout {
   Layout.fillWidth: true
   spacing: 12
   PlainText { text: "Архів пристроїв"; color: root.fg; font.pixelSize: 18; font.bold: true }
   PlainText { objectName: "archiveCount"; text: "У архіві: " + root.allItems.length; color: root.sub; font.pixelSize: 14; Layout.fillWidth: true }
   CloseButton { objectName: "archiveClose"; onClicked: root.close() }
  }
  PlainText {
   Layout.fillWidth: true
   wrapMode: Text.WordWrap
   color: root.sub
   font.pixelSize: 12
   text: "Камери в архіві не показуються на головному екрані й не використовуються. Їх можна повернути або видалити зі станції назавжди."
  }
  RowLayout {
   Layout.fillWidth: true
   spacing: 6
   TextField {
    objectName: "archiveSearch"
    Layout.fillWidth: true
    placeholderText: "Пошук: назва або ID"
    placeholderTextColor: theme.textFaint
    color: theme.text
    selectByMouse: true
    implicitHeight: 34
    background: Rectangle { radius: 7; color: theme.surface2; border.color: parent.activeFocus ? theme.accent : theme.line }
    onTextChanged: root.query = text
   }
   Repeater {
    model: [
     { key: "all", label: "Усі", n: root.allItems.length },
     { key: "lost", label: "Втрачені", n: root.lostTotal },
     { key: "manual", label: "Прибрані вручну", n: root.allItems.length - root.lostTotal }
    ]
    delegate: Button {
     required property var modelData
     objectName: "archiveFilter_" + modelData.key
     text: modelData.label + " (" + modelData.n + ")"
     readonly property bool on: root.filter === modelData.key
     implicitHeight: 34
     onClicked: root.filter = modelData.key
     contentItem: PlainText { text: parent.text; color: parent.on ? theme.onAccent : theme.text; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
     background: Rectangle { radius: 7; color: parent.on ? theme.accent : (parent.hovered ? theme.hover : theme.surface2); border.color: parent.on ? theme.accent : theme.line }
    }
   }
  }
  // The selected cameras: two actions, then one confirmation.
  RowLayout {
   Layout.fillWidth: true
   visible: root.shown.length > 0
   spacing: 8
   Tick {
    objectName: "archiveSelectAll"
    text: root.selectedItems.length ? "Вибрано: " + root.selectedItems.length : "Вибрати всі"
    checked: root.allShownSelected
    onClicked: root.selectShown(!root.allShownSelected)
   }
   Item { Layout.fillWidth: true }
   Button {
    objectName: "archiveRestoreSelected"
    visible: root.selectedItems.length > 0 && root.bulk === ""
    text: "Повернути вибрані (" + root.selectedItems.length + ")"
    onClicked: root.bulk = "restore"
   }
   Button {
    objectName: "archiveDeleteSelected"
    visible: root.selectedItems.length > 0 && root.bulk === ""
    text: "Видалити вибрані (" + root.selectedItems.length + ")"
    onClicked: root.bulk = "delete"
   }
  }
  Rectangle {
   objectName: "archiveBulkConfirm"
   Layout.fillWidth: true
   visible: root.bulk !== "" && root.selectedItems.length > 0
   implicitHeight: bulkRow.implicitHeight + 16
   radius: 8
   color: root.bulk === "delete" ? theme.badTint : theme.warnTint
   RowLayout {
    id: bulkRow
    anchors.fill: parent
    anchors.margins: 8
    PlainText {
     Layout.fillWidth: true
     wrapMode: Text.WordWrap
     color: root.bulk === "delete" ? root.red : root.fg
     text: root.bulk === "delete"
      ? "Видалити " + root.selectedItems.length + " шт. назавжди? Повернути їх не вийде."
      : (root.selectedLost
         ? "Серед вибраних втрачених: " + root.selectedLost + ". Їх могли змінити чужі люди: перш ніж літати, перепрошийте їх («Пристрої» → «Прошити через адаптер»). "
         : "") + "Повернути " + root.selectedItems.length + " шт. на головний екран?"
    }
    Button { text: "Ні"; onClicked: root.bulk = "" }
    Button {
     objectName: "archiveBulkYes"
     text: root.bulk === "delete" ? "Так, видалити" : "Так, повернути"
     onClicked: root.bulk === "delete" ? root.deleteSelected() : root.restoreSelected()
    }
   }
  }
  PlainText {
   objectName: "archiveEmpty"
   visible: root.shown.length === 0
   text: root.allItems.length === 0 ? "Архів порожній." : "Нічого не знайдено."
   color: root.sub
   Layout.topMargin: 12
  }
  ListView {
   id: archiveList
   objectName: "archiveList"
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   spacing: 4
   boundsBehavior: Flickable.StopAtBounds
   model: root.shown
   ScrollBar.vertical: ScrollBar { policy: archiveList.contentHeight > archiveList.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
   delegate: Rectangle {
    id: row
    required property var modelData
    readonly property bool open: root.openId === modelData.id
    objectName: "archiveRow"
    width: archiveList.width - 12
    height: rowColumn.implicitHeight + 8
    radius: 8
    color: root.selected[modelData.id] ? theme.hover : theme.surface2
    border.color: root.confirmId === modelData.id ? root.red : (row.open ? theme.lineStrong : theme.line)
    ColumnLayout {
     id: rowColumn
     anchors.left: parent.left
     anchors.right: parent.right
     anchors.top: parent.top
     anchors.margins: 4
     spacing: 4
     // One compact line: name · ID · when · why · who.
     Item {
      Layout.fillWidth: true
      implicitHeight: Math.max(34, rowName.implicitHeight + 6)
      MouseArea {
       objectName: "archiveRowToggle"
       anchors.fill: parent
       cursorShape: Qt.PointingHandCursor
       onClicked: { root.openId = row.open ? "" : row.modelData.id; root.confirmId = ""; root.restoreId = "" }
      }
      RowLayout {
       anchors.fill: parent
       anchors.rightMargin: 6
       spacing: 10
       Tick {
        objectName: "archiveSelect"
        Layout.preferredWidth: 22
        checked: !!root.selected[row.modelData.id]
        onClicked: root.toggle(row.modelData.id)
       }
       PlainText { id: rowName; objectName: "archiveName"; text: row.modelData.displayName; color: root.fg; font.bold: true; font.pixelSize: 14; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight; Layout.fillWidth: true; Layout.minimumWidth: 120 }
       PlainText { text: row.modelData.code; color: root.sub; font.family: theme.mono; font.pixelSize: 13; Layout.preferredWidth: 62 }
       PlainText { text: root.shortWhen(row.modelData); color: root.sub; font.pixelSize: 12; Layout.preferredWidth: 96 }
       PlainText {
        objectName: "archiveWhy"
        text: row.modelData.lost ? "⚠ втрачено" : "прибрано"
        color: row.modelData.lost ? root.red : root.sub
        font.bold: row.modelData.lost
        font.pixelSize: 12
        Layout.preferredWidth: 82
       }
       PlainText { text: (row.modelData.archiveInfo || {}).by || ""; color: root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.preferredWidth: 110 }
       PlainText { text: row.open ? "▾" : "▸"; color: root.sub; font.pixelSize: 13 }
      }
     }
     // The details, only when unfolded.
     ColumnLayout {
      visible: row.open
      Layout.fillWidth: true
      Layout.leftMargin: 44
      Layout.rightMargin: 8
      Layout.bottomMargin: 6
      spacing: 4
      PlainText { objectName: "archiveWho"; text: root.whoText(row.modelData); color: row.modelData.lost ? root.red : root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      PlainText { text: "Адреса: " + row.modelData.host + " · ID " + row.modelData.code; color: root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
      PlainText {
       objectName: "archivePosition"
       visible: text !== ""
       text: row.open ? root.positionText(row.modelData) : ""
       color: root.fg; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
       MouseArea {
        anchors.fill: parent
        enabled: !!((row.modelData.archiveInfo || {}).position || {}).mgrs
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (typeof mapMarks !== "undefined" && mapMarks !== null) mapMarks.copyText(((row.modelData.archiveInfo || {}).position || {}).mgrs)
        HoverHint { text: "Натисніть, щоб скопіювати MGRS." }
       }
      }
      RowLayout {
       Layout.fillWidth: true
       visible: archiveAccess.text !== ""
       PlainText { id: archiveAccess; objectName: "archiveAccess"; text: row.open ? root.accessText(row.modelData) : ""; color: text.indexOf("не вдалося") >= 0 || text.indexOf("вручну") >= 0 ? theme.warn : root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
       Button {
        objectName: "archiveCloseAccess"
        visible: archiveAccess.text.indexOf("не вдалося") >= 0
        text: "Закрити доступ"
        onClicked: cameraLost.closeAccess(row.modelData.id)
       }
      }
      RowLayout {
       Layout.fillWidth: true
       visible: root.confirmId !== row.modelData.id && root.restoreId !== row.modelData.id
       Item { Layout.fillWidth: true }
       Button { objectName: "archiveRestore"; text: "Повернути"; onClicked: row.modelData.lost ? root.restoreId = row.modelData.id : devicesModel.restoreDevice(row.modelData.id) }
       Button { objectName: "archiveDelete"; text: "Видалити"; onClicked: root.confirmId = row.modelData.id }
      }
      RowLayout {
       visible: root.restoreId === row.modelData.id
       Layout.fillWidth: true
       PlainText { text: "Камеру було втрачено: її могли змінити чужі люди. Перш ніж літати, перепрошийте її («Пристрої» → «Прошити через адаптер»). Повернути на головний екран?"; color: theme.warn; wrapMode: Text.WordWrap; Layout.fillWidth: true }
       Button { text: "Ні"; onClicked: root.restoreId = "" }
       Button { objectName: "archiveRestoreLostConfirm"; text: "Так, повернути"; onClicked: { var id = row.modelData.id; devicesModel.restoreDevice(id); if (typeof cameraPasswords !== "undefined" && cameraPasswords !== null) cameraPasswords.rotate(id); root.restoreId = "" } }
      }
      RowLayout {
       visible: root.confirmId === row.modelData.id
       Layout.fillWidth: true
       // In a group: for everyone (the station that added it, the owner), or another pilot's camera only from this list.
       PlainText {
        objectName: "archiveDeleteQuestion"
        readonly property string scope: visible && typeof groupServer !== "undefined" && groupServer !== null && typeof groupServer.deleteScope === "function" ? groupServer.deleteScope(row.modelData.id) : ""
        text: scope === "all" ? "Видалити «" + row.modelData.displayName + "» назавжди для всієї групи? Повернути не вийде."
          : scope === "mine" ? "«" + row.modelData.displayName + "» додав інший пілот: камера зникне лише з вашого списку. Видалити?"
          : "Видалити «" + row.modelData.displayName + "» назавжди? Повернути її не вийде."
        color: root.red; wrapMode: Text.WordWrap; Layout.fillWidth: true
       }
       Button { text: "Ні"; onClicked: root.confirmId = "" }
       Button {
        objectName: "archiveDeleteConfirm"
        text: "Так, видалити"
        onClicked: { devicesModel.deleteArchived(row.modelData.id); root.confirmId = "" }
        contentItem: PlainText { text: parent.text; font: parent.font; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
        background: Rectangle { radius: 7; color: theme.bad }
       }
      }
     }
    }
   }
  }
 }
}
