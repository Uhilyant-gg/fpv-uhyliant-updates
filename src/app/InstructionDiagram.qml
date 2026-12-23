import QtQuick

// Small drawn schematics for the instruction steps (owner 2026-12-15): plain rectangles, lines and words, nothing copied
// from photos. kind: "usb" (radio → PC), "uart" (camera ↔ flight controller), "dish" (the dish on the drone),
// "handover" (two stations, one drone).
Item {
 id: root
 Theme { id: theme }
 property string kind: ""
 implicitWidth: 380
 implicitHeight: kind === "" ? 0 : 96
 visible: kind !== ""

 component Box: Rectangle {
  property alias label: caption.text
  radius: 6; color: theme.surface2; border.color: theme.lineStrong; border.width: 1
  PlainText { id: caption; anchors.centerIn: parent; color: theme.text; font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter }
 }
 component Wire: Rectangle {
  property alias label: wireLabel.text
  property color tint: theme.accent
  height: 3; radius: 1.5; color: tint
  PlainText { id: wireLabel; anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.top; anchors.bottomMargin: 2; color: theme.textDim; font.pixelSize: 14 }
 }

 // Radio → USB cable → PC.
 Item {
  anchors.fill: parent
  visible: root.kind === "usb"
  Box { x: 0; y: 18; width: 120; height: 60; label: "Пульт\nTX16S" }
  Wire { x: 120; y: 48; width: 140; label: "USB-кабель" }
  Box { x: 260; y: 18; width: 120; height: 60; label: "ПК\nстанція" }
  PlainText { x: 0; y: 80; width: 380; text: "на пульті: «USB Serial (VCP)»"; color: theme.textDim; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter }
 }

 // Camera ↔ flight controller: data wires and ground.
 Item {
  anchors.fill: parent
  visible: root.kind === "uart"
  Box { x: 0; y: 0; width: 100; height: 96; label: "Камера" }
  Box { x: 280; y: 0; width: 100; height: 96; label: "Польотник" }
  Wire { x: 100; y: 24; width: 180; label: "TX → RX · дані" }
  Wire { x: 100; y: 52; width: 180; label: "TX₂ → вхід приймача" ; tint: theme.warn }
  Wire { x: 100; y: 80; width: 180; label: "GND — GND"; tint: theme.textDim }
 }

 // The dish on the drone: flat, looking at the sky.
 Item {
  anchors.fill: parent
  visible: root.kind === "dish"
  Rectangle { x: 120; y: 50; width: 140; height: 22; radius: 4; color: theme.surface2; border.color: theme.lineStrong }
  PlainText { x: 120; y: 50; width: 140; height: 22; text: "дрон"; color: theme.text; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
  Rectangle { x: 145; y: 34; width: 90; height: 12; radius: 3; color: theme.accent }
  PlainText { x: 145; y: 14; width: 90; text: "антена ↑ небо"; color: theme.text; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter }
  PlainText { x: 270; y: 52; text: "ніс →"; color: theme.textDim; font.pixelSize: 14 }
  PlainText { x: 0; y: 76; width: 380; text: "плоско, нічим не закрита"; color: theme.textDim; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter }
 }

 // Two stations, one pilot.
 Item {
  anchors.fill: parent
  visible: root.kind === "handover"
  Box { x: 0; y: 0; width: 130; height: 56; label: "Станція 1\n«Ви керуєте»" }
  Box { x: 250; y: 0; width: 130; height: 56; label: "Станція 2\n«Лише перегляд»" }
  Wire { x: 130; y: 28; width: 120; label: "передати →" }
  Box { x: 125; y: 66; width: 130; height: 30; label: "Дрон" }
 }
}
