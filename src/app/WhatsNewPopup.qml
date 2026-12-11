import QtQuick
import QtQuick.Controls

CenterPopup {
    id: whatsNewPopup
    objectName: "whatsNewPopup"
    maxWidth: 760
    maxHeight: 760
    contentItem: WhatsNewPanel {
        anchors.fill: parent
        anchors.margins: 16
        onCloseRequested: whatsNewPopup.close()
    }
}
