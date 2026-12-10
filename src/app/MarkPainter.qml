import QtQuick

// Draws the reticle and the horizon on a Canvas context. One drawing for the OSD over the video, for the pictures
// in the OSD settings (card 5) and for the comparison sheet, so the choice looks exactly like the flight screen.
//
// 2.1.14 (owner: «топові зручні варіанти»), after the goggles' (DJI, Walksnail, HDZero), the controllers' (Betaflight,
// INAV, ArduPilot) and real aircraft HUDs: thin lines with a dark edge (read on snow and on dark ground), the centre
// left open (the target stays visible), sizes from the OSD scale. Six reticles, five horizons, each one of a kind.
// The horizon is drawn in two parts: what stays fixed to the screen (roll scale, side bars) and what turns and moves
// with the drone (the line and the pitch ladder): the overlay draws the moving part once and turns/moves it on the
// GPU (OsdOverlay), so it follows the drone smoothly at the screen's frame rate.
QtObject {
 // Each line twice: a dark outline under the colour, so it reads on any background.
 function strokeBoth(ctx, color, lw, drawFn, fill) {
  ctx.lineCap = "round"
  ctx.lineJoin = "round"
  ctx.strokeStyle = "rgba(0,0,0,0.6)"; ctx.lineWidth = lw + 2; ctx.beginPath(); drawFn(); ctx.stroke()
  if (fill) { ctx.fillStyle = "rgba(0,0,0,0.6)"; ctx.beginPath(); drawFn(); ctx.fill() }
  ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.beginPath(); drawFn(); ctx.stroke()
  if (fill) { ctx.fillStyle = color; ctx.beginPath(); drawFn(); ctx.fill() }
 }
 // A number with a dark edge.
 function label(ctx, text, x, y, color, fontPx, align) {
  ctx.font = "bold " + Math.round(fontPx) + "px sans-serif"
  ctx.textAlign = align || "left"
  ctx.textBaseline = "middle"
  ctx.lineWidth = Math.max(2, fontPx / 4); ctx.strokeStyle = "rgba(0,0,0,0.7)"; ctx.lineJoin = "round"
  ctx.strokeText(text, x, y)
  ctx.fillStyle = color; ctx.fillText(text, x, y)
 }

 // The reticle in a square of side s at (0, 0).
 function reticle(ctx, shape, s, color, lw) {
  var c = s / 2
  function both(drawFn, fill) { strokeBoth(ctx, color, lw, drawFn, fill) }
  var pip = function() { ctx.moveTo(c + Math.max(1.2, lw * 0.75), c); ctx.arc(c, c, Math.max(1.2, lw * 0.75), 0, Math.PI * 2) }
  if (shape === "dot") {
   // «Точка»: the least on the picture; a dark ring makes it seen on white too.
   both(function() { ctx.moveTo(c + Math.max(2, s * 0.05), c); ctx.arc(c, c, Math.max(2, s * 0.05), 0, Math.PI * 2) }, true)
  } else if (shape === "circle") {
   // «Коло з точкою» (as a red-dot sight): a ring to frame the target, a pip to aim, four short ticks inside.
   var r = s * 0.34, t = s * 0.09
   both(function() {
    ctx.moveTo(c + r, c); ctx.arc(c, c, r, 0, Math.PI * 2)
    ctx.moveTo(c, c - r); ctx.lineTo(c, c - r + t); ctx.moveTo(c, c + r); ctx.lineTo(c, c + r - t)
    ctx.moveTo(c - r, c); ctx.lineTo(c - r + t, c); ctx.moveTo(c + r, c); ctx.lineTo(c + r - t, c)
   })
   both(pip, true)
  } else if (shape === "brackets") {
   // «Кутові дужки»: frames the target without a line across it; the pip marks the exact point.
   var a = s * 0.2, e = s * 0.14
   both(function() {
    ctx.moveTo(e, e + a); ctx.lineTo(e, e); ctx.lineTo(e + a, e)
    ctx.moveTo(s - e - a, e); ctx.lineTo(s - e, e); ctx.lineTo(s - e, e + a)
    ctx.moveTo(s - e, s - e - a); ctx.lineTo(s - e, s - e); ctx.lineTo(s - e - a, s - e)
    ctx.moveTo(e + a, s - e); ctx.lineTo(e, s - e); ctx.lineTo(e, s - e - a)
   })
   both(pip, true)
  } else if (shape === "fpm") {
   // «Пташка» (the HUD's flight path marker): a ring with wings and a fin, the centre open.
   var rr = s * 0.13
   both(function() {
    ctx.moveTo(c + rr, c); ctx.arc(c, c, rr, 0, Math.PI * 2)
    ctx.moveTo(c - rr, c); ctx.lineTo(c - rr - s * 0.24, c); ctx.moveTo(c + rr, c); ctx.lineTo(c + rr + s * 0.24, c)
    ctx.moveTo(c, c - rr); ctx.lineTo(c, c - rr - s * 0.14)
   })
  } else if (shape === "ticks") {
   // «Хрестик зі шкалою»: a gapped cross with two marks on each arm, to judge size and distance.
   var g2 = s * 0.12, end = s * 0.48, m = s * 0.045
   both(function() {
    ctx.moveTo(c, c - g2); ctx.lineTo(c, c - end); ctx.moveTo(c, c + g2); ctx.lineTo(c, c + end)
    ctx.moveTo(c - g2, c); ctx.lineTo(c - end, c); ctx.moveTo(c + g2, c); ctx.lineTo(c + end, c)
    for (var k = 1; k <= 2; k++) {
     var d = g2 + (end - g2) * k / 3
     ctx.moveTo(c - m, c - d); ctx.lineTo(c + m, c - d); ctx.moveTo(c - m, c + d); ctx.lineTo(c + m, c + d)
     ctx.moveTo(c - d, c - m); ctx.lineTo(c - d, c + m); ctx.moveTo(c + d, c - m); ctx.lineTo(c + d, c + m)
    }
   })
   both(pip, true)
  } else {
   // «Хрестик» (default): four thin arms, the centre open, a pip in it.
   var g = s * 0.16
   both(function() { ctx.moveTo(c, c - g); ctx.lineTo(c, 2); ctx.moveTo(c, c + g); ctx.lineTo(c, s - 2); ctx.moveTo(c - g, c); ctx.lineTo(2, c); ctx.moveTo(c + g, c); ctx.lineTo(s - 2, c) })
   both(pip, true)
  }
 }

 // --- The horizon -----------------------------------------------------------------------------------------------
 // half: half the length of the line's wings; ppd: pixels per degree of pitch; fontPx: the ladder's numbers.
 function ladderStyle(type) { return type === "ladder" || type === "hud" }
 function hasRollScale(type) { return type === "rollarc" || type === "hud" }

 // What turns and moves with the drone, around (0, 0) = where the horizon crosses the picture's centre line.
 // span: how far the HUD's full line goes each way (the screen's half diagonal).
 // part: "line" (only the horizon line), "ladder" (only the rungs) or anything else (both).
 function horizonMoving(ctx, type, half, ppd, color, lw, fontPx, span, part) {
  function both(drawFn) { strokeBoth(ctx, color, lw, drawFn, false) }
  var gap = half * 0.14
  var tick = Math.max(4, half * 0.06)
  if (part === "ladder") {
  } else if (type === "hud") {
   both(function() { ctx.moveTo(-span, 0); ctx.lineTo(-gap, 0); ctx.moveTo(gap, 0); ctx.lineTo(span, 0) })
  } else if (type === "sidebars") {
   both(function() { ctx.moveTo(-half * 0.55, 0); ctx.lineTo(-gap, 0); ctx.moveTo(gap, 0); ctx.lineTo(half * 0.55, 0) })
  } else {
   // The line with «wings» bent down at its ends (ladder and roll scale keep the same line).
   var reach = type === "ladder" ? half * 1.05 : half * 0.9
   both(function() {
    ctx.moveTo(-reach, tick); ctx.lineTo(-reach, 0); ctx.lineTo(-gap, 0)
    ctx.moveTo(gap, 0); ctx.lineTo(reach, 0); ctx.lineTo(reach, tick)
   })
  }
  if (!ladderStyle(type) || part === "line") return
  // The pitch ladder (as a fighter's HUD): rungs every 10°, solid above the horizon and dashed below, their end
  // ticks pointing to the horizon, the number at both ends; the HUD adds a short mark every 5°.
  var len = half * 0.42
  for (var deg = -80; deg <= 80; deg += 5) {
   if (deg === 0) continue
   var y = -deg * ppd
   if (deg % 10 !== 0) {
    if (type === "hud") both(function() { ctx.moveTo(-gap * 1.6, y); ctx.lineTo(-gap, y); ctx.moveTo(gap, y); ctx.lineTo(gap * 1.6, y) })
    continue
   }
   var toward = deg > 0 ? tick : -tick
   both(function() {
    if (deg > 0) { ctx.moveTo(-len, y + toward); ctx.lineTo(-len, y); ctx.lineTo(-gap, y); ctx.moveTo(gap, y); ctx.lineTo(len, y); ctx.lineTo(len, y + toward) }
    else {
     ctx.moveTo(-len, y + toward); ctx.lineTo(-len, y)
     ctx.moveTo(len, y + toward); ctx.lineTo(len, y)
     var dash = Math.max(4, half * 0.06)
     for (var x = gap; x < len; x += dash * 1.8) { ctx.moveTo(-x, y); ctx.lineTo(-Math.min(len, x + dash), y); ctx.moveTo(x, y); ctx.lineTo(Math.min(len, x + dash), y) }
    }
   })
   label(ctx, String(Math.abs(deg)), len + fontPx * 0.4, y, color, fontPx, "left")
   label(ctx, String(Math.abs(deg)), -len - fontPx * 0.4, y, color, fontPx, "right")
  }
 }

 // What stays fixed to the screen around the picture's centre (cx, cy): the roll scale, the side bars.
 function horizonFixed(ctx, type, cx, cy, half, color, lw, fontPx) {
  function both(drawFn) { strokeBoth(ctx, color, lw, drawFn, false) }
  if (type === "sidebars") {
   // INAV-style: two short scales left and right of the centre, the gap between them free for the target.
   var bx = half * 1.0, bh = half * 0.5
   both(function() {
    for (var side = -1; side <= 1; side += 2) {
     var x = cx + side * bx
     ctx.moveTo(x, cy - bh); ctx.lineTo(x, cy + bh)
     for (var k = -4; k <= 4; k++) { var w = k === 0 ? half * 0.1 : (k % 2 === 0 ? half * 0.06 : half * 0.035); ctx.moveTo(x, cy + k * bh / 4); ctx.lineTo(x - side * w, cy + k * bh / 4) }
    }
   })
  }
  if (hasRollScale(type)) {
   // The roll scale above the centre, as on an airliner's attitude indicator: 0, 10, 20, 30, 45, 60°.
   var R = rollRadius(half), top = -Math.PI / 2
   both(function() {
    ctx.moveTo(cx + R * Math.cos(top - Math.PI / 3), cy + R * Math.sin(top - Math.PI / 3))
    ctx.arc(cx, cy, R, top - Math.PI / 3, top + Math.PI / 3)
    var ticks = [-60, -45, -30, -20, -10, 0, 10, 20, 30, 45, 60]
    for (var i = 0; i < ticks.length; i++) {
     var a = top + ticks[i] * Math.PI / 180, l = (ticks[i] % 30 === 0) ? half * 0.08 : half * 0.045
     ctx.moveTo(cx + R * Math.cos(a), cy + R * Math.sin(a)); ctx.lineTo(cx + (R + l) * Math.cos(a), cy + (R + l) * Math.sin(a))
    }
   })
  }
 }
 function rollRadius(half) { return half * 0.95 }

 // The roll pointer at the top of the scale, around (cx, cy), before it is turned by the roll.
 function rollPointer(ctx, cx, cy, half, color) {
  var R = rollRadius(half), tip = cy - R + 2, base = tip + Math.max(8, half * 0.09), wd = Math.max(5, half * 0.05)
  ctx.beginPath(); ctx.moveTo(cx, tip); ctx.lineTo(cx - wd, base); ctx.lineTo(cx + wd, base); ctx.closePath()
  ctx.lineJoin = "round"; ctx.lineWidth = 2; ctx.strokeStyle = "rgba(0,0,0,0.6)"; ctx.stroke()
  ctx.fillStyle = color; ctx.fill()
 }

 // The whole horizon in one picture (the settings' tiles and the comparison sheet): around (cx, cy) for a centre
 // box w × h (±30° of pitch fill its height), roll and pitch in degrees; known false = only the level line.
 function horizon(ctx, type, cx, cy, w, h, roll, pitch, known, color, lw, fontPx) {
  var half = w / 2, ppd = h / 60
  horizonFixed(ctx, type, cx, cy, half, color, lw, fontPx)
  ctx.save()
  ctx.translate(cx, cy)
  if (known) { ctx.rotate(-roll * Math.PI / 180); ctx.translate(0, pitch * ppd) }
  horizonMoving(ctx, type, half, ppd, color, lw, fontPx, Math.max(w, h) * 2)
  ctx.restore()
  if (known && hasRollScale(type)) {
   ctx.save()
   ctx.translate(cx, cy); ctx.rotate(-roll * Math.PI / 180); ctx.translate(-cx, -cy)
   rollPointer(ctx, cx, cy, half, color)
   ctx.restore()
  }
 }
}
