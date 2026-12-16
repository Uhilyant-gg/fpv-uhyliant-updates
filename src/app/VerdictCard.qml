import QtQuick
import QtQuick.Layouts

// The verdict of a window (approved design 2026-12-15): two lines on a tinted card — what it means («Летіти можна»,
// «Камера гаряча — 79 °C») and the short why / what to do. Green, amber, red or grey by `level` (ok/warn/bad/off, also
// ready/attention/problem/unknown). Anything put inside (an advice, a button) goes under the two lines.
Rectangle {
    id: card
    property string title: ""
    property string text: ""
    property string level: "off"
    property string titleName: ""
    property string textName: ""
    default property alias extra: more.data
    Theme { id: theme }
    readonly property color tone: theme.winTextOf(level)
    Layout.fillWidth: true
    implicitHeight: col.implicitHeight + 16
    radius: 10
    color: theme.winBgOf(level)
    ColumnLayout {
        id: col
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.leftMargin: 11; anchors.rightMargin: 11; anchors.topMargin: 8
        spacing: 2
        Text {
            objectName: card.titleName
            text: card.title
            color: card.tone
            font.family: theme.font; font.pixelSize: 17; font.weight: Font.DemiBold
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Text {
            objectName: card.textName
            visible: text !== ""
            text: card.text
            color: card.tone
            font.family: theme.font; font.pixelSize: 14
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        ColumnLayout {
            id: more
            visible: children.length > 0
            spacing: 4
            Layout.fillWidth: true
            Layout.topMargin: 2
        }
    }
}
