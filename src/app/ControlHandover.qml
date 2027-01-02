import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One pilot among the group's stations (owner 2026-12-11, «А»), the viewer's side: a small strip under the flight bar says
// who steers the drone; the pilot hands it over from the eye on its flight bar (ViewersButton.qml, owner 2026-12-25) and this
// station accepts; a station may take it («Забрати керування», confirmed) when the pilot's one is silent for 20 s, or on the
// line without steering for as long. The camera's agent decides every change itself.
// A station that only reads says so here, and here only («Лише перегляд», owner 2026-12-11 and 2026-12-31: nothing in the
// middle of the screen): who steers, why there is no video, and the way to the drone.
Item {
    id: root
    property var agent: typeof cameraAgent !== "undefined" ? cameraAgent : null
    readonly property string role: agent ? agent.controlRole : ""
    property bool videoElsewhere: typeof linkMonitor !== "undefined" && linkMonitor !== null && linkMonitor.videoElsewhere === true
    readonly property bool shown: role === "reader" || videoElsewhere
    readonly property bool radioReady: agent !== null && agent.radioReady === true
    property bool allowed: true
    // «Забрати», and «Прийняти» for a tuning knob: what stands in the way is a question the person answers by a second press, not a refusal.
    readonly property bool mayTake: !agent || !agent.handoverHint || agent.handoverAsk === true
    readonly property bool asked: agent !== null && agent.handoverAsked === true
    // On the line but not steering (audit 2026-12-31, M2) is said as such: «мовчить» only when nothing comes from it.
    readonly property string pilotState: agent ? (agent.pilotState || "") : ""
    visible: shown && allowed
    implicitWidth: strip.implicitWidth
    implicitHeight: strip.implicitHeight

    Rectangle {
        id: strip
        objectName: "controlStrip"
        anchors.fill: parent
        implicitWidth: row.implicitWidth + 24
        implicitHeight: row.implicitHeight + 12
        radius: 8
        color: theme.overlay
        border.color: theme.overlayWarn
        RowLayout {
            id: row
            anchors.centerIn: parent
            spacing: 10
            PlainText {
                objectName: "controlWho"
                color: theme.overlayText
                font.pixelSize: 14
                font.bold: true
                text: "Лише перегляд · керує " + (root.agent && root.agent.pilotLabel ? root.agent.pilotLabel : "інша станція")
            }
            PlainText {
                objectName: "controlVideo"
                visible: root.videoElsewhere
                color: theme.overlayDim
                font.pixelSize: 13
                text: "відео, тепловізор і звук ідуть лише їй"
            }
            PlainText {
                objectName: "controlSilent"
                visible: root.role === "reader" && root.pilotState !== ""
                color: theme.overlayWarn
                font.pixelSize: 13
                text: root.pilotState
            }
            Button {
                objectName: "takeOverButton"
                visible: root.role === "reader" && root.agent && root.agent.canTakeOver
                text: "Забрати керування"
                enabled: root.radioReady
                onClicked: takePopup.open()
            }
            PlainText {
                objectName: "takeOverRadio"
                visible: root.role === "reader" && root.agent !== null && root.agent.canTakeOver === true && !root.radioReady
                color: theme.overlayWarn
                font.pixelSize: 13
                text: "Підключіть пульт"
            }
        }
    }

    // Another station offers this one the drone.
    CenterPopup {
        id: offerPopup
        objectName: "offerPopup"
        maxWidth: 480
        maxHeight: Math.max(260, contentItem.implicitHeight + topPadding + bottomPadding)  // the hint is read whole
        readonly property string from: root.agent ? root.agent.offerFrom : ""
        onFromChanged: if (from !== "") open(); else close()
        onClosed: if (from !== "" && root.agent) root.agent.declineOffer()
        contentItem: ColumnLayout {
            spacing: 12
            PlainText {
                objectName: "offerText"
                text: (offerPopup.from.charAt(0).toUpperCase() + offerPopup.from.slice(1)) + " передає вам дрон — прийняти?"
                color: theme.text; font.pixelSize: 17; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            PlainText {
                text: "Після «Прийняти» дрон слухатиме ваш пульт одразу. Пульт має бути увімкнений і в руках."
                color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            PlainText {
                // audit 2.1.26 A1: the radio must match the drone (ARM, modes, throttle) before «Прийняти» is allowed.
                objectName: "offerMatch"
                visible: text !== ""
                text: root.agent ? (root.agent.handoverHint || "") : ""
                color: theme.bad; font.pixelSize: 13; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            PlainText {
                objectName: "offerMessage"
                visible: text !== ""
                text: root.agent ? root.agent.message : ""
                color: theme.warn; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                Button { objectName: "declineOffer"; text: "Ні"; onClicked: offerPopup.close() }
                Button { objectName: "acceptOffer"; text: root.asked ? "Так, усе одно" : "Прийняти"; highlighted: true; enabled: root.mayTake; onClicked: root.agent.acceptOffer() }
            }
        }
    }

    // «Забрати керування»: only when the camera would give the drone away (canTakeOver), confirmed.
    CenterPopup {
        id: takePopup
        objectName: "takeOverPopup"
        maxWidth: 480
        maxHeight: Math.max(250, contentItem.implicitHeight + topPadding + bottomPadding)
        // The pilot steers again (or the drone is ours already): nothing to take, the question goes by itself.
        readonly property bool possible: root.role === "reader" && root.agent !== null && root.agent.canTakeOver === true
        onPossibleChanged: if (!possible) close()
        onClosed: if (root.agent) root.agent.forgetAsked()
        contentItem: ColumnLayout {
            spacing: 12
            PlainText {
                objectName: "takeOverText"
                text: root.agent ? (root.agent.pilotLabel.charAt(0).toUpperCase() + root.agent.pilotLabel.slice(1)) + " " + root.pilotState + ". Забрати керування?" : ""
                color: theme.text; font.pixelSize: 17; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            PlainText {
                text: "Дрон слухатиме ваш пульт. Та станція далі лише бачитиме: «Керування забрала …»."
                color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            PlainText {
                objectName: "takeOverMatch"
                visible: text !== ""
                text: root.agent ? (root.agent.handoverHint || "") : ""
                color: theme.bad; font.pixelSize: 13; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                Button { text: "Ні"; onClicked: takePopup.close() }
                Button { objectName: "confirmTakeOver"; text: root.asked ? "Так, усе одно" : "Так"; highlighted: true; enabled: root.mayTake; onClicked: { root.agent.takeOver(); if (!root.asked) takePopup.close() } }
            }
        }
    }
}
