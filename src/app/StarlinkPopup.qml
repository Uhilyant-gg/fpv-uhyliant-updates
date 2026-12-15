import QtQuick
import QtQuick.Controls

SideSheet {
    id: starlinkPopup
    objectName: "starlinkPopup"
    // The same width, height and margins as «Зв’язок» and «Обладнання»: SideSheet's own (owner 2026-12-15).
    fitHeight: starlinkContent.item ? starlinkContent.item.fitHeight + 34 : 0
    onAboutToShow: starlinkContent.active = true
    contentItem: Loader {
        id: starlinkContent
        objectName: "starlinkContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            StarlinkPanel {
                anchors.fill: parent
                anchors.margins: 16
                onCloseRequested: starlinkPopup.close()
            }
        }
    }
}
