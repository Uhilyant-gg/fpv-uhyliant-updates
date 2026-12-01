import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// ZeroTier on this PC: is the service there, and the node ID the camera owner needs.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 property color fg: theme.text
 property color sub: theme.textDim
 property color green: theme.ok
 property color amber: theme.warn
 property bool copied: false

 Component.onCompleted: connectionsRuntime.refresh()

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   Text { text: "ZEROTIER"; color: root.fg; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { text: "Закрити"; onClicked: root.closeRequested() }
  }

  Text {
   Layout.fillWidth: true
   wrapMode: Text.WordWrap
   color: root.sub
   text: "ZeroTier з’єднує цей комп’ютер із пристроями через інтернет, зокрема через Starlink. Кожен пристрій має постійну адресу, тож нічого не треба налаштовувати вручну."
  }

  Rectangle {
   Layout.fillWidth: true
   implicitHeight: stateColumn.implicitHeight + 24
   radius: 12
   color: theme.surface2
   border.color: theme.line
   ColumnLayout {
    id: stateColumn
    anchors.fill: parent
    anchors.margins: 12
    spacing: 8
    RowLayout {
     spacing: 8
     Rectangle { width: 10; height: 10; radius: 5; color: connectionsRuntime.zerotierState === "ok" ? root.green : root.amber }
     Text { objectName: "zerotierStateText"; text: connectionsRuntime.zerotierText; color: root.fg; font.pixelSize: 15; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
    Button {
     objectName: "zerotierDownload"
     visible: connectionsRuntime.zerotierState === "missing"
     text: "Завантажити ZeroTier для Windows"
     onClicked: Qt.openUrlExternally("https://www.zerotier.com/download/")
    }
    ColumnLayout {
     visible: connectionsRuntime.zerotierNodeId !== ""
     spacing: 4
     Text { text: "Адреса цього комп’ютера в ZeroTier"; color: root.sub; font.pixelSize: 12 }
     RowLayout {
      spacing: 10
      Text { objectName: "zerotierNodeId"; text: connectionsRuntime.zerotierNodeId; color: root.fg; font.pixelSize: 22; font.bold: true; font.family: "Consolas" }
      Button {
       objectName: "zerotierCopy"
       text: root.copied ? "Скопійовано" : "Копіювати"
       onClicked: { copyHelper.text = connectionsRuntime.zerotierNodeId; copyHelper.selectAll(); copyHelper.copy(); root.copied = true }
      }
     }
     Text {
      Layout.fillWidth: true
      wrapMode: Text.WordWrap
      color: root.sub
      font.pixelSize: 12
      text: "Передайте цю адресу будь-кому, хто вже має доступ до пристрою: він дозволить цьому комп’ютеру підключатися до нього. Після дозволу пристрій стане доступним на картці."
     }
    }
   }
  }

  Text {
   Layout.fillWidth: true
   wrapMode: Text.WordWrap
   color: root.sub
   font.pixelSize: 12
   text: "Щоб підключити пристрій, у його налаштуваннях (⚙ на картці) вкажіть ID мережі ZeroTier та ID вузла пристрою. Станція сама приєднається до мережі, коли ви виберете підключення «ZeroTier»."
  }

  Item { Layout.fillHeight: true }
  TextEdit { id: copyHelper; visible: false }
 }
}
