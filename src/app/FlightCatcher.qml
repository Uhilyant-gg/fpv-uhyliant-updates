import QtQuick

// The windows open over the flight screen (side windows, the side panel's menus) close on a click outside them or on
// Esc (owner 2.1.14), and that click does nothing else: no zone target, no OSD drag, no button under it; the wheel
// stays here too. Main.qml lays it over the flight page above everything but the popups themselves.
// The popups keep closePolicy NoAutoClose: a popup's own Esc would take the key and do nothing (it is not focused),
// and its own «press outside» would let the click go on to the video. A confirmation inside a window is modal: it
// takes the click itself and only it closes.
MouseArea {
 id: root
 // Every popup this closes.
 property var popups: []
 // The flight screen is shown and its Esc is free (not while arranging the OSD).
 property bool keys: true
 // Buttons whose click still goes on after the windows close (the flight bar's «⏏ Вийти»: bench 2026-12-10, with a
 // side panel's menu open the first click only closed the menu; leaving closes every window anyway).
 property var passThrough: []
 function passTarget(x, y) {
  for (var i = 0; i < passThrough.length; i++) {
   var b = passThrough[i]
   if (b === null || b === undefined || !b.visible || !b.enabled)
    continue
   var p = root.mapToItem(b, x, y)
   if (p.x >= 0 && p.y >= 0 && p.x < b.width && p.y < b.height)
    return b
  }
  return null
 }
 readonly property bool anyOpen: popups.some(function (p) { return p !== null && p.opened })
 // Closes them all; true when there was one. What was typed and not yet saved is saved first (CenterPopup.saveEdits); a window
 // whose typing could not be saved stays open (it says why).
 function closeAll() {
  var any = false
  for (var i = 0; i < popups.length; i++)
   if (popups[i] !== null && popups[i].opened && saver.saveEdits(popups[i].contentItem)) {
    popups[i].close()
    any = true
   }
  return any
 }
 // The one walk that saves what was typed (CenterPopup.qml), never opened itself.
 CenterPopup { id: saver }
 visible: anyOpen
 z: 1000
 acceptedButtons: Qt.AllButtons
 // Closed when the button comes up, so the whole click stays here (a release nobody holds would go on to the video).
 onReleased: function (mouse) {
  var target = mouse.button === Qt.LeftButton ? root.passTarget(mouse.x, mouse.y) : null
  root.closeAll()
  if (target !== null)
   target.clicked()
 }
 onCanceled: root.closeAll()
 onWheel: function (wheel) { wheel.accepted = true }
 Shortcut {
  objectName: "flightPopupEsc"
  sequence: "Esc"
  enabled: root.keys && root.anyOpen
  onActivated: root.closeAll()
 }
}
