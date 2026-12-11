import QtQuick
import QtQuick.Controls

CenterPopup {
    id: updatePopup
    objectName: "updatePopup"
    maxWidth: 740
    maxHeight: 580
    onAboutToShow: updateContent.active = true
    contentItem: Loader {
        id: updateContent
        objectName: "updateContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            UpdatePanel {
                anchors.fill: parent
                anchors.margins: 18
                onCloseRequested: updatePopup.close()
            }
        }
    }
}
