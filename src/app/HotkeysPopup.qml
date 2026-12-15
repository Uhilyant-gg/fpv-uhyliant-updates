import QtQuick
import QtQuick.Controls

CenterPopup {
    id: hotkeysPopup
    objectName: "hotkeysPopup"
    maxWidth: 720
    maxHeight: 760
    contentItem: HotkeysPanel {
        anchors.fill: parent
        anchors.margins: 16
        flight: pages.currentIndex === 1
        onCloseRequested: hotkeysPopup.close()
    }
}
