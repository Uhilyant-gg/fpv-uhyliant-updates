import QtQuick

// A small outlined button of the window design (approved 2026-12-15): «Виміряти точно», «Скопіювати звіт», «Пресет».
// `primary` fills it blue (the one action the station asks the pilot for); `danger` paints the text red;
// `warning` fills it amber (going on although not everything is ready: «Летіти»).
Rectangle {
    id: button
    property string text: ""
    property bool primary: false
    property bool danger: false
    property bool warning: false
    property string hint: ""
    signal clicked()
    Theme { id: theme }
    implicitWidth: label.implicitWidth + 26
    implicitHeight: Math.max(32, label.implicitHeight + 12)
    radius: 8
    opacity: enabled ? 1 : 0.5
    color: warning ? (hover.hovered ? Qt.lighter(theme.winWarnFill, 1.1) : theme.winWarnFill) : primary ? (hover.hovered ? Qt.lighter(theme.winAccentFill, 1.1) : theme.winAccentFill) : (hover.hovered ? theme.winTile : "transparent")
    border.width: primary || warning ? 0 : 1
    border.color: theme.winBorderStrong
    PlainText {
        id: label
        anchors.centerIn: parent
        // A button narrower than its words (a narrow window, a wider font) wraps them instead of leaving the card.
        width: Math.min(implicitWidth, Math.max(0, button.width - 26))
        wrapMode: Text.WordWrap
        horizontalAlignment: Text.AlignHCenter
        text: button.text
        color: button.warning ? "#1b2027" : button.primary ? "#ffffff" : (button.danger ? theme.winBadText : theme.winText)
        font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold
    }
    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: button.clicked() }
    HoverHint { text: button.hint; delay: 700 }
}
