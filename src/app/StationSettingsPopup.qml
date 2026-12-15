import QtQuick
import QtQuick.Controls

CenterPopup {
    id: stationSettingsPopup
    objectName: "stationSettingsPopup"
    readonly property alias content: stationSettingsContent
    maxWidth: 1240
    maxHeight: 900
    fill: theme.glassDense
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
