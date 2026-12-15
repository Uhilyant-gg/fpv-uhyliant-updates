import QtQuick
import QtQuick.Controls

SideSheet {
    id: starlinkPopup
    objectName: "starlinkPopup"
    onAboutToShow: starlinkContent.active = true
    contentItem: Loader {
        id: starlinkContent
        objectName: "starlinkContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            StarlinkPanel {
                anchors.fill: parent
                anchors.margins: 16
                onCloseRequested: starlinkPopup.close()
            }
        }
    }
}
