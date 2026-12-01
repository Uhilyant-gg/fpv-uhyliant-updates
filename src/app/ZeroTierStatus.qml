import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// ZeroTier on this PC where it matters (the group server, a device connected over ZeroTier).
// The station keeps ZeroTier working by itself; when it cannot (not installed, the service stopped,
// no access), one line says so with «Налаштувати ZeroTier»: one Windows «Так» and the rest is automatic.
ColumnLayout {
 id: root
 Theme { id: theme }
 spacing: 4
 // problemsOnly: show nothing while ZeroTier works (the compact device card).
 property bool problemsOnly: false
 readonly property string service: connectionsRuntime.zerotierState
 readonly property bool working: service === "ok" || service === "offline"
 readonly property bool busy: zerotierSetup.state === "downloading" || zerotierSetup.state === "installing"
 visible: !problemsOnly || !working
 RowLayout {
  Layout.fillWidth: true
  spacing: 8
  Rectangle { Layout.preferredWidth: 10; Layout.preferredHeight: 10; radius: 5; color: root.service === "ok" ? theme.ok : (root.working ? theme.warn : theme.bad) }
  Text {
   objectName: "zerotierStatusText"
   text: root.busy || zerotierSetup.state === "failed" && !root.working ? zerotierSetup.message : connectionsRuntime.zerotierText
   color: zerotierSetup.state === "failed" && !root.working ? theme.bad : theme.textDim
   font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Button {
   objectName: "zerotierFix"
   visible: !root.working && !root.busy
   text: "Налаштувати ZeroTier"
   onClicked: zerotierSetup.canInstall ? zerotierSetup.fix(root.service) : zerotierSetup.openSite()
  }
 }
 // While the station installs or starts ZeroTier it looks again every few seconds.
 Timer { interval: 3000; repeat: true; running: root.busy && root.visible; onTriggered: connectionsRuntime.refresh() }
}
