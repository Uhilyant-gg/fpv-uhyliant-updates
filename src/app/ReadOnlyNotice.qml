import QtQuick

// A station that only looks (owner 2026-12-11): another station of the group flies the camera and gets its video. Said
// in the middle of the flight screen, where the video would be; the flight's state (OSD, battery, link, the camera's
// health) is all around it, the handover strip at the top is the way to the drone.
Rectangle {
    id: root
    property string pilot: ""
    Theme { id: theme }
    height: column.implicitHeight + 32
    radius: 12
    color: theme.overlay
    border.color: theme.overlayWarn
    Column {
        id: column
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: 20
        spacing: 8
        PlainText {
            objectName: "readOnlyTitle"
            width: parent.width
            text: "Лише перегляд"
            color: theme.overlayWarn
            font.pixelSize: 22
            font.bold: true
            horizontalAlignment: Text.AlignHCenter
        }
        PlainText {
            objectName: "readOnlyPilot"
            visible: text !== ""
            width: parent.width
            text: root.pilot !== "" ? "Дроном керує " + root.pilot + "." : ""
            color: theme.overlayText
            font.pixelSize: 16
            font.bold: true
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }
        PlainText {
            objectName: "readOnlyVideo"
            width: parent.width
            text: "Відео, тепловізор і звук із камери йдуть лише станції, що керує. Тут видно стан польоту: OSD, батарею, зв’язок, стан камери."
            color: theme.overlayDim
            font.pixelSize: 14
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }
        PlainText {
            width: parent.width
            text: "Керувати звідси: попросіть ту станцію передати керування (око вгорі екрана) або, якщо вона мовчить 10 с чи не керує 30 с, натисніть «Забрати керування» вгорі."
            color: theme.overlayDim
            font.pixelSize: 12
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }
    }
}
