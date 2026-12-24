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
    property string hint: ""
    default property alias extra: more.data
    Theme { id: theme }
    readonly property color tone: theme.winTextOf(level)
    Layout.fillWidth: true
    implicitHeight: col.implicitHeight + 16
    radius: 10
    color: theme.winBgOf(level)
    HoverHint { text: card.hint; delay: 700 }
    ColumnLayout {
        id: col
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.leftMargin: 11; anchors.rightMargin: 11; anchors.topMargin: 8
        spacing: 2
        PlainText {
            objectName: card.titleName
            text: card.title
            color: card.tone
            font.family: theme.font; font.pixelSize: 17; font.weight: Font.DemiBold
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        PlainText {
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
            visible: children.length > 1  // the empty item below is always one of them
            spacing: 4
            Layout.fillWidth: true
            Layout.topMargin: 2
            // A layout whose last visible child hides keeps its old height: the green «Пульт» card stood half empty after
            // its three steps went (bench 2.1.45, bug 10). With one item always there it is counted again.
            Item { implicitHeight: 0 }
        }
    }
}
