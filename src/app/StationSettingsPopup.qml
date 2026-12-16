import QtQuick
import QtQuick.Controls

CenterPopup {
    id: stationSettingsPopup
    objectName: "stationSettingsPopup"
    readonly property alias content: stationSettingsContent
    maxWidth: 1240
    maxHeight: 900
    onClosed: stationSettingsContent.active = false
    contentItem: Loader {
        id: stationSettingsContent
        objectName: "stationSettingsContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            TabbedHub {
                anchors.fill: parent
                anchors.margins: 16
                title: "Налаштування станції"
                tabs: [
                    {
                        key: "controller",
                        label: "Пульт",
                        detail: controllerActions.via === "script" ? "Усі канали (скрипт)" : (controllerRuntime.controllerName ? controllerRuntime.controllerName : "Не підключено")
                    },
                    {
                        key: "screen",
                        label: "Польотний екран",
                        icon: "layout-grid",
                        detail: "OSD, пресети, пороги"
                    },
                    {
                        key: "recording",
                        label: "Запис відео",
                        detail: dvrRuntime.options.format.toUpperCase() + " · " + ({
                                clean: "чисте відео",
                                screen: "як на екрані",
                                custom: "вибраний вміст"
                            })[dvrRuntime.options.content]
                    },
                    {
                        key: "broadcast",
                        label: "Трансляція",
                        detail: broadcastRuntime.destinationSet ? broadcastRuntime.contentLabel + " · " + broadcastRuntime.protocol.toUpperCase() : "Адресу не задано"
                    },
                    {
                        key: "station",
                        label: "Перенесення даних",
                        detail: "Копія у файл і відновлення"
                    }
                ]
                pages: ({
                        controller: controllerPage,
                        screen: screenPage,
                        recording: recordingSettingsPage,
                        broadcast: broadcastPage,
                        station: stationPage
                    })
                onCloseRequested: stationSettingsPopup.close()

                Component {
                    id: controllerPage
                    ControllerPanel {
                        onInstructionsRequested: {
                            stationSettingsPopup.close();
                            w.openInstructions("radio", 4);
                        }
                    }
                }
                Component {
                    id: screenPage
                    Item {
                        Theme { id: pageTheme }
                        Column {
                            width: parent.width
                            spacing: 12
                            Text {
                                width: parent.width
                                wrapMode: Text.WordWrap
                                text: "Відкриває польотний екран без дрона: тут розставляються OSD, пресети, пороги попереджень і кнопки."
                                color: pageTheme.winText2
                                font.family: pageTheme.font
                                font.pixelSize: 14
                            }
                            WindowButton {
                                objectName: "openFlightScreenSettings"
                                text: "Відкрити без дрона"
                                primary: true
                                onClicked: w.openFlightScreenSettings()
                            }
                        }
                    }
                }
                Component {
                    id: recordingSettingsPage
                    RecordingSettingsPanel {}
                }
                Component {
                    id: broadcastPage
                    BroadcastSettingsPanel {}
                }
                Component {
                    id: stationPage
                    DataTransferPanel {
                        onCloseRequested: stationSettingsPopup.close()
                    }
                }
            }
        }
    }
}
