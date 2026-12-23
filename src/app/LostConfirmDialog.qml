import QtQuick
import QtQuick.Controls

// «Втрачено» (owner, 2026-12-05): one confirmation, then the station archives the camera and closes its access.
Dialog {
    id: lostConfirm
    objectName: "lostConfirm"
    modal: true
    // A question: only its buttons answer it, never a click outside or Esc (owner 2.1.14).
    closePolicy: Popup.NoAutoClose
    anchors.centerIn: Overlay.overlay
    title: "Дрон втрачено?"
    standardButtons: Dialog.Cancel
    // The camera that flew (owner, 2026-12-08: «Втрачено» is in «Підсумок польоту», after the flight screen).
    property string deviceId: ""
    property string deviceName: ""
    function ask(id, name) {
        deviceId = id;
        deviceName = name;
        open();
    }
    Column {
        spacing: 14
        width: 420
        PlainText {
            objectName: "lostConfirmText"
            width: parent.width
            text: "Камера «" + (lostConfirm.deviceName || "") + "» піде в архів як втрачена. Станція сама:\n• зупинить керування дроном через станцію;\n• запише останню точку дрона, хто й коли натиснув;\n• прибере камеру з мережі групи й перестане приймати її відео;\n• більше не підключатиметься до неї.\nПовернути камеру можна з архіву (її варто перепрошити)."
            color: fg
            wrapMode: Text.Wrap
        }
        Button {
            objectName: "lostConfirmYes"
            text: "Так, втрачено"
            onClicked: {
                var id = lostConfirm.deviceId;
                lostConfirm.close();
                cameraLost.markLost(id);  // the drone's last position: kept from the flight
                if (connected && devicesModel.activeId === id)
                    disconnectDevice();
                homePanel.openArchive();  // the archive card says what was done
            }
            contentItem: PlainText {
                text: parent.text
                font: parent.font
                color: "white"
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }
            background: Rectangle {
                radius: 7
                color: theme.bad
            }
        }
    }
}
