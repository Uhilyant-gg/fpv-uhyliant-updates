import QtQuick

// Which camera «Супровід об'єкта» follows (owner 2026-12-28: «клік супроводу на меншому екрані, наприклад камера 2,
// ставить супровід саме на ній»): the one whose picture was right-clicked, small or big, also with the pictures
// swapped. One object at a time: a click on another camera moves the capture there, the old one goes. The mark, the
// loss and return, and the zoom window come from that camera's frames (its player is the `tracked` one: zone_tracker).
// Nothing held: the camera on the big screen (the radio's switch captures at its centre).
// The followed camera's window closed, moved to its own Windows window or given to another stream: the object is let
// go and a line says so. Its picture stopped (cameraZone.noPicture): a line says it is lost; it never jumps to another
// camera. Main.qml holds one; the tests use the same one.
QtObject {
    id: root
    // extraWindows.windows, the window swapped onto the big screen (-1: the main camera is big), cameraZone
    property var windows: []
    property int mainSource: -1
    property var zone: null
    // The followed camera: -1 the main one, else its window's slot; and that window's stream when it was taken.
    property int source: -1
    property string stream: ""
    property string label: "основної камери"  // its name for the lines (kept: the window may be gone when it is said)
    // A line for the pilot (the flight bar's message line).
    signal said(string text)

    function window(i) {
        return i >= 0 ? ((root.windows || [])[i] || null) : null;
    }
    // A window whose picture can be followed: an open video (never a map) on the flight screen.
    function usable(i) {
        var win = root.window(i);
        return win !== null && win.open === true && win.kind !== "map" && win.detached !== true;
    }
    function name(i) {
        var win = root.window(i);
        return win === null ? "основної камери" : "камери «" + (win.name || win.number || (i + 2)) + "»";
    }
    readonly property int bigSource: usable(mainSource) ? mainSource : -1
    readonly property bool held: zone !== null && zone.hasTarget === true
    property bool moving: false  // between two cameras (follow): neither is judged meanwhile
    readonly property bool alive: moving || source < 0 || (usable(source) && String(window(source).streamId || "") === stream)
    readonly property bool noPicture: zone !== null && zone.noPicture === true

    function follow(src) {
        root.moving = true;
        root.stream = src >= 0 ? String(root.window(src).streamId || "") : "";
        root.label = root.name(src);
        root.source = src;
        root.moving = false;
        if (root.zone)
            root.zone.setSecond(src >= 0);
    }
    // A right click on a camera's picture (src: -1 the main camera, else the window's slot; fractions of its frame):
    // on the followed camera it captures or releases (cameraZone.click); on another one the capture moves there.
    function pick(src, fx, fy) {
        if (!root.zone || (src >= 0 && !root.usable(src)))
            return;
        if (src === root.source && root.alive) {
            root.zone.click(fx, fy);
            return;
        }
        root.follow(src);
        root.zone.aim(fx, fy);
    }
    // The radio's switch: a fresh capture at the centre of the big picture (fractions of its frame).
    function captureOnBig(fx, fy) {
        if (!root.zone)
            return;
        if (root.source !== root.bigSource || !root.alive)
            root.follow(root.bigSource);
        root.zone.aim(fx, fy);
    }
    function rest() {
        if (!root.held && (root.source !== root.bigSource || !root.alive))
            root.follow(root.bigSource);
    }
    onHeldChanged: rest()
    onBigSourceChanged: rest()
    onZoneChanged: if (zone)
        zone.setSecond(source >= 0)
    onAliveChanged: {
        if (alive)
            return;
        if (held) {
            root.said("Об’єкт відпущено: картинки " + label + " на екрані польоту вже немає");
            zone.clearTarget();
        }
        root.follow(root.bigSource);
    }
    onNoPictureChanged: if (noPicture)
        root.said("Супровід: немає картинки з " + label + " — об’єкт втрачено, шукаю")
}
