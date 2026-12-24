import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The flight bar's one message slot (owner 2026-12-16, 2026-12-23): the most serious message now — icon and text in
// its colour (red, amber; plain for a note) — on two lines when one has no room, then cut with «…», the whole of it in the hint; nothing to say =
// `calmText` in grey. Two or more alarms (red and yellow): a chip with their number at the right end, in the colour of the most serious one (owner
// 2026-12-25). A click lists them all with their times, under the line. A new message is lit once, briefly; a red one stays lit until it is gone. Nothing over the video.
//
// items: {key, level: "bad" | "warn" | "info" | "ok", text, detail, order}, any order. Within one level the most important
// is first, not the newest (`order`): 0 control, 1 motors / return home, 2 battery, 3 heat, 4 link and video, then the rest.
Button {
    id: root
    objectName: "messageLine"
    property var items: []
    // Said in grey when there is nothing to tell.
    property string calmText: ""
    // A message's own button in the list (its `action` text), e.g. the Starlink ban → the Starlink window.
    signal actionRequested(string key)
    // The list, for the flight screen's one «click outside / Esc closes» (FlightCatcher.qml).
    readonly property Popup listPopup: list
    // When each message came (key → ms), kept while it lasts.
    property var since: ({})
    readonly property var sorted: {
        var rank = { bad: 3, warn: 2, info: 1, ok: 0 };
        var seen = root.since;
        var list = (root.items || []).map(function (m) { return Object.assign({ since: seen[m.key] || 0 }, m) });
        function order(m) { return m.order === undefined ? 5 : m.order }
        list.sort(function (a, b) { return (rank[b.level] || 0) - (rank[a.level] || 0) || order(a) - order(b) || b.since - a.since });
        return list;
    }
    readonly property var first: sorted.length > 0 ? sorted[0] : null
    readonly property int alarms: sorted.filter(function (m) { return m.level === "bad" || m.level === "warn" }).length
    readonly property int more: Math.max(0, sorted.length - 1)
    readonly property string topKey: first ? first.key + "|" + first.level : ""

    function levelColor(level) {
        return level === "bad" ? theme.bad : (level === "warn" ? theme.warn : (level === "ok" ? theme.ok : theme.text));
    }
    function levelTint(level) {
        return level === "bad" ? theme.badTint : (level === "warn" ? theme.warnTint : (level === "ok" ? theme.okTint : theme.unknownTint));
    }
    function levelIcon(level) {
        return level === "bad" ? "✕" : (level === "warn" ? "!" : (level === "ok" ? "✓" : "i"));
    }
    function clock(ms) {
        if (!ms)
            return "";
        var d = new Date(ms);
        function two(n) { return (n < 10 ? "0" : "") + n }
        return two(d.getHours()) + ":" + two(d.getMinutes()) + ":" + two(d.getSeconds());
    }
    function remember() {
        var now = Date.now(), next = {}, had = root.since;
        (root.items || []).forEach(function (m) { next[m.key] = had[m.key] || now });
        root.since = next;
    }
    onItemsChanged: remember()
    Component.onCompleted: remember()
    // A new top message is lit once (no blinking loop); a red one stays lit (below) until it is resolved.
    onTopKeyChanged: if (first) flash.restart()

    visible: true
    enabled: first !== null
    flat: true
    focusPolicy: Qt.NoFocus
    padding: 0
    leftPadding: 8
    rightPadding: 8
    implicitHeight: 36
    // The line gives way first on a narrow bar: no width of its own to defend, and nothing drawn past its edge.
    implicitWidth: 0
    clip: true
    property real glow: 0
    SequentialAnimation {
        id: flash
        NumberAnimation { target: root; property: "glow"; from: 0; to: 1; duration: 150 }
        NumberAnimation { target: root; property: "glow"; to: 0; duration: 1400; easing.type: Easing.OutQuad }
    }
    background: Rectangle {
        radius: 7
        visible: root.first !== null
        color: !root.first ? "transparent" : (root.first.level === "bad" ? theme.badTint : Qt.rgba(root.levelTint(root.first.level).r, root.levelTint(root.first.level).g, root.levelTint(root.first.level).b, root.glow))
        border.color: root.first && (root.first.level === "bad" || root.hovered) ? root.levelColor(root.first.level) : "transparent"
    }
    contentItem: RowLayout {
        spacing: 6
        visible: root.first !== null || root.calmText !== ""
        PlainText {
            objectName: "messageLineIcon"
            text: root.first ? root.levelIcon(root.first.level) : "✓"
            color: root.first ? root.levelColor(root.first.level) : theme.textDim
            font.pixelSize: 14
            font.bold: true
        }
        PlainText {
            objectName: "messageLineText"
            text: root.first ? root.first.text : root.calmText
            color: root.first ? root.levelColor(root.first.level) : theme.textDim
            font.pixelSize: 14
            font.bold: root.first !== null && root.first.level !== "info"
            // What happened and the other channel's state are both read on a laptop: a second line before «…».
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            lineHeight: 0.9
            elide: Text.ElideRight
            Layout.fillWidth: true
            Layout.minimumWidth: 0
        }
        Rectangle {
            objectName: "messageLineCount"
            visible: root.alarms > 1
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: Math.max(20, countText.implicitWidth + 10)
            implicitHeight: 20
            radius: 10
            color: root.first ? root.levelColor(root.first.level) : "transparent"
            PlainText { id: countText; objectName: "messageLineCountText"; anchors.centerIn: parent; text: root.alarms; color: theme.surface; font.pixelSize: 13; font.bold: true }
        }
    }
    HoverHint {
        delay: 500
        text: root.first ? root.first.text + (root.first.detail ? ". " + root.first.detail : "") + (root.more > 0 ? " · ще " + root.more + " — натисніть, щоб побачити всі." : "") : ""
    }
    onClicked: list.opened ? list.close() : list.open()

    Popup {
        id: list
        objectName: "messageList"
        y: root.height + 4
        width: Math.max(root.width, 360)
        padding: 8
        // Closed by a click outside or Esc through Main.qml's flightCatcher (FlightCatcher.qml), as the other flight windows.
        closePolicy: Popup.NoAutoClose
        background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: 10 }
        contentItem: Column {
            spacing: 6
            Repeater {
                model: list.opened ? root.sorted : []
                delegate: RowLayout {
                    required property var modelData
                    objectName: "messageListRow"
                    width: list.availableWidth
                    spacing: 8
                    PlainText { text: root.levelIcon(modelData.level); color: root.levelColor(modelData.level); font.pixelSize: 14; font.bold: true; horizontalAlignment: Text.AlignHCenter; Layout.preferredWidth: 14; Layout.alignment: Qt.AlignTop }
                    PlainText { text: root.clock(modelData.since); color: theme.textDim; font.pixelSize: 12; font.features: { "tnum": 1 }; Layout.alignment: Qt.AlignTop; Layout.topMargin: 1 }
                    PlainText {
                        text: modelData.text + (modelData.detail ? "\n" + modelData.detail : "")
                        color: root.levelColor(modelData.level)
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Button {
                        objectName: "messageAction_" + modelData.key
                        visible: !!modelData.action
                        text: modelData.action || ""
                        font.pixelSize: 12
                        flat: true
                        Layout.alignment: Qt.AlignTop
                        onClicked: {
                            // The key first: closing the list removes this row.
                            var key = modelData.key;
                            root.actionRequested(key);
                            list.close();
                        }
                    }
                }
            }
        }
        // Everything resolved: nothing left to list.
        Connections { target: root; function onFirstChanged() { if (!root.first) list.close() } }
    }
}
