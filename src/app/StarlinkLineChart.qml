import QtQuick
import QtQuick.Layouts

// One line chart for the Starlink window (power, link quality): the line, then «<from> … зараз» under it.
// ``maxValue`` = the value at the top edge (0 = the series' most, at least 10). ``colourAt(i)`` colours the segment that
// ends at point i (none = the accent colour), so a red dip shows where the link fell.
ColumnLayout {
    id: chart
    property var series: []
    property real maxValue: 0
    property var colourAt: null
    property string fromLabel: ""
    property int chartHeight: 50
    spacing: 2
    Theme { id: theme }

    Canvas {
        id: canvas
        objectName: chart.objectName ? chart.objectName + "Canvas" : ""
        Layout.fillWidth: true
        Layout.preferredHeight: chart.chartHeight
        property var series: chart.series || []
        onSeriesChanged: requestPaint()
        onWidthChanged: requestPaint()
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            var n = series.length
            if (n < 2)
                return
            var most = chart.maxValue > 0 ? chart.maxValue : Math.max(10, Math.max.apply(null, series))
            var accent = String(theme.accent || "#3d8bfd")
            ctx.lineWidth = 2
            ctx.lineJoin = "round"
            ctx.lineCap = "round"
            function at(i) {
                return [i * (width - 1) / (n - 1), height - 2 - (height - 4) * Math.min(series[i], most) / most]
            }
            var from = at(0)
            for (var i = 1; i < n; i++) {
                var to = at(i)
                ctx.strokeStyle = chart.colourAt ? String(chart.colourAt(i)) : accent
                ctx.beginPath()
                ctx.moveTo(from[0], from[1])
                ctx.lineTo(to[0], to[1])
                ctx.stroke()
                from = to
            }
        }
    }
    RowLayout {
        visible: chart.fromLabel !== ""
        Text { text: chart.fromLabel; color: theme.textFaint; font.pixelSize: 11; Layout.fillWidth: true }
        Text { text: "зараз"; color: theme.textFaint; font.pixelSize: 11 }
    }
}
