import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Measuring the video delay: a big square flashes; the camera looks at it.
Popup {
    id: delayPopup
    objectName: "delayPopup"
    modal: true
    anchors.centerIn: Overlay.overlay
    width: Math.min(620, w.width - 40)
    height: Math.min(620, w.height - 40)
    focus: true  // a click outside or Esc closes it and stops the measurement (owner 2.1.14)
    background: Rectangle {
        color: "black"
        radius: 14
    }
    onClosed: videoDelay.stop()
    contentItem: ColumnLayout {
        spacing: 10
        Rectangle {
            objectName: "delaySquare"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: Math.min(parent.width, parent.height - 120)
            Layout.preferredHeight: Layout.preferredWidth
            color: videoDelay.bright ? "white" : "black"
            border.color: "#333"
        }
        PlainText {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: "white"
            font.pixelSize: 15
            text: videoDelay.running ? videoDelay.message + " · " + videoDelay.count + " з " + videoDelay.needed : videoDelay.message
        }
        Button {
            Layout.alignment: Qt.AlignHCenter
            text: videoDelay.running ? "Скасувати" : "Готово"
            onClicked: delayPopup.close()
        }
    }
}
