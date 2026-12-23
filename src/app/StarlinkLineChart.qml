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
    // showScale: faint lines with «0 / 50 / 100 %» at the left; markers[i] true: the stretch ending at point i is
    // shaded red (an outage), so a dip is easy to find.
    property bool showScale: false
    property var markers: []
    spacing: 2
    Theme { id: theme }

    Canvas {
        id: canvas
        objectName: chart.objectName ? chart.objectName + "Canvas" : ""
        Layout.fillWidth: true
        Layout.preferredHeight: chart.chartHeight
        property var series: chart.series || []
        property var markers: chart.markers || []
        onSeriesChanged: requestPaint()
        onMarkersChanged: requestPaint()
        onWidthChanged: requestPaint()
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            var n = series.length
            if (n < 2)
                return
            var most = chart.maxValue > 0 ? chart.maxValue : Math.max(10, Math.max.apply(null, series))
            var textColour = String(theme.textDim || "#a3b2c2")
            if (chart.showScale) {
                var pad = 38
                ctx.font = "12px sans-serif"
                ctx.textBaseline = "middle"
                ctx.fillStyle = textColour
                ctx.strokeStyle = "rgba(163,178,194,0.28)"
                ctx.lineWidth = 1
                var marks = [0, 50, 100]
                for (var m = 0; m < marks.length; m++) {
                    var gy = height - 2 - (height - 4) * marks[m] / most
                    ctx.beginPath(); ctx.moveTo(pad, gy); ctx.lineTo(width, gy); ctx.stroke()
                    ctx.textAlign = "left"
                    ctx.fillText(marks[m] + " %", 0, Math.min(height - 7, Math.max(7, gy)))
                }
            }
            var accent = String(theme.accent || "#3d8bfd")
            ctx.lineWidth = 2
            ctx.lineJoin = "round"
            ctx.lineCap = "round"
            var x0 = chart.showScale ? 38 : 0
            function at(i) {
                return [x0 + i * (width - 1 - x0) / (n - 1), height - 2 - (height - 4) * Math.min(series[i], most) / most]
            }
            var from = at(0)
            ctx.fillStyle = "rgba(255,93,93,0.22)"
            for (var k = 1; k < n; k++) {
                if (markers[k]) {
                    var a = at(k - 1)[0], b = at(k)[0]
                    ctx.fillRect(a, 0, Math.max(3, b - a), height)
                }
            }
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
        PlainText { text: chart.fromLabel; color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true }
        PlainText { text: "зараз"; color: theme.textDim; font.pixelSize: 13 }
    }
}
