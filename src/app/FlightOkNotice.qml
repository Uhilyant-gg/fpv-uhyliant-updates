import QtQuick
import QtQuick.Controls

Popup {
    id: flightOkNotice
    objectName: "flightOkNotice"
    modal: false
    focus: false
    closePolicy: Popup.NoAutoClose
    x: Math.round((w.width - width) / 2)
    y: 24
    padding: 0
    background: Rectangle {
        radius: 10
        color: theme.glass
        border.color: theme.ok
    }
    contentItem: Row {
        leftPadding: 16
        rightPadding: 16
        topPadding: 10
        bottomPadding: 10
        spacing: 8
        Text {
            text: "✓"
            color: theme.ok
            font.pixelSize: 16
            font.bold: true
        }
        Text {
            objectName: "flightOkNoticeText"
            text: blackBox.lastVerdict.notice || "Політ без проблем"
            color: theme.text
            font.pixelSize: 15
        }
    }
    // A click closes it. A handler, not a MouseArea: the Popup's children go into the Row, where anchors are refused
    // («Cannot specify … anchors for items inside Row», Тести 2.1.3).
    TapHandler {
        onTapped: flightOkNotice.close()
    }
}
