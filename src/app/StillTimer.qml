import QtQuick

// «Shown while the mouse moves, hidden after `interval` of a still one» for the buttons over the video and the windows.
// A plain Timer.restart() goes running → not running → running: the buttons bound to it were hidden and shown again at
// every move of the mouse, so they lost the hover each time, never lit up nor showed their hints, and a click with the
// slightest move was dropped (bench 2.1.45, bug 7). Here `running` stays true until the time is really over.
QtObject {
 id: root
 property int interval: 6000
 property bool running: false
 function restart() { clock.restart(); running = true }
 function stop() { clock.stop(); running = false }
 property Timer clock: Timer { id: clock; interval: root.interval; onTriggered: root.running = false }
}
