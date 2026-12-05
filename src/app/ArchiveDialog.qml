import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Archived cameras: restore one to the home screen, or delete it for good.
Popup {
 Theme { id: theme }
 id: root
 objectName: "archiveDialog"
 property string confirmId: ""
 // A lost camera is taken back only after a question (owner, 2026-12-05): it may have been changed.
 property string restoreId: ""
 property color fg: theme.text
 property color sub: theme.textDim
 property color red: theme.bad
 modal: true
 padding: 20
 width: Math.min(620, parent ? parent.width - 40 : 620)
 height: Math.min(520, parent ? parent.height - 48 : 520)
 anchors.centerIn: parent
 background: Rectangle { color: theme.surface; border.color: theme.accent; radius: 12 }
 onClosed: { confirmId = ""; restoreId = "" }

 function archivedText(seconds) {
  if (!seconds) return ""
  var date = new Date(seconds * 1000)
  return "В архіві з " + date.toLocaleDateString(Qt.locale("uk_UA"), "d MMMM yyyy")
 }
 // Who moved it, from which PC and when (owner, 2026-12-05).
 function whoText(item) {
  var info = item.archiveInfo || {}
  var when = info.at ? new Date(info.at * 1000).toLocaleString(Qt.locale("uk_UA"), "d MMMM yyyy, HH:mm") : ""
  var parts = [(item.lost ? "Втрачено" : "В архіві") + (when ? " " + when : (item.archivedAt ? " · " + root.archivedText(item.archivedAt).toLowerCase() : ""))]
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
   Text { text: "Архів пристроїв"; color: root.fg; font.pixelSize: 18; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "archiveClose"; text: "✕"; flat: true; onClicked: root.close() }
  }
  Text {
   Layout.fillWidth: true
   wrapMode: Text.WordWrap
   color: root.sub
   text: "Камери в архіві не показуються на головному екрані й не використовуються. Їх можна повернути або видалити зі станції назавжди."
  }
  Text {
   visible: devicesModel.archivedItems.length === 0
   text: "Архів порожній."
   color: root.sub
   Layout.topMargin: 12
  }
  ListView {
   id: archiveList
   objectName: "archiveList"
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   spacing: 8
   model: devicesModel.archivedItems
   delegate: Rectangle {
    required property var modelData
    width: archiveList.width
    height: archiveColumn.implicitHeight + 20
    radius: 9
    color: theme.surface2
    border.color: root.confirmId === modelData.id ? root.red : theme.line
    ColumnLayout {
     id: archiveColumn
     anchors.fill: parent
     anchors.margins: 10
     spacing: 6
     RowLayout {
      Layout.fillWidth: true
      ColumnLayout {
       Layout.fillWidth: true
       spacing: 1
       Text { text: modelData.displayName; color: root.fg; font.bold: true; font.pixelSize: 15; elide: Text.ElideRight; Layout.fillWidth: true }
       Text { objectName: "archiveWho"; text: root.whoText(modelData); color: modelData.lost ? root.red : root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
       Text { text: modelData.host; color: root.sub; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
       Text {
        objectName: "archivePosition"
        visible: text !== ""
        text: root.positionText(modelData)
        color: root.fg; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
        MouseArea {
         anchors.fill: parent
         enabled: !!((modelData.archiveInfo || {}).position || {}).mgrs
         cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
         onClicked: if (typeof mapMarks !== "undefined" && mapMarks !== null) mapMarks.copyText(((modelData.archiveInfo || {}).position || {}).mgrs)
         HoverHint { text: "Натисніть, щоб скопіювати MGRS." }
        }
       }
       Text { objectName: "archiveAccess"; visible: text !== ""; text: root.accessText(modelData); color: text.indexOf("не вдалося") >= 0 || text.indexOf("вручну") >= 0 ? theme.warn : root.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      }
      Button {
       objectName: "archiveCloseAccess"
       visible: root.confirmId !== modelData.id && root.restoreId !== modelData.id && root.accessText(modelData).indexOf("не вдалося") >= 0
       text: "Закрити доступ"
       onClicked: cameraLost.closeAccess(modelData.id)
      }
      Button { objectName: "archiveRestore"; text: "Відновити"; visible: root.confirmId !== modelData.id && root.restoreId !== modelData.id; onClicked: modelData.lost ? root.restoreId = modelData.id : devicesModel.restoreDevice(modelData.id) }
      Button { objectName: "archiveDelete"; text: "Видалити"; visible: root.confirmId !== modelData.id && root.restoreId !== modelData.id; onClicked: root.confirmId = modelData.id }
     }
     RowLayout {
      visible: root.restoreId === modelData.id
      Layout.fillWidth: true
      Text { text: "Камеру було втрачено: її могли змінити чужі люди. Перш ніж літати, перепрошийте її («Пристрої» → «Прошити через адаптер»). Повернути на головний екран?"; color: theme.warn; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      Button { text: "Ні"; onClicked: root.restoreId = "" }
      Button { objectName: "archiveRestoreLostConfirm"; text: "Так, повернути"; onClicked: { var id = modelData.id; devicesModel.restoreDevice(id); if (typeof cameraPasswords !== "undefined" && cameraPasswords !== null) cameraPasswords.rotate(id); root.restoreId = "" } }
     }
     RowLayout {
      visible: root.confirmId === modelData.id
      Layout.fillWidth: true
      Text { text: "Видалити «" + modelData.displayName + "» назавжди? Повернути її не вийде."; color: root.red; wrapMode: Text.WordWrap; Layout.fillWidth: true }
      Button { text: "Ні"; onClicked: root.confirmId = "" }
      Button {
       objectName: "archiveDeleteConfirm"
       text: "Так, видалити"
       onClicked: { devicesModel.deleteArchived(modelData.id); root.confirmId = "" }
       contentItem: Text { text: parent.text; font: parent.font; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
       background: Rectangle { radius: 7; color: theme.bad }
      }
     }
    }
   }
  }
 }
}
