import QtQuick
import QtQuick.Controls

// Flight log and records: the flights with their data, and the video recording settings.
CenterPopup {
    id: flightsPopup
    objectName: "flightsPopup"
    maxWidth: 1240
    maxHeight: 860
    onAboutToShow: flightsContent.active = true
    onClosed: flightsContent.active = false
    contentItem: Loader {
        id: flightsContent
        objectName: "flightsContent"
        anchors.fill: parent
        active: false
        sourceComponent: Component {
            TabbedHub {
                anchors.fill: parent
                anchors.margins: 16
                title: "Польотні логи"
                tabs: [
                    {
                        key: "flights",
                        label: "Польоти",
                        detail: "За днями, найновіші зверху"
                    },
                    {
                        key: "video",
                        label: "Відео",
                        detail: "Записи польотів"
                    },
                    {
                        key: "reports",
                        label: "Звіти",
                        detail: "Станція робить їх сама"
                    }
                ]
                pages: ({
                        flights: flightsPage,
                        video: videoRecordingPage,
                        reports: reportsPage
                    })
                onCloseRequested: flightsPopup.close()
                Component {
                    id: flightsPage
                    FlightLogPanel {
                        onCloseRequested: flightsPopup.close()
                    }
                }
                Component {
                    id: reportsPage
                    ReportsPanel {}
                }
                Component {
                    id: videoRecordingPage
                    RecordingPanel {
                        onSettingsRequested: {
                            flightsPopup.close();
                            w.openStationSettings("recording");
                        }
                    }
                }
            }
        }
    }
}
