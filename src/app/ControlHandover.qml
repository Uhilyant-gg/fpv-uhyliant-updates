import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One pilot among the group's stations (owner 2026-12-11, «А»): a small strip under the flight bar says who steers the
// drone; the pilot hands it over («Передати керування» → a station → that station accepts); a station whose pilot has
// been silent ≥10 s may take it («Забрати керування», confirmed). The camera's agent decides every change itself.
// A station that only reads says so here first («Лише перегляд», owner 2026-12-11): this strip is its way to the drone.
Item {
    id: root
    property var agent: typeof cameraAgent !== "undefined" ? cameraAgent : null
    readonly property string role: agent ? agent.controlRole : ""
    readonly property var stations: agent ? agent.stations : []
    readonly property var offer: agent ? agent.offer : ({})
    readonly property bool offering: offer && offer.station !== undefined
    readonly property bool shown: role === "reader" || (role === "pilot" && (stations.length > 0 || offering))
    property bool allowed: true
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
        border.color: root.role === "pilot" ? theme.overlayOk : theme.overlayWarn
        RowLayout {
            id: row
            anchors.centerIn: parent
            spacing: 10
            PlainText {
                objectName: "controlWho"
                color: theme.overlayText
                font.pixelSize: 14
                font.bold: true
                text: root.role === "pilot" ? (root.offering ? "Ви керуєте · чекаю відповіді станції «" + root.offer.station + "»… " + root.offer.leftS + " с" : "Ви керуєте") : "Лише перегляд · керує " + (root.agent ? root.agent.pilotLabel : "")
            }
            PlainText {
                objectName: "controlSilent"
                visible: root.role === "reader" && root.agent && root.agent.pilotSilentS >= 3
                color: theme.overlayWarn
                font.pixelSize: 13
                text: root.agent ? "мовчить " + root.agent.pilotSilentS + " с" : ""
            }
            Button {
                objectName: "handOverButton"
                visible: root.role === "pilot" && !root.offering && root.stations.length > 0
                text: "Передати керування"
                onClicked: pickPopup.open()
            }
            Button {
                objectName: "cancelOfferButton"
                visible: root.role === "pilot" && root.offering
                text: "Скасувати"
                onClicked: root.agent.cancelOffer()
            }
            Button {
                objectName: "takeOverButton"
                visible: root.role === "reader" && root.agent && root.agent.canTakeOver
                text: "Забрати керування"
                onClicked: takePopup.open()
            }
        }
    }

    // «Передати керування»: which station of the group gets the drone.
    CenterPopup {
        id: pickPopup
        objectName: "handOverPopup"
        maxWidth: 460
        maxHeight: 420
        contentItem: ColumnLayout {
            spacing: 10
            RowLayout {
                PlainText { text: "Передати керування"; color: theme.text; font.pixelSize: 18; font.bold: true; Layout.fillWidth: true }
                Button { objectName: "handOverClose"; text: "✕"; flat: true; onClicked: pickPopup.close() }
            }
            PlainText {
                text: "Дрон перейде до вибраної станції, коли там натиснуть «Прийняти». Поки ні — керуєте ви; без відповіді 15 с усе лишається як є."
                color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Repeater {
                model: root.stations
                delegate: Button {
                    objectName: "handOverTo_" + modelData.id
                    Layout.fillWidth: true
                    text: modelData.label
                    onClicked: { root.agent.offerTo(modelData.id); pickPopup.close() }
                }
            }
            PlainText { visible: root.stations.length === 0; text: "Інших станцій групи на цій камері зараз немає."; color: theme.textDim; font.pixelSize: 13 }
            Item { Layout.fillHeight: true }
        }
    }

    // Another station offers this one the drone.
    CenterPopup {
        id: offerPopup
        objectName: "offerPopup"
        maxWidth: 480
        maxHeight: 260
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
                Button { objectName: "acceptOffer"; text: "Прийняти"; highlighted: true; enabled: !root.agent || !root.agent.handoverHint; onClicked: root.agent.acceptOffer() }
            }
        }
    }

    // «Забрати керування»: only after the pilot station has been silent ≥10 s, confirmed.
    CenterPopup {
        id: takePopup
        objectName: "takeOverPopup"
        maxWidth: 480
        maxHeight: 250
        // The pilot is back (or the drone is ours already): nothing to take, the question goes by itself.
        readonly property bool possible: root.role === "reader" && root.agent !== null && root.agent.canTakeOver === true
        onPossibleChanged: if (!possible) close()
        contentItem: ColumnLayout {
            spacing: 12
            PlainText {
                objectName: "takeOverText"
                text: root.agent ? (root.agent.pilotLabel.charAt(0).toUpperCase() + root.agent.pilotLabel.slice(1)) + " мовчить " + root.agent.pilotSilentS + " с. Забрати керування?" : ""
                color: theme.text; font.pixelSize: 17; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            PlainText {
                text: "Дрон слухатиме ваш пульт. Та станція, коли повернеться, лише бачитиме: «Керування забрала …»."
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
                Button { objectName: "confirmTakeOver"; text: "Так"; highlighted: true; enabled: !root.agent || !root.agent.handoverHint; onClicked: { root.agent.takeOver(); takePopup.close() } }
            }
        }
    }
}
