import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Польотні логи» → «Звіти» (owner, 2026-12-05 «менше кнопок», 2026-12-16): the station writes its reports by itself
// and lists them here by day. A click opens a report inside the window: what happened, when, whether the station dealt
// with it, and «Скопіювати для Claude» (without passwords and keys).
Item {
    id: root

    readonly property bool known: typeof stationReports !== "undefined" && stationReports !== null
    readonly property var items: known ? stationReports.items : []
    property string opened: ""
    property var report: ({})
    property bool copied: false

    function open(path) {
        copied = false;
        report = path ? stationReports.details(path) : ({});
        opened = report.title ? path : "";
    }

    Component.onCompleted: if (known)
        stationReports.refresh()

    Theme {
        id: theme
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        PlainText {
            objectName: "reportsEmpty"
            visible: root.items.length === 0
            text: "Звітів ще немає — і це добре."
            color: theme.winText2
            font.family: theme.font
            font.pixelSize: 14
        }

        ListView {
            id: reportList
            objectName: "reportsList"
            visible: root.opened === ""
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 6
            model: root.items
            ScrollBar.vertical: ScrollBar {
                policy: reportList.contentHeight > reportList.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
            }
            section.property: "day"
            section.delegate: PlainText {
                required property string section

                text: section
                color: theme.winText2
                font.family: theme.font
                font.pixelSize: 13
                font.weight: Font.DemiBold
                topPadding: 6
                bottomPadding: 6
                leftPadding: 2
            }

            delegate: Rectangle {
                id: row

                required property var modelData

                objectName: "reportRow"
                width: reportList.width - theme.scrollGutter
                height: rowLine.implicitHeight + 18
                radius: 8
                color: rowHover.hovered ? theme.winTile : "transparent"
                border.width: 1
                border.color: theme.winBorder

                HoverHandler {
                    id: rowHover

                    cursorShape: Qt.PointingHandCursor
                }

                TapHandler {
                    onTapped: root.open(row.modelData.path)
                }

                RowLayout {
                    id: rowLine

                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.leftMargin: 10
                    anchors.rightMargin: 8
                    spacing: 10

                    Icon {
                        name: row.modelData.icon
                        size: 20
                        color: row.modelData.problem ? theme.winWarnText : theme.winText2
                    }

                    PlainText {
                        text: row.modelData.title
                        color: theme.winText
                        font.family: theme.font
                        font.pixelSize: 14
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }

                    PlainText {
                        text: row.modelData.clock
                        color: theme.winText2
                        font.family: theme.font
                        font.pixelSize: 13
                    }

                    Icon {
                        name: "chevron-right"
                        size: 18
                        color: theme.winText2
                    }
                }
            }
        }

        Flickable {
            id: scroll
            visible: root.opened !== ""
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: page.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar {
                policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
            }

            ColumnLayout {
                id: page

                width: scroll.width - theme.scrollGutter
                spacing: 8

                WindowButton {
                    objectName: "reportBack"
                    text: "‹ Усі звіти"
                    onClicked: root.open("")
                }

                PlainText {
                    objectName: "reportTitle"
                    text: root.report.title || ""
                    color: theme.winText
                    font.family: theme.font
                    font.pixelSize: 17
                    font.weight: Font.DemiBold
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }

                PlainText {
                    text: root.report.when || ""
                    color: theme.winText2
                    font.family: theme.font
                    font.pixelSize: 13
                }

                VerdictCard {
                    titleName: "reportHandled"
                    level: (root.report.handled || {}).level || "off"
                    title: (root.report.handled || {}).title || ""
                    text: (root.report.handled || {}).text || ""
                }

                PlainText {
                    text: "Що сталося"
                    color: theme.winText
                    font.family: theme.font
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                }

                Repeater {
                    model: root.report.what || []

                    PlainText {
                        required property string modelData

                        objectName: "reportLine"
                        text: modelData
                        color: theme.winText2
                        font.family: theme.font
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                }

                RowLayout {
                    Layout.topMargin: 4
                    spacing: 8

                    WindowButton {
                        objectName: "reportCopy"
                        primary: true
                        text: "Скопіювати для Claude"
                        hint: "Увесь звіт без паролів і ключів: вставте його в чат."
                        onClicked: root.copied = stationReports.copyForClaude(root.opened)
                    }

                    PlainText {
                        objectName: "reportCopied"
                        visible: root.copied
                        text: "Скопійовано"
                        color: theme.winOkText
                        font.family: theme.font
                        font.pixelSize: 13
                    }
                }
            }
        }

        Item {
            visible: root.items.length === 0
            Layout.fillHeight: true
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            PlainText {
                text: "Станція робить звіти сама. Паролів і ключів у них немає."
                color: theme.winText2
                font.family: theme.font
                font.pixelSize: 13
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            WindowButton {
                objectName: "reportsFolder"
                text: "Відкрити папку"
                enabled: root.known
                onClicked: stationReports.openFolder()
            }
        }
    }
}
