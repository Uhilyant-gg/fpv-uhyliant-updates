import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Графіки потоків» (owner 2026-12-16: «натискання на цей графік відображає вікно з більшою кількістю графіків»):
// opened by a click on the flight bar's delay graph. Seven charts of the last 15 minutes in the one chart style
// (UnifiedChart.qml): red bands where the link was lost, «мін · сер · макс» under each; camera 1 in its colour,
// camera 2 blue. 1 Затримка, 2 Втрати, 3 Швидкість (+ each camera's preset target, dashed), 4 Кадри, 5 Starlink вниз і
// вгору, 6 Пінг до дрона і до сервера, 7 Температура камери (dashed: where the camera starts easing its video).
// A chart with no data says «немає даних»; Starlink's and the temperature's are left out when there is no dish / no
// reading at all. The data: link_watch.history (5-s points) and the dish's own 15-minute history.
Item {
    id: root
    Theme { id: theme }
    signal closeRequested()
    readonly property bool watchKnown: typeof linkWatch !== "undefined" && linkWatch !== null
    readonly property var hist: watchKnown && linkWatch.history ? linkWatch.history : ({})
    readonly property int tempLimit: watchKnown ? linkWatch.tempLimit : 0
    readonly property bool dishKnown: typeof starlinkDish !== "undefined" && starlinkDish !== null
    readonly property var dish: dishKnown && starlinkDish.chartHistory ? starlinkDish.chartHistory : ({})
    readonly property int capacity: hist.span && hist.step ? hist.span / hist.step : 180
    readonly property real fitHeight: header.height + 8 + content.implicitHeight
    // The second line of the charts that are not per camera (Starlink up, the server): not camera 2's blue.
    readonly property color otherLine: "#b48cf2"

    function mbit(list) {
        return (list || []).map(function (v) { return v === null || v === undefined ? null : v / 1000 })
    }
    function some(list) {
        return (list || []).some(function (v) { return v !== null && v !== undefined && !isNaN(v) })
    }

    WindowHeader {
        id: header
        objectName: "streamChartsHeader"
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        icon: "heartbeat"
        title: "Графіки потоків"
        subtitle: "15 хв"
        closeName: "closeStreamCharts"
        pad: 12
        onCloseRequested: root.closeRequested()
    }
    ScrollView {
        id: scroll
        objectName: "streamChartsScroll"
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        anchors.top: header.bottom; anchors.topMargin: 8
        contentWidth: width - theme.scrollGutter
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        // Stays while something is below the fold, as in the camera's ⚙.
        ScrollBar.vertical.policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
        ColumnLayout {
            id: content
            width: scroll.width - theme.scrollGutter
            spacing: 8
            UnifiedChart {
                objectName: "streamDelayChart"
                title: "Затримка"
                unit: "мс"
                emptyText: "немає даних"
                values: root.hist.delay || []
                values2: root.hist.delay2 || []
                lost: root.hist.lost || []
                capacity: root.capacity
                threshold: 100
                low: 0
            }
            UnifiedChart {
                objectName: "streamLossChart"
                title: "Втрати пакетів"
                unit: "%"
                decimals: 1
                emptyText: "немає даних"
                values: root.hist.loss || []
                values2: root.hist.loss2 || []
                lost: root.hist.lost || []
                capacity: root.capacity
                threshold: 1.5
                low: 0
            }
            UnifiedChart {
                objectName: "streamBitrateChart"
                title: "Швидкість"
                unit: "Мбіт/с"
                decimals: 1
                emptyText: "немає даних"
                values: root.mbit(root.hist.kbps)
                values2: root.mbit(root.hist.kbps2)
                targets: root.mbit(root.hist.target)
                targets2: root.mbit(root.hist.target2)
                lost: root.hist.lost || []
                capacity: root.capacity
                low: 0
            }
            UnifiedChart {
                objectName: "streamFpsChart"
                title: "Кадри"
                unit: "к/с"
                emptyText: "немає даних"
                values: root.hist.fps || []
                values2: root.hist.fps2 || []
                lost: root.hist.lost || []
                capacity: root.capacity
                low: 0
            }
            UnifiedChart {
                objectName: "streamStarlinkChart"
                visible: root.some(root.dish.down) || root.some(root.dish.up)
                title: "Пропускна здатність Starlink"
                unit: "Мбіт/с"
                decimals: 1
                label1: "вниз"
                label2: "вгору"
                color2: root.otherLine
                values: root.dish.down || []
                values2: root.dish.up || []
                lost: root.dish.lost || []
                capacity: root.dish.span && root.dish.step ? root.dish.span / root.dish.step : 180
                low: 0
            }
            UnifiedChart {
                objectName: "streamPingChart"
                title: "Пінг до дрона і до сервера"
                unit: "мс"
                emptyText: "немає даних"
                label1: "дрон"
                label2: "сервер"
                color2: root.otherLine
                values: root.hist.ping || []
                values2: root.hist.server || []
                lost: root.hist.lost || []
                capacity: root.capacity
                threshold: 100
                low: 0
            }
            UnifiedChart {
                objectName: "streamTempChart"
                visible: root.some(root.hist.temp)
                title: "Температура камери"
                unit: "°C"
                values: root.hist.temp || []
                lost: root.hist.lost || []
                capacity: root.capacity
                threshold: root.tempLimit > 0 ? root.tempLimit : NaN
            }
            PlainText {
                objectName: "streamChartsLegend"
                text: "Зелена лінія — Кам 1, синя — Кам 2. Червоні смуги — обрив зв’язку. Пунктир: на «Швидкості» — ціль пресета кожної камери"
                      + (root.tempLimit > 0 ? ", на температурі — від " + root.tempLimit + " °C камера полегшує відео." : ".")
                color: theme.winText2
                font.family: theme.font
                font.pixelSize: 13
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
                Layout.bottomMargin: 6
            }
        }
    }
}
