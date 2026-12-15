import QtQuick
import QtQuick.Controls

SideSheet {
    id: starlinkPopup
    objectName: "starlinkPopup"
    // The approved window design (owner 2026-12-15): 640 px wide, the window colour, the panel fills the sheet.
    designed: true
    sheetWidth: 640
    fitHeight: starlinkContent.item ? starlinkContent.item.fitHeight + 26 : 0
    onAboutToShow: starlinkContent.active = true
    onClosed: starlinkContent.active = false
    contentItem: Loader {
        id: starlinkContent
        objectName: "starlinkContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            StarlinkPanel {
                anchors.fill: parent
                onCloseRequested: starlinkPopup.close()
            }
        }
    }
}
