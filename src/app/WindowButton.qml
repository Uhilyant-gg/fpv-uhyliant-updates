import QtQuick

// A small outlined button of the window design (approved 2026-12-15): «Виміряти точно», «Скопіювати звіт», «Пресет».
// `primary` fills it blue (the one action the station asks the pilot for); `danger` paints the text red.
Rectangle {
    id: button
    property string text: ""
    property bool primary: false
    property bool danger: false
    property string hint: ""
    signal clicked()
    Theme { id: theme }
    implicitWidth: label.implicitWidth + 20
    implicitHeight: label.implicitHeight + 8
    radius: 8
    opacity: enabled ? 1 : 0.5
    color: primary ? (hover.hovered ? Qt.lighter(theme.winAccentFill, 1.1) : theme.winAccentFill) : (hover.hovered ? theme.winTile : "transparent")
    border.width: primary ? 0 : 1
    border.color: theme.winBorderStrong
    Text {
        id: label
        anchors.centerIn: parent
        text: button.text
        color: button.primary ? "#ffffff" : (button.danger ? theme.winBadText : theme.winText)
        font.family: theme.font; font.pixelSize: 11; font.weight: Font.DemiBold
    }
    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: button.clicked() }
    HoverHint { text: button.hint; delay: 700 }
}
