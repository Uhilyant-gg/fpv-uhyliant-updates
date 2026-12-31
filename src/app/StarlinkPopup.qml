import QtQuick
import QtQuick.Controls

SideSheet {
    id: starlinkPopup
    objectName: "starlinkPopup"
    // The approved window design (owner 2026-12-15): 640 px wide, the window colour, the panel fills the sheet.
    designed: true
    // One column on a small screen: two would cover most of the video.
    sheetWidth: w.width < 1400 ? 440 : 760
    fitHeight: starlinkContent.item ? starlinkContent.item.fitHeight + 26 : 0
    // Opened from the message «Starlink: потрібен перезапуск · арм заборонено»: scrolled to «Керування антеною».
    property bool atControls: false
    function openAtControls() {
        atControls = true;
        if (opened && starlinkContent.item)
            starlinkContent.item.showControls();
        else
            open();
    }
    onAboutToShow: starlinkContent.active = true
    onOpened: if (atControls && starlinkContent.item) Qt.callLater(starlinkContent.item.showControls)
    onClosed: {
        starlinkContent.active = false;
        atControls = false;
    }
    contentItem: Loader {
        id: starlinkContent
        objectName: "starlinkContent"
        active: false
        sourceComponent: Component {
            StarlinkPanel {
                anchors.fill: parent
                onCloseRequested: starlinkPopup.close()
            }
        }
    }
}
