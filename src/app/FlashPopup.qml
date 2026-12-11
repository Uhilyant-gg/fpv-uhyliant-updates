import QtQuick
import QtQuick.Controls

CenterPopup {
    id: flashPopup
    objectName: "flashPopup"
    maxWidth: 1000
    maxHeight: 760
    fill: theme.glassDense
    onAboutToShow: flashContent.active = true
    onClosed: flashContent.active = false
    contentItem: Loader {
        id: flashContent
        anchors.fill: parent
        anchors.margins: 16
        active: false
        sourceComponent: Component {
            CameraFlashPanel {
                onCloseRequested: flashPopup.close()
            }
        }
    }
}
