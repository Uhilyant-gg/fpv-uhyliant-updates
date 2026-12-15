import QtQuick
import QtQuick.Controls

SideSheet {
    id: controllerSidePopup
    objectName: "controllerSidePopup"
    designed: true
    sheetWidth: 360
    fitHeight: controllerSideContent.item ? controllerSideContent.item.fitHeight + 26 : 0
    onAboutToShow: controllerSideContent.active = true
    onClosed: controllerSideContent.active = false
    contentItem: Loader {
        id: controllerSideContent
        objectName: "controllerSideContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            ControllerPanel {
                anchors.fill: parent
                onCloseRequested: controllerSidePopup.close()
                onInstructionsRequested: {
                    controllerSidePopup.close();
                    w.openInstructions("radio", 4);
                }
            }
        }
    }
}
