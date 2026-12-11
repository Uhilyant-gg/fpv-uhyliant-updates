import QtQuick
import QtQuick.Controls

SideSheet {
    id: videoPresetsPopup
    objectName: "videoPresetsPopup"
    onAboutToShow: videoPresetsContent.active = true
    contentItem: Loader {
        id: videoPresetsContent
        objectName: "videoPresetsContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            VideoPresetsPanel {
                anchors.fill: parent
                anchors.margins: 16
                onCloseRequested: videoPresetsPopup.close()
            }
        }
    }
}
