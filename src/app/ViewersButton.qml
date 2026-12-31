import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The pilot's side of «one pilot among the group's stations» (owner 2026-12-25): an eye with the number of the stations
// that watch this camera, on the flight bar only while there is one (nothing over the video). A click lists them; «Передати» offers
// the drone to that one; until it accepts the same place says so and lets the offer be taken back. The camera's agent decides every
// change itself. The other side (the viewer's strip, its question and «Забрати керування») is ControlHandover.qml.
Button {
    id: root
    objectName: "viewersButton"
    property var agent: typeof cameraAgent !== "undefined" ? cameraAgent : null
    readonly property var stations: agent && agent.stations ? agent.stations : []
    readonly property var offer: agent && agent.offer ? agent.offer : ({})
    readonly property bool offering: offer.station !== undefined
    // Straight from the agent: the last viewer gone and an offer made in one change must not hide it for a moment.
    readonly property bool shown: !!agent && agent.controlRole === "pilot" && ((agent.stations || []).length > 0 || (agent.offer || {}).station !== undefined)
    // For the flight screen's one «click outside / Esc closes» (FlightCatcher.qml).
    readonly property Popup listPopup: list
    function named(label) { return String(label || "").charAt(0).toUpperCase() + String(label || "").slice(1) }
    visible: shown
    // Handed over, or nobody watches any more: nothing to list.
    onShownChanged: if (!shown) list.close()
    implicitWidth: 44
    implicitHeight: theme.target
    flat: true
    padding: 0
    focusPolicy: Qt.NoFocus
    Accessible.name: "Дивляться: " + stations.length + ". Передати керування"
    background: Rectangle { radius: 7; color: root.hovered || list.opened ? theme.surface2 : "transparent"; border.color: root.offering ? theme.busy : (root.hovered || list.opened ? theme.line : "transparent") }
    contentItem: Item {
        Row {
            anchors.centerIn: parent
            spacing: 3
            Icon { anchors.verticalCenter: parent.verticalCenter; name: "eye"; size: 22; color: root.offering ? theme.busy : theme.text }
            PlainText { objectName: "viewersCount"; anchors.verticalCenter: parent.verticalCenter; text: root.stations.length; color: root.offering ? theme.busy : theme.text; font.pixelSize: 14; font.bold: true }
        }
    }
    HoverHint { visible: !list.opened; text: "Ви керуєте. Інших станцій дивиться: " + root.stations.length + ". Натисніть, щоб передати керування: дрон перейде до вибраної станції, коли там натиснуть «Прийняти»." }
    onClicked: list.opened ? list.close() : list.open()

    Popup {
        id: list
        objectName: "viewersList"
        y: root.height + 4
        width: 340
        margins: 8  // whole on the screen at any width of the bar
        padding: 12
        // Closed by a click outside or Esc through Main.qml's flightCatcher, as the other flight windows.
        closePolicy: Popup.NoAutoClose
        background: Rectangle { color: theme.surface; border.color: theme.lineStrong; radius: 10 }
        contentItem: ColumnLayout {
            spacing: 8
            PlainText {
                objectName: "viewersTitle"
                text: root.offering ? "Чекаю відповіді: " + root.offer.label + " ·\u00a0" + root.offer.leftS + "\u00a0с" : "Дивляться: " + root.stations.length
                color: theme.text; font.pixelSize: 15; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            PlainText {
                objectName: "viewersNote"
                text: root.offering ? "Поки не прийме, керуєте ви." : "Кому передати керування?"
                color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Repeater {
                model: root.offering ? [] : root.stations
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 8
                    PlainText { objectName: "viewerName_" + modelData.id; text: root.named(modelData.label); color: theme.text; font.pixelSize: 14; wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight; Layout.fillWidth: true }
                    Button {
                        objectName: "handOverTo_" + modelData.id
                        text: "Передати"
                        focusPolicy: Qt.NoFocus
                        onClicked: root.agent.offerTo(modelData.id)
                    }
                }
            }
            Button {
                objectName: "cancelOfferButton"
                visible: root.offering
                text: "Скасувати"
                focusPolicy: Qt.NoFocus
                Layout.alignment: Qt.AlignRight
                onClicked: root.agent.cancelOffer()
            }
        }
    }
}
