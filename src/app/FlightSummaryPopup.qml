import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: flightSummaryPopup
    objectName: "flightSummaryPopup"
    modal: true
    focus: true  // Esc closes it (owner 2.1.14)
    // A click outside closes it, but not in its first second: the second click of a double click on «⏏ Вийти» (or a
    // quick click on the home screen) closed it before the pilot saw it (owner 2026-12-12: «він має бути завжди»).
    property bool settled: false
    closePolicy: settled ? Popup.CloseOnEscape | Popup.CloseOnPressOutside : Popup.CloseOnEscape
    onAboutToShow: {
        settled = false;
        settleTimer.restart();
    }
    Timer {
        id: settleTimer
        interval: 1000
        onTriggered: flightSummaryPopup.settled = true
    }
    // «Підключитися знову» (owner 2026-12-15): back to the same camera's flight screen, as «▶ Політ» does.
    signal reconnect(string deviceId)
    readonly property bool shortVisit: blackBox.lastSummary.short === true
    anchors.centerIn: Overlay.overlay
    // As wide as its row of buttons (they went past the frame at 600), never wider than the window.
    width: Math.min(Math.max(600, implicitContentWidth + leftPadding + rightPadding), w.width - 40)
    padding: 18
    readonly property string level: blackBox.lastVerdict.level || "warn"
    readonly property color levelColor: level === "bad" ? theme.bad : level === "ok" ? theme.ok : theme.warn
    background: Rectangle {
        color: theme.glassDense
        border.color: theme.lineStrong
        radius: 14
    }
    contentItem: ColumnLayout {
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            PlainText {
                text: "Підсумок польоту"
                color: theme.text
                font.pixelSize: 20
                font.bold: true
            }
            Item {
                Layout.fillWidth: true
            }
            PlainText {
                text: (blackBox.lastSummary.camera || "") + (blackBox.lastSummary.started ? " · " + blackBox.lastSummary.started : "")
                color: theme.textDim
                font.pixelSize: 13
            }
            Button {
                objectName: "flightSummaryClose"
                text: "✕"
                flat: true
                onClicked: flightSummaryPopup.close()
            }
        }
        // 1. The verdict, coloured.
        Rectangle {
            objectName: "flightSummaryVerdict"
            Layout.fillWidth: true
            implicitHeight: verdictText.implicitHeight + 20
            radius: 9
            color: flightSummaryPopup.level === "bad" ? theme.badTint : flightSummaryPopup.level === "ok" ? theme.okTint : theme.warnTint
            border.color: flightSummaryPopup.levelColor
            PlainText {
                id: verdictText
                anchors.verticalCenter: parent.verticalCenter
                x: 14
                text: (flightSummaryPopup.level === "ok" ? "✓ " : "⚠ ") + (blackBox.lastVerdict.title || "")
                color: flightSummaryPopup.levelColor
                font.pixelSize: 18
                font.bold: true
            }
        }
        // 4. The numbers as tiles in one row.
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Repeater {
                model: blackBox.lastTiles
                delegate: Rectangle {
                    required property var modelData
                    objectName: "flightSummaryTile"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    implicitHeight: tileColumn.implicitHeight + 16
                    radius: 8
                    color: theme.unknownTint
                    Column {
                        id: tileColumn
                        anchors.centerIn: parent
                        spacing: 2
                        PlainText {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: modelData.label
                            color: theme.textDim
                            font.pixelSize: 12
                        }
                        PlainText {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: modelData.value
                            color: theme.text
                            font.pixelSize: 18
                            font.bold: true
                        }
                        PlainText {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: modelData.hint || " "  // a blank line keeps the tiles the same height
                            color: theme.textFaint
                            font.pixelSize: 11
                        }
                    }
                }
            }
        }
        // 3. Every time the link went: how fast video, telemetry and control came back by themselves (owner 2026-12-11).
        PlainText {
            objectName: "flightSummaryRecovery"
            visible: text !== ""
            text: (blackBox.lastVerdict.recovery || {}).text || ""
            color: theme.text
            font.pixelSize: 15
            font.bold: true
            wrapMode: Text.Wrap
            Layout.fillWidth: true
            Layout.topMargin: 2
        }
        Repeater {
            model: ((blackBox.lastVerdict.recovery || {}).lines || []).slice(0, 6)
            delegate: PlainText {
                required property var modelData
                objectName: "flightSummaryRecoveryLine"
                text: modelData
                color: theme.textDim
                font.pixelSize: 13
                wrapMode: Text.Wrap
                Layout.fillWidth: true
                Layout.leftMargin: 8
            }
        }
        // 2. What went wrong: one line per real cause, with its time.
        PlainText {
            visible: (blackBox.lastVerdict.causes || []).length > 0
            text: "Що сталося"
            color: theme.textDim
            font.pixelSize: 13
            font.bold: true
            Layout.topMargin: 2
        }
        Repeater {
            model: blackBox.lastVerdict.causes || []
            delegate: RowLayout {
                required property var modelData
                objectName: "flightSummaryCause"
                Layout.fillWidth: true
                spacing: 8
                Rectangle {
                    Layout.alignment: Qt.AlignTop
                    Layout.topMargin: 6
                    width: 8
                    height: 8
                    radius: 4
                    color: modelData.level === "bad" ? theme.bad : theme.warn
                }
                PlainText {
                    text: modelData.text
                    color: theme.text
                    font.pixelSize: 15
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
            }
        }
        PlainText {
            objectName: "flightSummaryNote"
            text: flightSummaryPopup.shortVisit ? "Політ коротший за 20 с без арму: у польотні логи не записано." : "Усі деталі польоту записано в польотні логи."
            color: theme.textDim
            font.pixelSize: 12
            Layout.topMargin: 4
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            // 6. «Втрачено» on the left, away from «Закрити» (owner, 2026-12-08).
            Button {
                objectName: "flightSummaryLost"
                readonly property string cameraId: blackBox.lastSummary.cameraId || ""
                visible: cameraId !== "" && !devicesModel.archivedItems.some(function (d) { return d.id === cameraId; })
                text: "⚠ Втрачено"
                font.bold: true
                onClicked: {
                    flightSummaryPopup.close();
                    lostConfirm.ask(cameraId, blackBox.lastSummary.camera || "");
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
                    color: parent.hovered ? Qt.darker(theme.bad, 1.2) : theme.bad
                }
                HoverHint {
                    text: "Дрон втрачено: станція спершу перепитає, потім зупинить керування через станцію, запише останню точку польоту, відправить камеру в архів і закриє їй доступ."
                }
            }
            Item {
                Layout.fillWidth: true
            }
            Button {
                objectName: "flightSummaryReconnect"
                readonly property string cameraId: blackBox.lastSummary.cameraId || ""
                visible: cameraId !== "" && devicesModel.homeItems.some(function (d) { return d.id === cameraId; })
                text: "↻ Підключитися знову"
                font.bold: true
                onClicked: {
                    flightSummaryPopup.close();
                    flightSummaryPopup.reconnect(cameraId);
                }
                // Green (owner 2026-12-15), as «⚠ Втрачено» is red.
                contentItem: PlainText {
                    text: parent.text
                    font: parent.font
                    color: "white"
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 7
                    color: parent.hovered ? Qt.darker(theme.ok, 1.2) : theme.ok
                }
                HoverHint {
                    text: "Знову відкрити польотний екран цієї камери — те саме, що «▶ Політ» на головному екрані."
                }
            }
            // The full flight recorder (owner, 2026-12-08, «А»): the timeline and the recorded file.
            Button {
                objectName: "flightSummaryChart"
                visible: blackBox.lastHasChart
                text: "Відкрити графік"
                onClicked: blackBox.openLastChart()
                HoverHint {
                    text: "Графік польоту в браузері: кадри, втрати, затримка, керування, батарея, камера; обриви відео позначено червоним."
                }
            }
            Button {
                objectName: "flightSummaryOpen"
                visible: !flightSummaryPopup.shortVisit
                text: blackBox.lastHasChart ? "Показати файл" : "Відкрити папку польоту"
                onClicked: blackBox.lastHasChart ? blackBox.showLastFile() : blackBox.openLastFlight()
                HoverHint {
                    text: "Повний запис польоту (recorder.jsonl.gz) у папці польоту, разом із логами камери."
                }
            }
            Button {
                objectName: "flightSummaryJournal"
                text: "Польотні логи"
                onClicked: {
                    flightSummaryPopup.close();
                    flightsPopup.open();
                }
            }
        }
    }
}
