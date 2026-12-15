import QtQuick
import QtQuick.Controls

SideSheet {
    id: starlinkPopup
    objectName: "starlinkPopup"
    // Narrower than the other side windows: the video stays visible on the left (owner 2026-12-15).
    width: Math.min(440, w.width - 40)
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
