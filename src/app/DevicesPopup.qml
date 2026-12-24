import QtQuick
import QtQuick.Controls

Popup {
    id: devices
    objectName: "devices"
    modal: true
    focus: true  // Esc closes it (owner 2.1.14)
    anchors.centerIn: Overlay.overlay
    width: Math.min(960, w.width - 40)
    height: Math.min(660, w.height - 60)
    background: Rectangle {
        color: theme.glassDense
        border.color: theme.lineStrong
        radius: 14
    }
    onAboutToShow: {
        devicesContent.active = true;
        if (!devicesModel.scanning)  // every time it opens, then again by itself (DevicesPanel)
            devicesModel.discoverOpenIPC();
    }
    contentItem: Loader {
        id: devicesContent
        objectName: "devicesContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            DevicesPanel {
                anchors.fill: parent
                anchors.margins: 18
                onCloseRequested: devices.close()
                onFlashRequested: {
                    devices.close();
                    flashPopup.open();
                }
            }
        }
    }
}
