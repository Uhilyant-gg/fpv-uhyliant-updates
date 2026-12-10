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
    readonly property bool armed: t.armed === true && t.connected === true
    readonly property bool flying: w.watchFlying === true
    ColumnLayout {
        width: parent.width
        spacing: 12
        Text {
            text: quitConfirm.flying ? "Дрон у польоті — справді закрити?" : "Вийти з FPV Uhyliant?"
            color: fg
            font.pixelSize: 22
            font.bold: true
        }
        Text {
            text: quitConfirm.flying ? "Станція закриється: керування по IP зупиниться, і дрон поведеться як при втраті зв’язку (failsafe польотника). Відео й телеметрія на станції зникнуть." : quitConfirm.armed ? "Дрон заармлено. Після виходу на станції зникнуть відео й телеметрія; на сам дрон це не впливає." : (connected ? "Відео й телеметрія на станції зупиняться. Запис і чорна скринька збережуться." : "Програму буде закрито.")
            color: quitConfirm.armed || quitConfirm.flying ? theme.bad : sub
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
                text: quitConfirm.flying ? "Закрити" : "Вийти"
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
