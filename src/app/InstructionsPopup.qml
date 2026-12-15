import QtQuick
import QtQuick.Controls

CenterPopup {
    id: instructionsPopup
    objectName: "instructionsPopup"
    maxWidth: 760
    maxHeight: 820
    // Long texts: a dense background, nothing of the screen behind shows through the words.
    fill: theme.glassDense
    onAboutToShow: instructionsContent.active = true
    onClosed: instructionsContent.active = false
    contentItem: Loader {
        id: instructionsContent
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            InstructionsPanel {
                anchors.fill: parent
                anchors.margins: 16
                transport: player.transport
                video: videoRuntime.diagnostics
                telemetry: telemetryRuntime.fields
                openKey: w.instructionsGuide
                openStep: w.instructionsStep
                onCloseRequested: instructionsPopup.close()
            }
        }
    }
}
