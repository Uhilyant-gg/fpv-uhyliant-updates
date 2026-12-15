import QtQuick
import QtQuick.Controls

CenterPopup {
    id: accountSettingsPopup
    objectName: "accountSettingsPopup"
    readonly property alias content: accountSettingsContent
    maxWidth: 760
    maxHeight: Math.min(720, (accountSettingsContent.item ? accountSettingsContent.item.wantedHeight : 360) + 2 * padding)
    padding: 20
    onClosed: accountSettingsContent.active = false
    contentItem: Loader {
        id: accountSettingsContent
        objectName: "accountSettingsContent"
        active: false
        sourceComponent: Component {
            AccountPanel {
                anchors.fill: parent
                startCameraPassword: w.accountCameraPassword
                onCloseRequested: accountSettingsPopup.close()
            }
        }
    }
}
