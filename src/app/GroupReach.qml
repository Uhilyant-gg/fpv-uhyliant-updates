import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Before a group is made on this PC: can the group's stations and drones reach it from the internet? The group's
// network is WireGuard only (ZeroTier removed 2026-12-08): this PC is the hub, so it must be reachable (a public
// IPv4 or IPv6, the router's UDP port opened with UPnP). The station checks by itself and says the result plainly;
// a PC that cannot be reached still makes the group (flights on the local network work), the reason is shown.
ColumnLayout {
 id: root
 Theme { id: theme }
 spacing: 4
 readonly property bool hubKnown: typeof wireguardHub !== "undefined" && wireguardHub !== null
 readonly property var reach: hubKnown ? (wireguardHub.groupReach || ({})) : ({})
 readonly property bool checking: hubKnown && (!reach.state || reach.state === "checking")
 readonly property bool ok: reach.ok === true
 function check() { if (hubKnown && reach.state !== "checking") wireguardHub.checkGroupReach() }
 onVisibleChanged: if (visible) check()
 Component.onCompleted: if (visible) check()

 PlainText {
  objectName: "groupReachStatus"
  text: !root.hubKnown ? "" : root.checking ? "⏳ " + (root.reach.message || "Перевіряю, чи досяжний цей ПК з інтернету…")
    : root.ok ? "✓ Станції й дрони групи дістануться до цього ПК через інтернет: " + root.reach.message
    : "⚠ Через інтернет до цього ПК не дістануться (лише в локальній мережі): " + (root.reach.message || "")
  color: root.checking ? theme.textDim : (root.ok ? theme.ok : theme.warn)
  font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
 }
 Button {
  objectName: "groupReachRecheck"
  visible: root.hubKnown && !root.checking && !root.ok && root.reach.state !== "unsupported"
  text: "Перевірити ще раз"; flat: true
  onClicked: root.check()
 }
}
