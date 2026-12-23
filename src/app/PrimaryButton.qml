import QtQuick
import QtQuick.Controls

// The one "what to do now" button of a screen. Big (gloves, sun), solid accent colour.
// Every other button on the same screen stays quiet (default style or `flat`).
Button {
 id: control
 property bool big: true
 Theme { id: theme }
 implicitHeight: big ? theme.bigTarget : theme.target
 implicitWidth: Math.max(big ? 220 : 140, contentItem.implicitWidth + 40)
 font.pixelSize: big ? 18 : 15
 font.bold: true
 contentItem: PlainText {
  text: control.text
  font: control.font
  color: control.enabled ? theme.onAccent : theme.textFaint
  horizontalAlignment: Text.AlignHCenter
  verticalAlignment: Text.AlignVCenter
  elide: Text.ElideRight
 }
 background: Rectangle {
  radius: theme.radius
  color: !control.enabled ? theme.surface2 : (control.down ? theme.accentHover : (control.hovered ? theme.accentHover : theme.accent))
  border.color: control.enabled ? "transparent" : theme.line
  border.width: control.visualFocus ? 3 : 1
 }
}
