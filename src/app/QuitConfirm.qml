import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: quitConfirm
    objectName: "quitConfirm"
    modal: true
    // A question: only its buttons answer it, never a click outside or Esc (owner 2.1.14).
    closePolicy: Popup.NoAutoClose
    anchors.centerIn: Overlay.overlay
    width: Math.min(460, w.width - 40)
    padding: 22
    background: Rectangle {
        color: theme.glass
        radius: 14
        border.color: theme.lineStrong
    }
    readonly property bool armed: telemetryRuntime.fields.armed === true && telemetryRuntime.fields.connected === true
    // This station's radio steers a drone that is not known to be on the ground: leaving ends that (camera_agent).
    readonly property string warning: w.mayBeArmed() && typeof cameraAgent !== "undefined" && cameraAgent !== null ? (cameraAgent.leaveWarning || "") : ""
    ColumnLayout {
        width: parent.width
        spacing: 12
        PlainText {
            text: "Вийти з FPV Uhyliant?"
            color: fg
            font.pixelSize: 22
            font.bold: true
        }
        PlainText {
            objectName: "quitConfirmText"
            text: quitConfirm.warning !== "" ? (quitConfirm.armed ? "Мотори увімкнено. " : "Мотори можуть бути увімкнені. ") + quitConfirm.warning
                : quitConfirm.armed ? "Мотори увімкнено. На станції зникнуть відео й дані польотника; керує ним не ця станція, тож на сам дрон це не вплине." : (connected ? "Відео й дані польотника на станції зупиняться. Запис і чорна скринька збережуться." : "Програму буде закрито.")
            color: quitConfirm.armed || quitConfirm.warning !== "" ? theme.bad : sub
            wrapMode: Text.Wrap
            Layout.fillWidth: true
            font.pixelSize: 14
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item {
                Layout.fillWidth: true
            }
            Button {
                objectName: "quitCancel"
                text: "Скасувати"
                Layout.preferredHeight: theme.target
                onClicked: quitConfirm.close()
            }
            Button {
                objectName: "quitAccept"
                text: "Вийти"
                font.bold: true
                Layout.preferredHeight: theme.target
                onClicked: {
                    quitConfirm.close();
                    w.closingDown = true;
                    w.close();
                }
                background: Rectangle {
                    radius: theme.radius
                    color: parent.hovered ? theme.badTint : theme.surface2
                    border.color: theme.bad
                }
            }
        }
    }
}
