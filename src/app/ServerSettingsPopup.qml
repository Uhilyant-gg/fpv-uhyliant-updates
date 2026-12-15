import QtQuick
import QtQuick.Controls

CenterPopup {
    id: serverSettingsPopup
    objectName: "serverSettingsPopup"
    readonly property alias content: serverSettingsContent
    maxWidth: 760
    maxHeight: Math.min(800, (serverSettingsContent.item ? serverSettingsContent.item.wantedHeight : 360) + 2 * padding)
    padding: 20
    onClosed: serverSettingsContent.active = false
    contentItem: Loader {
        id: serverSettingsContent
        objectName: "serverSettingsContent"
        active: false
        sourceComponent: Component {
            ServerPanel {
                anchors.fill: parent
                onCloseRequested: serverSettingsPopup.close()
            }
        }
    }
}
