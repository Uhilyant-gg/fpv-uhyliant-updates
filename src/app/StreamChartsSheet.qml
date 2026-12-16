import QtQuick
import QtQuick.Controls

// «Графіки потоків» beside the flight screen, like «Зв’язок» (a click on the flight bar's delay graph, owner 2026-12-16).
SideSheet {
    id: streamChartsPopup
    objectName: "streamChartsPopup"
    designed: true
    sheetWidth: 460
    fitHeight: chartsContent.item ? chartsContent.item.fitHeight + 26 : 0
    onAboutToShow: chartsContent.active = true
    onClosed: chartsContent.active = false
    contentItem: Loader {
        id: chartsContent
        active: false
        sourceComponent: Component {
            StreamChartsPanel {
                anchors.fill: parent
                onCloseRequested: streamChartsPopup.close()
            }
        }
    }
}
