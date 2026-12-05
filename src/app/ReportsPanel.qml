import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Польотні логи» → «Звіти» (owner, 2026-12-05 «менше кнопок», option А): no «Звіт…» buttons anywhere; the station
// writes its reports by itself and lists them here, newest first: the camera before / after every flashing, crash
// reports, a link report after a flight with problems. A click opens the file.
Item {
    id: root

    readonly property bool known: typeof stationReports !== "undefined" && stationReports !== null
    readonly property var items: known ? stationReports.items : []

    Component.onCompleted: if (known)
        stationReports.refresh()

    Theme {
        id: theme
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Text {
                text: "Звіти, які станція зробила сама: камера до й після прошивки, збої програми, проблеми зі зв’язком у польоті. Без паролів і ключів."
                color: theme.textDim
                font.pixelSize: 13
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            Button {
                objectName: "reportsFolder"
                flat: true
                text: "Відкрити папку"
                enabled: root.known
                onClicked: stationReports.openFolder()
            }
        }

        Text {
            objectName: "reportsEmpty"
            visible: root.items.length === 0
            text: "Звітів ще немає — і це добре."
            color: theme.textDim
            font.pixelSize: 14
        }

        ListView {
            id: reportList
            objectName: "reportsList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 6
            model: root.items
            ScrollBar.vertical: ScrollBar {
                policy: reportList.contentHeight > reportList.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
            }

            delegate: Rectangle {
                id: row

                required property var modelData

                objectName: "reportRow"
                width: reportList.width - theme.scrollGutter
                implicitHeight: rowColumn.implicitHeight + 16
                radius: 8
                color: rowHover.hovered ? theme.surface2 : theme.surface
                border.color: theme.line

                HoverHandler {
                    id: rowHover

                    cursorShape: Qt.PointingHandCursor
                }

                TapHandler {
                    onTapped: stationReports.openReport(row.modelData.path)
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 10

                    Rectangle {
                        Layout.preferredWidth: 10
                        Layout.preferredHeight: 10
                        Layout.alignment: Qt.AlignTop
                        Layout.topMargin: 4
                        radius: 5
                        color: row.modelData.problem ? theme.bad : theme.ok
                    }

                    ColumnLayout {
                        id: rowColumn

                        Layout.fillWidth: true
                        spacing: 2

                        RowLayout {
                            Layout.fillWidth: true

                            Text {
                                text: row.modelData.title
                                color: theme.text
                                font.pixelSize: 14
                                font.bold: true
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                            }

                            Text {
                                text: row.modelData.time
                                color: theme.textDim
                                font.pixelSize: 12
                            }
                        }

                        Text {
                            visible: text !== ""
                            text: row.modelData.detail
                            color: theme.textDim
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                            maximumLineCount: 3
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                    }
                }
            }
        }
    }
}
