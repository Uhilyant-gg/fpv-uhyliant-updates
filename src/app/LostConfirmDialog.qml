import QtQuick

// «Втрачено» (owner, 2026-12-05): one confirmation, then the station archives the camera and closes its access.
AskPopup {
    id: lostConfirm
    objectName: "lostConfirm"
    heading: "Дрон втрачено?"
    confirmText: "Так, втрачено"
    textName: "lostConfirmText"
    cancelName: "lostConfirmCancel"
    confirmName: "lostConfirmYes"
    message: "Камера «" + (lostConfirm.deviceName || "") + "» піде в архів як втрачена. Станція сама:\n• зупинить керування дроном через станцію;\n• запише останню точку дрона, хто й коли натиснув;\n• прибере камеру з мережі групи й перестане приймати її відео;\n• більше не підключатиметься до неї.\nПовернути камеру можна з архіву (її варто перепрошити)."
    // The camera that flew (owner, 2026-12-08: «Втрачено» is in «Підсумок польоту», after the flight screen).
    property string deviceId: ""
    property string deviceName: ""
    function ask(id, name) {
        deviceId = id;
        deviceName = name;
        open();
    }
    onConfirmed: {
        cameraLost.markLost(lostConfirm.deviceId);  // the drone's last position: kept from the flight
        if (connected && devicesModel.activeId === lostConfirm.deviceId)
            disconnectDevice();
        homePanel.openArchive();  // the archive card says what was done
    }
}
