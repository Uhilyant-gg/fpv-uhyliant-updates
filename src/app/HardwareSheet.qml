import QtQuick
import QtQuick.Controls

SideSheet {
    id: hardwarePopup
    objectName: "hardwarePopup"
    designed: true
    sheetWidth: 360
    fitHeight: hardwareContent.item ? hardwareContent.item.fitHeight + 26 : 0
    onAboutToShow: hardwareContent.active = true
    onClosed: hardwareContent.active = false
    contentItem: Loader {
        id: hardwareContent
        objectName: "hardwareContent"
        active: false
        sourceComponent: Component {
            HardwarePanel {
                anchors.fill: parent
                video: videoRuntime.diagnostics
                decoder: player.decoder
                telemetry: telemetryRuntime.fields
                onCloseRequested: hardwarePopup.close()
                onOpenStarlink: starlinkPopup.open()
                onOpenConnection: connectionPopup.open()
                onOpenPresets: videoPresetsPopup.open()
                onOpenBroadcast: {
                    hardwarePopup.close();
                    w.openStationSettings("broadcast");
                }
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
