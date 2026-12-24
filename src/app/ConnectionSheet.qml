import QtQuick
import QtQuick.Controls

SideSheet {
    id: connectionPopup
    objectName: "connectionPopup"
    designed: true
    sheetWidth: 440
    fitHeight: connectionContent.item ? connectionContent.item.fitHeight + 26 : 0
    onAboutToShow: connectionContent.active = true
    onClosed: connectionContent.active = false
    contentItem: Loader {
        id: connectionContent
        active: false
        sourceComponent: Component {
            ConnectionPanel {
                anchors.fill: parent
                transport: player.transport
                history: flightBar.history
                outages: typeof linkDoctor !== "undefined" && linkDoctor ? linkDoctor.outages.length : flightBar.outages
                linkLabel: flightBar.linkKindLabel
                starlink: flightBar.linkKind === "starlink"
                lastCause: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.lastOutageCause : ""
                outageList: linkDoctor.outages
                onCloseRequested: connectionPopup.close()
                onOpenUdpGuide: {
                    connectionPopup.close();
                    w.openInstructions("udp", 2);
                }
                onOpenPreflight: {
                    connectionPopup.close();
                    w.openInstructions("preflight");
                }
                onMeasureDelay: {
                    connectionPopup.close();
                    delayPopup.open();
                    videoDelay.start();
                }
                onOpenHardware: {
                    connectionPopup.close();
                    hardwarePopup.open();
                }
                onOpenCharts: {
                    connectionPopup.close();
                    streamChartsPopup.open();
                }
                onOpenStarlink: {
                    connectionPopup.close();
                    starlinkPopup.open();
                }
            }
        }
    }
}
