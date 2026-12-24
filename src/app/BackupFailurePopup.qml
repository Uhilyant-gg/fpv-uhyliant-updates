import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: backupFailurePopup
    property alias message: backupFailureText.text
    modal: true
    focus: true  // Esc closes it (owner 2.1.14)
    anchors.centerIn: Overlay.overlay
    width: Math.min(500, w.width - 40)
    padding: 18
    background: Rectangle {
        color: theme.glassDense
        border.color: theme.bad
        radius: 12
    }
    contentItem: ColumnLayout {
        spacing: 12
        PlainText {
            id: backupFailureText
            color: fg
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Button {
            text: "Зрозуміло"
            onClicked: backupFailurePopup.close()
        }
    }
}
