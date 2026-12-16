import QtQuick
import QtQuick.Controls

CenterPopup {
    id: stationSettingsPopup
    objectName: "stationSettingsPopup"
    readonly property alias content: stationSettingsContent
    maxWidth: 1240
    maxHeight: 900
    // «Відеопотоки» opened from camera 2's menu: its card is marked (0 = none).
    property int streamsFocus: 0
    onClosed: {
        stationSettingsContent.active = false;
        streamsFocus = 0;
    }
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
                        key: "osd",
                        label: "OSD",
                        detail: "Елементи, шрифт, пороги"
                    },
                    {
                        key: "streams",
                        label: "Відеопотоки",
                        detail: "Пресети камер 1 і 2"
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
                        osd: osdPage,
                        streams: streamsPage,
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
                    id: osdPage
                    OsdSettingsPanel {
                        // The preview: the main video's live picture under the real OSD (as in OsdSettingsPopup).
                        videoSource: videoOut
                        videoPlaying: !w.setupMode && w.vd.state === "playing"
                        previewVideo: w.vd
                        previewIpLink: flightOsd.ipLink
                        previewIpControl: flightOsd.ipControl
                        onArrangeOnScreen: {
                            stationSettingsPopup.close();
                            w.arrangeOsdOnScreen();
                        }
                    }
                }
                Component {
                    id: streamsPage
                    VideoPresetsPanel {
                        focusStream: stationSettingsPopup.streamsFocus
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
