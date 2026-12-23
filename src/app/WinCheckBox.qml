import QtQuick
import QtQuick.Controls

// A checkbox in the windows' style (the same as «OSD» settings' own): an accent square with a tick, the text beside it.
CheckBox {
 id: cb
 Theme { id: theme }
 property string hint: ""
 implicitHeight: 30
 font.family: theme.font
 font.pixelSize: 14
 opacity: enabled ? 1 : 0.5
 indicator: Rectangle {
  x: cb.leftPadding; y: (cb.height - height) / 2
  implicitWidth: 16; implicitHeight: 16; radius: 4
  color: cb.checked ? theme.winAccentFill : "transparent"
  border.color: cb.checked ? theme.winAccentFill : theme.winBorderStrong
  Icon { anchors.centerIn: parent; visible: cb.checked; name: "check"; size: 14; color: "#ffffff" }
 }
 contentItem: PlainText { leftPadding: cb.indicator.width + 6; text: cb.text; font: cb.font; color: theme.winText; verticalAlignment: Text.AlignVCenter }
 HoverHint { text: cb.hint }
}
