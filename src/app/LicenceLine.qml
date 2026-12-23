import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Акаунт» → «Ліцензії: N» (owner 2026-12-21, licences.py): shown once the cloud has licences on, or for the developer
// account always; only the developer account sees «Панель розробника».
ColumnLayout {
 id: root
 objectName: "licenceLine"
 Theme { id: theme }
 readonly property bool known: typeof licences !== "undefined" && licences !== null
 visible: known && licences.label !== ""
 spacing: 6
 RowLayout {
  Layout.fillWidth: true
  spacing: 10
  PlainText { objectName: "licenceCount"; text: root.known ? licences.label : ""; color: theme.text; font.pixelSize: 16; font.bold: true }
  Item { Layout.fillWidth: true }
  Button {
   objectName: "developerPanelOpen"
   visible: root.known && licences.developer
   text: "Панель розробника"
   Layout.preferredHeight: theme.target
   onClicked: { developerPopup.open(); licences.adminLoad() }
  }
 }
 PlainText {
  visible: root.known && !licences.developer && !licences.free
  text: "Одна ліцензія — прошивка однієї нової камери. Оновлення й повторна прошивка тієї ж камери — безкоштовно. " + (root.known ? licences.paymentText : "")
  color: theme.textFaint; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 CenterPopup {
  id: developerPopup
  maxWidth: 820
  maxHeight: 720
  contentItem: DeveloperPanel { onCloseRequested: developerPopup.close() }
 }
}
