import QtQuick

// A small trend line (owner 2026-12-10, «Обладнання» point 6): the last points of one value, readable at a glance.
// Fed at most once a second (hardware_trends); nothing to set up. A dot marks the newest point.
// Shared: any window may use it with `points` (numbers) and `color`.
Canvas {
 id: spark
 Theme { id: theme }
 property var points: []
 property color color: theme.textDim
 // Fixed bounds keep a flat line flat (a 0,1 °C wobble is not a mountain); NaN = from the points.
 property real minSpan: 1
 implicitWidth: 84
 implicitHeight: 22
 onPointsChanged: requestPaint()
 onColorChanged: requestPaint()
 onWidthChanged: requestPaint()
 onHeightChanged: requestPaint()
 onPaint: {
  var ctx = getContext("2d")
  ctx.reset()
  var p = spark.points || []
  if (p.length < 2) return
  var lo = p[0], hi = p[0]
  for (var i = 1; i < p.length; i++) { lo = Math.min(lo, p[i]); hi = Math.max(hi, p[i]) }
  if (hi - lo < spark.minSpan) { var mid = (hi + lo) / 2; lo = mid - spark.minSpan / 2; hi = mid + spark.minSpan / 2 }
  var w = width - 4, h = height - 4
  function x(k) { return 2 + w * k / (p.length - 1) }
  function y(v) { return 2 + h * (1 - (v - lo) / (hi - lo)) }
  ctx.strokeStyle = spark.color
  ctx.lineWidth = 1.5
  ctx.beginPath()
  ctx.moveTo(x(0), y(p[0]))
  for (var j = 1; j < p.length; j++) ctx.lineTo(x(j), y(p[j]))
  ctx.stroke()
  ctx.fillStyle = spark.color
  ctx.beginPath()
  ctx.arc(x(p.length - 1), y(p[p.length - 1]), 2.2, 0, 2 * Math.PI)
  ctx.fill()
 }
}
