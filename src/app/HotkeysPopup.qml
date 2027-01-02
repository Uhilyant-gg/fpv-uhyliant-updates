import QtQuick
import QtQuick.Controls

CenterPopup {
    id: hotkeysPopup
    objectName: "hotkeysPopup"
    maxWidth: 720
    maxHeight: 760
    contentItem: HotkeysPanel {
        id: panel
        anchors.fill: parent
        anchors.margins: 16
        onCloseRequested: hotkeysPopup.close()
    }
    // The closed window does not follow the page: its whole list was built anew in the same moment the flight opens.
    Binding {
        target: panel
        property: "flight"
        value: pages.currentIndex === 1
        when: hotkeysPopup.visible
        restoreMode: Binding.RestoreNone
    }
}
