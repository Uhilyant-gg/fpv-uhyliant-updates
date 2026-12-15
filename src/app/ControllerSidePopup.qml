import QtQuick
import QtQuick.Controls

SideSheet {
    id: controllerSidePopup
    objectName: "controllerSidePopup"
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
                anchors.margins: 16
                onCloseRequested: controllerSidePopup.close()
                onInstructionsRequested: {
                    controllerSidePopup.close();
                    w.openInstructions("radio", 4);
                }
            }
        }
    }
}
