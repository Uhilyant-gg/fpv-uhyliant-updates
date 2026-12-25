import QtQuick
import QtQuick.Layouts

// The one chart of every window (approved design 2026-12-15, docs/design/windows-concept/_chart.js): the title and the
// value now, the scale at the left (top / bottom), a dashed amber line at the threshold, red bands where the link was
// lost, amber points worse than the threshold, a filled green line, a dot on the last point, and under it
// «15 хв тому · мін … · сер … · макс … · зараз» (the figures on a line of their own when they do not fit between).
// values: oldest first, null = no reading (a gap); lost: the same length, true = no link that moment (a red band).
// values2 (owner 2026-12-16): camera 2's own line over the same span, in its BLUE (line only, no fill), with its value
// now beside camera 1's; nothing changes while it has no data.
// The history comes from the runtimes (Python, off the GUI thread); this only paints when it changes.
Rectangle {
    id: chart
    property string title: ""
    property string unit: ""
    property var values: []
    property var lost: []
    property var values2: []
    property color color2: theme.cam2Line
    property string label2: "Кам 2"
    property string label1: "Кам 1"   // the first line's name beside its value, when there is a second line
    // Dashed lines over the same span (owner 2026-12-16, «Швидкість»: each camera's preset target): in the first line's
    // colour and in the second's; nothing drawn while empty.
    property var targets: []
    property var targets2: []
    readonly property var numbers2: values2.filter(function(v) { return v !== null && v !== undefined && !isNaN(v) })
    readonly property bool hasSecond: numbers2.length > 0
    property real threshold: NaN
    property bool inverted: false     // worse BELOW the threshold (battery, quality, speed)
    property var low: null            // the bottom of the scale (null: the lowest value)
    property var high: null           // the top (null: the highest value or the threshold, +15 %)
    property int decimals: 0
    property int capacity: 0          // points in the whole span (0: just the values); fewer values start at the right
    property string spanText: "15 хв тому"
    property string endText: "зараз"       // the right end of the time axis
    property bool showNow: true            // the value now in the title line (a past flight has none)
    property bool live: true               // false: nothing is measured now, the last value is an old one: «—»
    property string emptyText: "ще немає даних"
    property int plotHeight: 76
    readonly property var numbers: values.filter(function(v) { return v !== null && v !== undefined && !isNaN(v) })
    readonly property bool hasData: numbers.length > 0
    readonly property real minValue: hasData ? Math.min.apply(null, numbers) : 0
    readonly property var targetNumbers: (targets || []).concat(targets2 || []).filter(function(v) { return v !== null && v !== undefined && !isNaN(v) })
    readonly property real maxValue: hasData ? Math.max.apply(null, hasSecond ? numbers.concat(numbers2) : numbers) : 0
    // The scale's top also fits the dashed targets (the stats under the chart stay the lines' own).
    readonly property real plotMax: targetNumbers.length ? Math.max(maxValue, Math.max.apply(null, targetNumbers)) : maxValue
    readonly property real meanValue: hasData ? numbers.reduce(function(a, b) { return a + b }, 0) / numbers.length : 0
    readonly property var lastValue: hasData ? numbers[numbers.length - 1] : null
    readonly property real scaleLow: {
        var lo = low !== null && low !== undefined ? Number(low) : minValue
        if (inverted && low !== null && low !== undefined && !isNaN(threshold) && threshold < lo) lo = threshold * 0.9
        return lo
    }
    readonly property real scaleHigh: {
        if (high !== null && high !== undefined) return Number(high)
        var top = Math.max(plotMax, isNaN(threshold) ? plotMax : threshold) * 1.15
        return top > scaleLow ? top : scaleLow + 1
    }
    // No reading and no link at the newest point: there is no value now, the last known one is an old one («Вік команд …
    // мс зараз» kept a number while nothing was sent, bench 2.1.45).
    function silentNow(points) {
        return points.length > 0 && lost.length > 0 && lost[lost.length - 1] === true
               && (points[points.length - 1] === null || points[points.length - 1] === undefined)
    }
    readonly property string nowText: !live || lastValue === null || silentNow(values) ? "—" : theme.winNum(lastValue, decimals)
    // The first line's own figures (the second line has its value now in the title). In a narrow chart they go under the
    // time axis whole, never cut (owner 2026-12-25). Charts side by side share `statsBelow`, to stay equally high.
    readonly property string statsText: hasData ? "мін " + theme.winNum(minValue, decimals) + " · сер " + theme.winNum(meanValue, decimals)
                                                  + " · макс " + theme.winNum(Math.max.apply(null, numbers), decimals) : emptyText
    readonly property bool crowded: width > 0 && statsLine.implicitWidth > width - 20 - spanLabel.implicitWidth - endLabel.implicitWidth - 12
    property bool statsBelow: crowded
    Theme { id: theme }
    Layout.fillWidth: true
    implicitHeight: col.implicitHeight + 16
    radius: 10
    color: "transparent"
    border.width: 1
    border.color: theme.winBorder
    ColumnLayout {
        id: col
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.topMargin: 8
        spacing: 0
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            PlainText { text: chart.title; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true }
            PlainText { objectName: "chartNow"; visible: chart.showNow; text: (chart.hasSecond ? chart.label1 + " " : "") + chart.nowText; color: theme.winText; font.family: theme.font; font.pixelSize: chart.hasSecond ? 15 : 17; font.weight: Font.DemiBold }
            PlainText { objectName: "chartNow2"; visible: chart.showNow && chart.hasSecond; text: chart.label2 + " " + (chart.silentNow(chart.values2) ? "—" : theme.winNum(chart.numbers2[chart.numbers2.length - 1], chart.decimals)); color: chart.color2; font.family: theme.font; font.pixelSize: 15; font.weight: Font.DemiBold }
            PlainText { text: chart.showNow ? (chart.unit !== "" ? chart.unit + " " : "") + "зараз" : chart.unit; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
        }
        Canvas {
            id: canvas
            objectName: "chartCanvas"
            Layout.fillWidth: true
            Layout.preferredHeight: chart.plotHeight
            Layout.topMargin: 2
            renderStrategy: Canvas.Cooperative
            property var series: chart.values
            property var marks: chart.lost
            property var series2: chart.values2
            property var dashes: [chart.targets, chart.targets2]
            onSeries2Changed: requestPaint()
            onDashesChanged: requestPaint()
            onSeriesChanged: requestPaint()
            onMarksChanged: requestPaint()
            onWidthChanged: requestPaint()
            Connections { target: chart; function onScaleHighChanged() { canvas.requestPaint() } function onThresholdChanged() { canvas.requestPaint() } }
            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                var LEFT = 38  // room for the scale numbers
                var W = width, H = height, vals = series || [], lost = marks || []
                var n = Math.max(chart.capacity, vals.length, 2), start = n - vals.length
                var lo = chart.scaleLow, hi = chart.scaleHigh
                function x(i) { return LEFT + (start + i) * (W - LEFT - 4) / (n - 1) }
                function y(v) { return H - 4 - (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo) * (H - 10) }
                function bad(v) { return isNaN(chart.threshold) ? false : (chart.inverted ? v < chart.threshold : v > chart.threshold) }
                // Red bands: the moments without the link.
                ctx.fillStyle = theme.winBadBg
                var i = 0
                var off = n - lost.length
                while (i < lost.length) {
                    if (!lost[i]) { i++; continue }
                    var j = i
                    while (j + 1 < lost.length && lost[j + 1]) j++
                    var bx0 = LEFT + (off + i) * (W - LEFT - 4) / (n - 1), bx1 = LEFT + (off + j + 1) * (W - LEFT - 4) / (n - 1)
                    ctx.fillRect(bx0, 2, Math.max(2, bx1 - bx0), H - 6)
                    i = j + 1
                }
                // The scale.
                ctx.fillStyle = theme.winMuted
                ctx.font = "13px '" + theme.font + "'"
                ctx.fillText(theme.winNum(hi, chart.decimals), 0, 12)
                ctx.fillText(theme.winNum(lo, chart.decimals), 0, H - 3)
                // The threshold, dashed.
                if (!isNaN(chart.threshold) && chart.threshold >= lo && chart.threshold <= hi) {
                    ctx.save()
                    ctx.strokeStyle = theme.winWarnText
                    ctx.lineWidth = 1
                    ctx.setLineDash([4, 3])
                    ctx.beginPath()
                    var ty = Math.round(y(chart.threshold)) + 0.5
                    ctx.moveTo(LEFT, ty); ctx.lineTo(W, ty)
                    ctx.stroke()
                    ctx.restore()
                }
                // The targets, dashed, in each line's colour.
                function dashed(list, colour) {
                    list = list || []
                    var from = n - list.length, open = false
                    ctx.save()
                    ctx.strokeStyle = colour
                    ctx.globalAlpha = 0.8
                    ctx.lineWidth = 1
                    ctx.setLineDash([5, 4])
                    ctx.beginPath()
                    for (var k = 0; k < list.length; k++) {
                        var t = list[k]
                        if (t === null || t === undefined || isNaN(t)) { open = false; continue }
                        var tx = LEFT + (from + k) * (W - LEFT - 4) / (n - 1)
                        if (open) ctx.lineTo(tx, y(t)); else ctx.moveTo(tx, y(t))
                        open = true
                    }
                    ctx.stroke()
                    ctx.restore()
                }
                dashed(chart.targets, theme.winOkFill)
                dashed(chart.targets2, chart.color2)
                // The line in runs between gaps: the area under it, then the line.
                var runs = [], run = []
                for (i = 0; i < vals.length; i++) {
                    var v = vals[i]
                    if (v === null || v === undefined || isNaN(v)) { if (run.length) runs.push(run); run = []; continue }
                    run.push([x(i), y(v), v])
                }
                if (run.length) runs.push(run)
                for (var r = 0; r < runs.length; r++) {
                    var pts = runs[r]
                    ctx.beginPath()
                    ctx.moveTo(pts[0][0], H - 4)
                    for (i = 0; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1])
                    ctx.lineTo(pts[pts.length - 1][0], H - 4)
                    ctx.closePath()
                    ctx.globalAlpha = 0.12
                    ctx.fillStyle = theme.winOkFill
                    ctx.fill()
                    ctx.globalAlpha = 1
                    ctx.beginPath()
                    ctx.moveTo(pts[0][0], pts[0][1])
                    for (i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1])
                    if (pts.length === 1) ctx.lineTo(pts[0][0] + 1, pts[0][1])
                    ctx.strokeStyle = theme.winOkFill
                    ctx.lineWidth = 1.5
                    ctx.stroke()
                }
                // Worse than the threshold: amber points.
                ctx.fillStyle = theme.winWarnFill
                for (r = 0; r < runs.length; r++)
                    for (i = 0; i < runs[r].length; i++)
                        if (bad(runs[r][i][2])) { ctx.beginPath(); ctx.arc(runs[r][i][0], runs[r][i][1], 2.5, 0, 2 * Math.PI); ctx.fill() }
                // The last point.
                if (runs.length) {
                    var last = runs[runs.length - 1][runs[runs.length - 1].length - 1]
                    ctx.fillStyle = theme.winOkFill
                    ctx.beginPath(); ctx.arc(last[0], last[1], 3, 0, 2 * Math.PI); ctx.fill()
                }
                // Camera 2's own line: its blue, no fill; its points worse than the threshold amber; a dot on its last.
                var v2 = series2 || [], start2 = n - v2.length, last2 = null
                function x2(k) { return LEFT + (start2 + k) * (W - LEFT - 4) / (n - 1) }
                ctx.strokeStyle = chart.color2
                ctx.lineWidth = 1.5
                var open2 = false
                ctx.beginPath()
                for (i = 0; i < v2.length; i++) {
                    var w2 = v2[i]
                    if (w2 === null || w2 === undefined || isNaN(w2)) { open2 = false; continue }
                    if (open2) ctx.lineTo(x2(i), y(w2)); else ctx.moveTo(x2(i), y(w2))
                    open2 = true
                    last2 = [x2(i), y(w2)]
                }
                ctx.stroke()
                ctx.fillStyle = theme.winWarnFill
                for (i = 0; i < v2.length; i++)
                    if (v2[i] !== null && v2[i] !== undefined && !isNaN(v2[i]) && bad(v2[i])) { ctx.beginPath(); ctx.arc(x2(i), y(v2[i]), 2.5, 0, 2 * Math.PI); ctx.fill() }
                if (last2) { ctx.fillStyle = chart.color2; ctx.beginPath(); ctx.arc(last2[0], last2[1], 3, 0, 2 * Math.PI); ctx.fill() }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 4
            spacing: 6
            PlainText { id: spanLabel; text: chart.spanText; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
            PlainText {
                objectName: "chartStats"
                text: chart.statsBelow ? "" : chart.statsText
                color: theme.winText2; font.family: theme.font; font.pixelSize: 13
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            PlainText { id: endLabel; text: chart.endText; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
        }
        PlainText {
            id: statsLine
            objectName: "chartStatsBelow"
            visible: chart.statsBelow
            text: chart.statsText
            color: theme.winText2; font.family: theme.font; font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
    }
}
