import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Settings → Appearance: dark (default, night and dim light) or light (bright sun).
Item {
 id: root
 signal closeRequested()
 Theme { id: theme }
 readonly property string current: typeof uiPreferences === "undefined" ? "dark" : uiPreferences.theme

 ColumnLayout {
  anchors.fill: parent
  spacing: 14
  Text { text: "Вигляд"; color: theme.text; font.pixelSize: theme.title; font.bold: true }
  Text {
   text: "Темна тема — для ночі й звичайного світла. Світла — коли сонце засвічує екран."
   color: theme.textDim; font.pixelSize: theme.body; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  RowLayout {
   spacing: 14
   Repeater {
    model: [
     {key: "dark", label: "Темна", detail: "За замовчуванням", bg: "#0b1016", card: "#19232e", ink: "#eef2f6"},
     {key: "light", label: "Світла", detail: "Для яскравого сонця", bg: "#eef1f5", card: "#ffffff", ink: "#111a24"}
    ]
    delegate: Button {
     required property var modelData
     objectName: "theme-" + modelData.key
     checkable: true
     checked: root.current === modelData.key
     implicitWidth: 220
     implicitHeight: 150
     onClicked: if (typeof uiPreferences !== "undefined") uiPreferences.setTheme(modelData.key)
     background: Rectangle {
      radius: theme.radius
      color: modelData.bg
      border.color: parent.checked ? theme.accent : theme.lineStrong
      border.width: parent.checked ? 3 : 1
     }
     contentItem: ColumnLayout {
      spacing: 6
      Rectangle {
       Layout.fillWidth: true; Layout.preferredHeight: 52; radius: 8; color: modelData.card
       RowLayout {
        anchors.centerIn: parent; spacing: 6
        Rectangle { width: 10; height: 10; radius: 5; color: "#34d17f" }
        Text { text: "✓ Готово"; color: modelData.ink; font.bold: true; font.pixelSize: 13 }
       }
      }
      Text { text: (parent.parent.checked ? "● " : "") + modelData.label; color: modelData.ink; font.pixelSize: 16; font.bold: true }
      Text { text: modelData.detail; color: modelData.ink; opacity: 0.7; font.pixelSize: 12 }
     }
    }
   }
  }
  Item { Layout.fillHeight: true }
 }
}
