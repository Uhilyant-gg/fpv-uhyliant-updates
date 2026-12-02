import QtQuick

// Draws the reticle and the horizon on a Canvas context. One drawing for the OSD over the video and
// for the pictures in the OSD settings (card 5), so the choice looks exactly like the flight screen.
QtObject {
 // Each line twice: a dark outline under the colour, so it reads on snow and on dark ground.
 function strokeBoth(ctx, color, lw, drawFn, fill) {
  ctx.lineCap = "round"
  ctx.lineJoin = "round"
  ctx.strokeStyle = "rgba(0,0,0,0.55)"; ctx.lineWidth = lw + 2; ctx.beginPath(); drawFn(); ctx.stroke()
  ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.beginPath(); drawFn(); ctx.stroke()
  if (fill) { ctx.fillStyle = color; ctx.beginPath(); drawFn(); ctx.fill() }
 }

 // The reticle in a square of side s at (0, 0).
 function reticle(ctx, shape, s, color, lw) {
  var c = s / 2
  function both(drawFn, fill) { strokeBoth(ctx, color, lw, drawFn, fill) }
  var dot = function() { ctx.arc(c, c, Math.max(1.5, lw * 1.2), 0, Math.PI * 2) }
  if (shape === "cross") {
   var g = s * 0.14
   both(function() { ctx.moveTo(c, 2); ctx.lineTo(c, c - g); ctx.moveTo(c, c + g); ctx.lineTo(c, s - 2); ctx.moveTo(2, c); ctx.lineTo(c - g, c); ctx.moveTo(c + g, c); ctx.lineTo(s - 2, c) })
   both(dot, true)
  } else if (shape === "dot") {
   both(function() { ctx.arc(c, c, Math.max(2, lw * 2), 0, Math.PI * 2) }, true)
  } else if (shape === "circle") {
   both(function() { ctx.arc(c, c, s * 0.36, 0, Math.PI * 2) })
   both(dot, true)
  } else if (shape === "brackets") {
   var a = s * 0.28, e = 3
   both(function() {
    ctx.moveTo(e, e + a); ctx.lineTo(e, e); ctx.lineTo(e + a, e)
    ctx.moveTo(s - e - a, e); ctx.lineTo(s - e, e); ctx.lineTo(s - e, e + a)
    ctx.moveTo(s - e, s - e - a); ctx.lineTo(s - e, s - e); ctx.lineTo(s - e - a, s - e)
    ctx.moveTo(e + a, s - e); ctx.lineTo(e, s - e); ctx.lineTo(e, s - e - a)
   })
  } else if (shape === "tee") {
   // A cross without its top arm: the target above the centre stays open.
   var t = s * 0.14
   both(function() { ctx.moveTo(c, c + t); ctx.lineTo(c, s - 2); ctx.moveTo(2, c); ctx.lineTo(c - t, c); ctx.moveTo(c + t, c); ctx.lineTo(s - 2, c) })
   both(dot, true)
  } else if (shape === "chevron") {
   // «^»: its tip is the aiming point.
   both(function() { ctx.moveTo(c - s * 0.36, c + s * 0.3); ctx.lineTo(c, c); ctx.lineTo(c + s * 0.36, c + s * 0.3) })
  } else if (shape === "diamond") {
   var d = s * 0.3
   both(function() { ctx.moveTo(c, c - d); ctx.lineTo(c + d, c); ctx.lineTo(c, c + d); ctx.lineTo(c - d, c); ctx.closePath() })
   both(dot, true)
  } else {
   // The flight path marker («пташка»): a small ring with wings and a fin.
   var r = s * 0.16
   both(function() { ctx.moveTo(c + r, c); ctx.arc(c, c, r, 0, Math.PI * 2) })
   both(function() { ctx.moveTo(c - r, c); ctx.lineTo(c - r - s * 0.28, c); ctx.moveTo(c + r, c); ctx.lineTo(c + r + s * 0.28, c); ctx.moveTo(c, c - r); ctx.lineTo(c, c - r - s * 0.18) })
  }
 }

 // The horizon around the point (cx, cy) for a centre box w × h. roll and pitch in degrees; when
 // known is false only the level line is drawn (the flight screen writes "no data" under it).
 // The canvas may be larger than the box: the line and the ladder go on to the canvas's edge.
 function horizon(ctx, type, cx, cy, w, h, roll, pitch, known, color, lw, fontPx) {
  function both(drawFn) { strokeBoth(ctx, color, lw, drawFn, false) }
  var ppd = h / 60  // pixels per degree of pitch: ±30° fill the centre box
  var half = w / 2, gap = w * 0.12
  // Fixed to the screen: INAV-style side bars and the roll scale.
  if (type === "sidebars") {
   var bx = half * 1.05, bh = h * 0.42
   both(function() {
    for (var side = -1; side <= 1; side += 2) {
     var x = cx + side * bx
     ctx.moveTo(x, cy - bh); ctx.lineTo(x, cy + bh)
     for (var k = -2; k <= 2; k++) { ctx.moveTo(x, cy + k * bh / 2); ctx.lineTo(x - side * (k === 0 ? 10 : 5), cy + k * bh / 2) }
    }
   })
  }
  if (type === "rollarc") {
   var R = half * 0.9, top = -Math.PI / 2
   both(function() {
    ctx.moveTo(cx + R * Math.cos(top - Math.PI / 3), cy + R * Math.sin(top - Math.PI / 3))
    ctx.arc(cx, cy, R, top - Math.PI / 3, top + Math.PI / 3)
    var ticks = [-60, -45, -30, -20, -10, 0, 10, 20, 30, 45, 60]
    for (var i = 0; i < ticks.length; i++) {
     var a = top + ticks[i] * Math.PI / 180, len = (ticks[i] % 30 === 0) ? 10 : 6
     ctx.moveTo(cx + R * Math.cos(a), cy + R * Math.sin(a)); ctx.lineTo(cx + (R + len) * Math.cos(a), cy + (R + len) * Math.sin(a))
    }
   })
   if (known) {
    // The pointer turns with the horizon: it shows how far the drone is banked.
    var p = top - Math.max(-60, Math.min(60, roll)) * Math.PI / 180, tip = R - 3, base = R - 13, wd = 0.06
    ctx.beginPath()
    ctx.moveTo(cx + tip * Math.cos(p), cy + tip * Math.sin(p))
    ctx.lineTo(cx + base * Math.cos(p - wd), cy + base * Math.sin(p - wd))
    ctx.lineTo(cx + base * Math.cos(p + wd), cy + base * Math.sin(p + wd))
    ctx.closePath()
    ctx.lineWidth = 2; ctx.strokeStyle = "rgba(0,0,0,0.55)"; ctx.stroke()
    ctx.fillStyle = color; ctx.fill()
   }
  }
  // Turned with the drone: the line itself and the pitch ladder.
  ctx.save()
  ctx.translate(cx, cy)
  if (known) { ctx.rotate(-roll * Math.PI / 180); ctx.translate(0, pitch * ppd) }
  if (type === "dotted") {
   // Betaflight-style: a row of short dashes with the centre free.
   both(function() {
    for (var x = gap; x < half * 0.95; x += 9) {
     ctx.moveTo(x, 0); ctx.lineTo(Math.min(half * 0.95, x + 4), 0)
     ctx.moveTo(-x, 0); ctx.lineTo(-Math.min(half * 0.95, x + 4), 0)
    }
   })
  } else {
   both(function() {
    ctx.moveTo(-half * 0.95, 0); ctx.lineTo(-gap, 0); ctx.moveTo(gap, 0); ctx.lineTo(half * 0.95, 0)
    if (type === "wings") { ctx.moveTo(-half * 0.95, 0); ctx.lineTo(-half * 0.95, h * 0.06); ctx.moveTo(half * 0.95, 0); ctx.lineTo(half * 0.95, h * 0.06) }
   })
  }
  if (type === "ladder" && known) {
   ctx.font = "bold " + Math.round(fontPx) + "px sans-serif"
   for (var deg = -90; deg <= 90; deg += 10) {
    if (deg === 0 || Math.abs(deg - pitch) > 45) continue  // the rungs around the present pitch
    var y = -deg * ppd, len = half * 0.45
    both(function() {
     if (deg > 0) { ctx.moveTo(-len, y); ctx.lineTo(-gap, y); ctx.moveTo(gap, y); ctx.lineTo(len, y) }
     else for (var xx = gap; xx < len; xx += 8) { ctx.moveTo(-xx, y); ctx.lineTo(-Math.min(len, xx + 4), y); ctx.moveTo(xx, y); ctx.lineTo(Math.min(len, xx + 4), y) }
    })
    ctx.fillStyle = color; ctx.fillText(String(Math.abs(deg)), len + 4, y + 4)
   }
  }
  ctx.restore()
 }
}
