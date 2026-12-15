import QtQuick
import QtQuick.Controls

SideSheet {
    id: hardwarePopup
    objectName: "hardwarePopup"
    fitHeight: hardwareContent.item ? hardwareContent.item.fitHeight + 34 : 0
    onAboutToShow: hardwareContent.active = true
    contentItem: Loader {
        id: hardwareContent
        objectName: "hardwareContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            HardwarePanel {
                anchors.fill: parent
                anchors.margins: 16
                video: videoRuntime.diagnostics
                decoder: player.decoder
                telemetry: telemetryRuntime.fields
                onCloseRequested: hardwarePopup.close()
                onOpenStarlink: starlinkPopup.open()
                onOpenConnection: connectionPopup.open()
                onOpenPresets: videoPresetsPopup.open()
                onOpenRecording: {
                    hardwarePopup.close();
                    w.openStationSettings("recording");
                }
                // «Пульт» is a line here (owner, 2026-12-05 «менше кнопок»): its ▸ opens the sticks and switches.
                onOpenController: {
                    hardwarePopup.close();
                    controllerSidePopup.open();
                }
            }
        }
    }
}
