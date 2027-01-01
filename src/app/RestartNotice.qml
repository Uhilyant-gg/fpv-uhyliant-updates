import QtQuick
import QtQuick.Controls

// «The station restarts by itself, because …» (main.watch_restart), over any page: the home screen, the flight, the settings.
Rectangle {
    id: notice
    objectName: "restartNotice"
    property string text: ""
    function say(why) {
        text = why;
        hide.restart();
    }
    visible: text !== ""
    width: label.width + 32
    height: label.implicitHeight + 20
    radius: 10
    color: theme.overlay
    border.color: theme.warn
    Timer {
        id: hide
        interval: 10000
        onTriggered: notice.text = ""
    }
    PlainText {
        id: label
        objectName: "restartNoticeText"
        anchors.centerIn: parent
        width: Math.min(implicitWidth, (notice.parent ? notice.parent.width : 800) - 64)
        text: notice.text
        color: theme.overlayText
        wrapMode: Text.WordWrap
        horizontalAlignment: Text.AlignHCenter
    }
}
