import QtQuick
import QtQuick.Controls

CenterPopup {
    id: osdSettingsPopup
    objectName: "osdSettingsPopup"
    readonly property alias content: osdSettingsLoader
    maxWidth: 760
    maxHeight: 900
    fill: theme.winBg
    edge: theme.winBorderStrong
    onAboutToShow: osdSettingsLoader.active = true
    contentItem: Loader {
        id: osdSettingsLoader
        objectName: "osdSettingsLoader"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            OsdSettingsPanel {
                anchors.fill: parent
                anchors.margins: 16
                // The preview (owner 2026-12-10): the main video's live picture under the real OSD.
                videoSource: videoOut
                videoPlaying: !w.setupMode && w.vd.state === "playing"
                previewVideo: w.vd
                previewIpLink: flightOsd.ipLink
                previewIpControl: flightOsd.ipControl
                onCloseRequested: osdSettingsPopup.close()
                onArrangeOnScreen: {
                    osdSettingsPopup.close();
                    if (!w.connected && !w.setupMode)
                        setupScreen.start();
                    w.startOsdMove();
                }
            }
        }
    }
}
