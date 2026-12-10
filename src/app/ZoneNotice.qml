import QtQuick

// Why a right click on the video opened no zone window (owner 2.1.13: «не запускається натисканням правої кнопки
// миші», and nothing said why): cameraZone.notice for a moment, centred low on the video. Never takes the mouse.
Rectangle {
    id: root
    Theme { id: theme }
    objectName: "zoneNotice"
    readonly property string text: typeof cameraZone !== "undefined" && cameraZone ? cameraZone.notice : ""
    visible: text !== ""
    anchors.horizontalCenter: parent.horizontalCenter
    anchors.bottom: parent.bottom
    anchors.bottomMargin: Math.round(parent.height * 0.18)
    width: Math.min(label.implicitWidth + 28, parent.width - 24)
    height: label.implicitHeight + 16
    radius: 10
    color: theme.glassDense
    border.color: theme.warn
    Text {
        id: label
        objectName: "zoneNoticeText"
        anchors.centerIn: parent
        width: Math.min(implicitWidth, root.parent ? root.parent.width - 52 : implicitWidth)
        text: root.text
        color: theme.text
        font.pixelSize: 15
        wrapMode: Text.WordWrap
        horizontalAlignment: Text.AlignHCenter
    }
}
