import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Мережа групи» (owner, 2026-12-07: «вибір з підказкою станції»): ZeroTier or WireGuard for a new group. The station
// checks by itself whether this PC can be reached from the internet (a public IPv4 or IPv6; the router's UDP port
// opened with UPnP) and marks the option that will work here; WireGuard cannot be chosen where it would not work,
// with the reason in plain words.
ColumnLayout {
 id: root
 Theme { id: theme }
 spacing: 8
 property string choice: "zerotier"
 property bool picked: false  // the pilot chose by hand: the station's hint no longer changes it
 readonly property bool hubKnown: typeof wireguardHub !== "undefined" && wireguardHub !== null
 readonly property var reach: hubKnown ? (wireguardHub.groupReach || ({})) : ({})
 readonly property bool checking: !reach.state || reach.state === "checking"
 readonly property bool wgOk: reach.ok === true
 readonly property string recommended: wgOk ? "wireguard" : "zerotier"
 function check() { if (hubKnown && reach.state !== "checking") wireguardHub.checkGroupReach() }
 onVisibleChanged: if (visible) { picked = false; check() }
 Component.onCompleted: if (visible) check()
 onRecommendedChanged: if (!picked) choice = recommended
 onWgOkChanged: if (!wgOk && choice === "wireguard") choice = "zerotier"

 Repeater {
  model: [
   {key: "zerotier", title: "ZeroTier",
    detail: "Працює навіть за спільною адресою провайдера (CGNAT). Камери з будь-якою прошивкою літають через інтернет. На кожному ПК групи — програма ZeroTier.",
    status: "✓ Працюватиме тут"},
   {key: "wireguard", title: "WireGuard",
    detail: "Без ZeroTier: цей ПК стає хабом, станції пілотів підключаються до нього самі. Через інтернет літають лише камери з прошивкою Uhiles; з офіційною — лише в локальній мережі.",
    status: ""}
  ]
  delegate: Button {
   id: option
   required property var modelData
   readonly property bool wg: modelData.key === "wireguard"
   readonly property bool usable: !wg || root.wgOk
   objectName: "groupNetwork-" + modelData.key
   enabled: usable
   Layout.fillWidth: true
   Layout.preferredHeight: optionBody.implicitHeight + 16
   onClicked: { root.choice = modelData.key; root.picked = true }
   background: Rectangle { radius: 10; color: root.choice === modelData.key ? theme.surface2 : "transparent"; border.color: root.choice === modelData.key ? theme.accent : theme.line; border.width: root.choice === modelData.key ? 2 : 1; opacity: option.usable ? 1 : 0.75 }
   contentItem: ColumnLayout {
    id: optionBody
    spacing: 2
    RowLayout {
     spacing: 8
     Text { text: (root.choice === modelData.key ? "◉  " : "○  ") + modelData.title; color: option.usable ? theme.text : theme.textDim; font.pixelSize: 15; font.bold: true }
     Rectangle {
      visible: root.recommended === modelData.key && !(option.wg && root.checking)
      radius: 6; color: theme.okTint !== undefined ? theme.okTint : theme.surface2; border.color: theme.ok
      implicitWidth: recText.implicitWidth + 12; implicitHeight: recText.implicitHeight + 4
      Text { id: recText; anchors.centerIn: parent; text: "рекомендовано"; color: theme.ok; font.pixelSize: 11; font.bold: true }
     }
    }
    Text { text: modelData.detail; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.leftMargin: 26 }
    Text {
     objectName: "groupNetworkStatus-" + modelData.key
     text: !option.wg ? modelData.status
       : (root.checking ? "⏳ " + (root.reach.message || "Перевіряю, чи досяжний цей ПК з інтернету…")
       : (root.wgOk ? "✓ Працюватиме тут: " + root.reach.message : "✗ Тут не працюватиме: " + (root.reach.message || "")))
     color: !option.wg || root.wgOk ? theme.ok : (root.checking ? theme.textDim : theme.bad)
     font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.leftMargin: 26
    }
   }
  }
 }
 Button {
  objectName: "groupNetworkRecheck"
  visible: !root.checking && !root.wgOk && root.reach.state !== "unsupported"
  text: "Перевірити ще раз"; flat: true
  onClicked: root.check()
 }
}
