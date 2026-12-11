import QtQuick
import QtQuick.Controls

CenterPopup {
    id: cameraAddPopup
    objectName: "cameraAddPopup"
    readonly property bool wanted: typeof cameraAdd !== "undefined" && cameraAdd !== null && cameraAdd.shown
    maxWidth: cameraAddContent.item && cameraAddContent.item.adapter ? 1000 : 620
    maxHeight: cameraAddContent.item && cameraAddContent.item.adapter ? 760 : (cameraAddContent.item ? Math.min(640, Math.max(220, cameraAddContent.item.contentHeight + 70)) : 520)
    fill: theme.glassDense
    onWantedChanged: wanted ? open() : close()
    // A click outside or Esc closes it the way its «Закрити» does (camera_add.close: flashing goes on by itself).
    onClosed: if (wanted) cameraAdd.close()
    contentItem: Loader {
        id: cameraAddContent
        anchors.fill: parent
        anchors.margins: 20
        active: cameraAddPopup.wanted
        sourceComponent: Component {
            CameraAddDialog {}
        }
    }
}
