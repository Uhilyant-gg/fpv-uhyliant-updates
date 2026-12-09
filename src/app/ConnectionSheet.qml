import QtQuick
import QtQuick.Controls

SideSheet {
    id: connectionPopup
    objectName: "connectionPopup"
    stays: true
    onAboutToShow: connectionContent.active = true
    onClosed: connectionContent.active = false
    contentItem: Loader {
        id: connectionContent
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            ConnectionPanel {
                anchors.fill: parent
                anchors.margins: 16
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
                    w.openInstructions("udp");
                }
                onMeasureDelay: {
                    connectionPopup.close();
                    delayPopup.open();
                    videoDelay.start();
                }
                onOpenStarlink: {
                    connectionPopup.close();
                    starlinkPopup.open();
                }
            }
        }
    }
}
