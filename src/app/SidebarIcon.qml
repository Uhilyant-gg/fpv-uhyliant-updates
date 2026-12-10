import QtQuick

// Small line icons of the side panel, drawn so they stay sharp at any size and in any color:
// camera, USB camera, thermal camera, map, sound, zone.
Canvas {
 id: icon
 property string kind: "main"
 property color color: "#f4f7fb"
 property bool muted: false
 implicitWidth: 26
 implicitHeight: 26
 onKindChanged: requestPaint()
 onColorChanged: requestPaint()
 onMutedChanged: requestPaint()
 onWidthChanged: requestPaint()
 onHeightChanged: requestPaint()

 function camera(ctx, s) {
  // A camera body with a lens.
  var w = 0.66, h = 0.5
  var x = 0.5 - w / 2 - 0.07, y = 0.5 - h / 2
  ctx.beginPath(); ctx.roundedRect(x * s, y * s, w * s, h * s, 0.08 * s, 0.08 * s); ctx.stroke()
  ctx.beginPath(); ctx.arc((x + w / 2) * s, (y + h / 2) * s, h * 0.3 * s, 0, Math.PI * 2); ctx.stroke()
  ctx.beginPath(); ctx.moveTo((x + w) * s, (y + h * 0.35) * s); ctx.lineTo((x + w + 0.14) * s, (y + h * 0.15) * s)
  ctx.lineTo((x + w + 0.14) * s, (y + h * 0.85) * s); ctx.lineTo((x + w) * s, (y + h * 0.65) * s); ctx.stroke()
 }

 onPaint: {
  var ctx = getContext("2d")
  var s = Math.min(width, height)
  ctx.reset()
  ctx.translate((width - s) / 2, (height - s) / 2)
  ctx.strokeStyle = icon.color
  ctx.fillStyle = icon.color
  ctx.lineWidth = Math.max(1.5, s * 0.075)
  ctx.lineCap = "round"; ctx.lineJoin = "round"
  if (kind === "main") {
   camera(ctx, s)
  } else if (kind === "usb") {
   // The USB trident.
   ctx.beginPath(); ctx.moveTo(0.5 * s, 0.1 * s); ctx.lineTo(0.5 * s, 0.84 * s); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.42 * s, 0.2 * s); ctx.lineTo(0.5 * s, 0.08 * s); ctx.lineTo(0.58 * s, 0.2 * s); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.5 * s, 0.62 * s); ctx.lineTo(0.26 * s, 0.46 * s); ctx.lineTo(0.26 * s, 0.34 * s); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.26 * s, 0.3 * s, 0.06 * s, 0, Math.PI * 2); ctx.fill()
   ctx.beginPath(); ctx.moveTo(0.5 * s, 0.52 * s); ctx.lineTo(0.74 * s, 0.38 * s); ctx.lineTo(0.74 * s, 0.3 * s); ctx.stroke()
   ctx.fillRect(0.68 * s, 0.2 * s, 0.12 * s, 0.1 * s)
   ctx.beginPath(); ctx.arc(0.5 * s, 0.88 * s, 0.07 * s, 0, Math.PI * 2); ctx.fill()
  } else if (kind === "thermal") {
   // A thermometer.
   ctx.beginPath()
   ctx.arc(0.5 * s, 0.74 * s, 0.15 * s, -Math.PI * 0.32, Math.PI * 1.32)
   ctx.lineTo(0.42 * s, 0.18 * s); ctx.arc(0.5 * s, 0.18 * s, 0.08 * s, Math.PI, 0); ctx.closePath(); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.5 * s, 0.74 * s, 0.08 * s, 0, Math.PI * 2); ctx.fill()
   ctx.fillRect(0.47 * s, 0.38 * s, 0.06 * s, 0.32 * s)
   for (var i = 0; i < 3; i++) { ctx.beginPath(); ctx.moveTo(0.66 * s, (0.24 + i * 0.12) * s); ctx.lineTo(0.76 * s, (0.24 + i * 0.12) * s); ctx.stroke() }
  } else if (kind === "map") {
   // A map pin.
   ctx.beginPath()
   ctx.arc(0.5 * s, 0.4 * s, 0.24 * s, Math.PI * 0.82, Math.PI * 2.18)
   ctx.lineTo(0.5 * s, 0.9 * s); ctx.closePath(); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.5 * s, 0.4 * s, 0.08 * s, 0, Math.PI * 2); ctx.fill()
  } else if (kind === "sound") {
   // A speaker with waves, or crossed out when muted.
   ctx.beginPath(); ctx.moveTo(0.14 * s, 0.38 * s); ctx.lineTo(0.3 * s, 0.38 * s); ctx.lineTo(0.5 * s, 0.2 * s)
   ctx.lineTo(0.5 * s, 0.8 * s); ctx.lineTo(0.3 * s, 0.62 * s); ctx.lineTo(0.14 * s, 0.62 * s); ctx.closePath(); ctx.stroke()
   if (muted) {
    ctx.beginPath(); ctx.moveTo(0.64 * s, 0.38 * s); ctx.lineTo(0.86 * s, 0.62 * s); ctx.stroke()
    ctx.beginPath(); ctx.moveTo(0.86 * s, 0.38 * s); ctx.lineTo(0.64 * s, 0.62 * s); ctx.stroke()
   } else {
    ctx.beginPath(); ctx.arc(0.5 * s, 0.5 * s, 0.17 * s, -Math.PI / 4, Math.PI / 4); ctx.stroke()
    ctx.beginPath(); ctx.arc(0.5 * s, 0.5 * s, 0.32 * s, -Math.PI / 4, Math.PI / 4); ctx.stroke()
   }
  } else if (kind === "mic") {
   // A microphone on its stand, slashed when off.
   ctx.beginPath(); ctx.roundedRect(0.38 * s, 0.1 * s, 0.24 * s, 0.44 * s, 0.12 * s, 0.12 * s); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.5 * s, 0.42 * s, 0.22 * s, 0, Math.PI); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.5 * s, 0.64 * s); ctx.lineTo(0.5 * s, 0.82 * s); ctx.moveTo(0.36 * s, 0.86 * s); ctx.lineTo(0.64 * s, 0.86 * s); ctx.stroke()
   if (muted) { ctx.beginPath(); ctx.moveTo(0.18 * s, 0.14 * s); ctx.lineTo(0.82 * s, 0.86 * s); ctx.stroke() }
  } else if (kind === "osd") {
   // A screen with OSD readouts in three corners and a crosshair.
   ctx.beginPath(); ctx.roundedRect(0.08 * s, 0.2 * s, 0.84 * s, 0.6 * s, 0.07 * s, 0.07 * s); ctx.stroke()
   ctx.fillRect(0.16 * s, 0.28 * s, 0.2 * s, 0.07 * s)
   ctx.fillRect(0.64 * s, 0.28 * s, 0.2 * s, 0.07 * s)
   ctx.fillRect(0.16 * s, 0.65 * s, 0.24 * s, 0.07 * s)
   ctx.beginPath(); ctx.moveTo(0.5 * s, 0.42 * s); ctx.lineTo(0.5 * s, 0.58 * s); ctx.moveTo(0.42 * s, 0.5 * s); ctx.lineTo(0.58 * s, 0.5 * s); ctx.stroke()
  } else if (kind === "hand") {
   // Arranging the OSD: a hand with the index finger pointing, dragging a small element.
   ctx.strokeRect(0.08 * s, 0.1 * s, 0.3 * s, 0.16 * s)
   ctx.beginPath()
   ctx.moveTo(0.44 * s, 0.9 * s); ctx.lineTo(0.38 * s, 0.62 * s); ctx.lineTo(0.28 * s, 0.5 * s)
   ctx.quadraticCurveTo(0.32 * s, 0.42 * s, 0.4 * s, 0.48 * s); ctx.lineTo(0.46 * s, 0.54 * s)
   ctx.lineTo(0.46 * s, 0.2 * s); ctx.quadraticCurveTo(0.52 * s, 0.13 * s, 0.58 * s, 0.2 * s)
   ctx.lineTo(0.58 * s, 0.44 * s); ctx.lineTo(0.78 * s, 0.48 * s)
   ctx.quadraticCurveTo(0.86 * s, 0.5 * s, 0.84 * s, 0.6 * s); ctx.lineTo(0.78 * s, 0.9 * s)
   ctx.stroke()
  } else if (kind === "move") {
   // Arranging the OSD: four arrows from the middle.
   ctx.beginPath()
   ctx.moveTo(0.5 * s, 0.12 * s); ctx.lineTo(0.5 * s, 0.88 * s); ctx.moveTo(0.12 * s, 0.5 * s); ctx.lineTo(0.88 * s, 0.5 * s)
   ctx.moveTo(0.4 * s, 0.22 * s); ctx.lineTo(0.5 * s, 0.12 * s); ctx.lineTo(0.6 * s, 0.22 * s)
   ctx.moveTo(0.4 * s, 0.78 * s); ctx.lineTo(0.5 * s, 0.88 * s); ctx.lineTo(0.6 * s, 0.78 * s)
   ctx.moveTo(0.22 * s, 0.4 * s); ctx.lineTo(0.12 * s, 0.5 * s); ctx.lineTo(0.22 * s, 0.6 * s)
   ctx.moveTo(0.78 * s, 0.4 * s); ctx.lineTo(0.88 * s, 0.5 * s); ctx.lineTo(0.78 * s, 0.6 * s)
   ctx.stroke()
  } else if (kind === "local") {
   // Local network: a router with two antennas.
   ctx.beginPath(); ctx.roundedRect(0.14 * s, 0.52 * s, 0.72 * s, 0.26 * s, 0.06 * s, 0.06 * s); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.3 * s, 0.52 * s); ctx.lineTo(0.24 * s, 0.22 * s); ctx.moveTo(0.7 * s, 0.52 * s); ctx.lineTo(0.76 * s, 0.22 * s); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.3 * s, 0.65 * s, 0.035 * s, 0, Math.PI * 2); ctx.arc(0.44 * s, 0.65 * s, 0.035 * s, 0, Math.PI * 2); ctx.fill()
  } else if (kind === "cloud") {
   // WireGuard: a private network of nodes joined by lines.
   var n = [[0.5, 0.18], [0.18, 0.74], [0.82, 0.74], [0.5, 0.52]]
   ctx.beginPath()
   ctx.moveTo(n[0][0] * s, n[0][1] * s); ctx.lineTo(n[3][0] * s, n[3][1] * s)
   ctx.moveTo(n[1][0] * s, n[1][1] * s); ctx.lineTo(n[3][0] * s, n[3][1] * s)
   ctx.moveTo(n[2][0] * s, n[2][1] * s); ctx.lineTo(n[3][0] * s, n[3][1] * s)
   ctx.moveTo(n[0][0] * s, n[0][1] * s); ctx.lineTo(n[1][0] * s, n[1][1] * s); ctx.lineTo(n[2][0] * s, n[2][1] * s); ctx.closePath()
   ctx.stroke()
   for (var i = 0; i < n.length; i++) { ctx.beginPath(); ctx.arc(n[i][0] * s, n[i][1] * s, 0.08 * s, 0, Math.PI * 2); ctx.fill() }
  } else if (kind === "starlink") {
   // Starlink: a satellite dish with a signal.
   ctx.beginPath(); ctx.arc(0.42 * s, 0.58 * s, 0.3 * s, Math.PI * 0.25, Math.PI * 1.25); ctx.closePath(); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.42 * s, 0.58 * s); ctx.lineTo(0.62 * s, 0.38 * s); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.62 * s, 0.38 * s, 0.05 * s, 0, Math.PI * 2); ctx.fill()
   ctx.beginPath(); ctx.arc(0.62 * s, 0.38 * s, 0.16 * s, -Math.PI * 0.45, -Math.PI * 0.05); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.62 * s, 0.38 * s, 0.28 * s, -Math.PI * 0.45, -Math.PI * 0.05); ctx.stroke()
  } else if (kind === "static") {
   // A public ("white") address: the globe.
   ctx.beginPath(); ctx.arc(0.5 * s, 0.5 * s, 0.34 * s, 0, Math.PI * 2); ctx.stroke()
   ctx.beginPath(); ctx.ellipse(0.34 * s, 0.16 * s, 0.32 * s, 0.68 * s); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.16 * s, 0.4 * s); ctx.lineTo(0.84 * s, 0.4 * s); ctx.moveTo(0.16 * s, 0.6 * s); ctx.lineTo(0.84 * s, 0.6 * s); ctx.stroke()
  } else if (kind === "play") {
   // Fly: a solid triangle.
   ctx.beginPath(); ctx.moveTo(0.3 * s, 0.2 * s); ctx.lineTo(0.82 * s, 0.5 * s); ctx.lineTo(0.3 * s, 0.8 * s); ctx.closePath(); ctx.fill()
  } else if (kind === "pilot") {
   // An account: a person, head and shoulders.
   ctx.beginPath(); ctx.arc(0.5 * s, 0.34 * s, 0.16 * s, 0, Math.PI * 2); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.2 * s, 0.86 * s)
   ctx.bezierCurveTo(0.2 * s, 0.6 * s, 0.8 * s, 0.6 * s, 0.8 * s, 0.86 * s); ctx.stroke()
  } else if (kind === "lock" || kind === "lock-open") {
   // The channel is encrypted (closed lock) or not (open shackle), R2 idea 7.
   ctx.beginPath(); ctx.roundedRect(0.22 * s, 0.46 * s, 0.56 * s, 0.4 * s, 0.06 * s, 0.06 * s); ctx.fill()
   ctx.beginPath()
   if (kind === "lock") { ctx.moveTo(0.34 * s, 0.46 * s); ctx.lineTo(0.34 * s, 0.32 * s); ctx.arc(0.5 * s, 0.32 * s, 0.16 * s, Math.PI, 0); ctx.lineTo(0.66 * s, 0.46 * s) }
   else { ctx.moveTo(0.34 * s, 0.46 * s); ctx.lineTo(0.34 * s, 0.26 * s); ctx.arc(0.5 * s, 0.26 * s, 0.16 * s, Math.PI, 0); ctx.lineTo(0.66 * s, 0.3 * s) }
   ctx.stroke()
  } else if (kind === "archive") {
   // Device archive: a box with a lid and a handle slot.
   ctx.strokeRect(0.14 * s, 0.2 * s, 0.72 * s, 0.18 * s)
   ctx.strokeRect(0.2 * s, 0.38 * s, 0.6 * s, 0.44 * s)
   ctx.beginPath(); ctx.moveTo(0.4 * s, 0.52 * s); ctx.lineTo(0.6 * s, 0.52 * s); ctx.stroke()
  } else if (kind === "gear") {
   // Settings: a gear.
   ctx.beginPath()
   for (var t = 0; t < 8; t++) {
    var ang = t * Math.PI / 4
    ctx.moveTo((0.5 + Math.cos(ang) * 0.26) * s, (0.5 + Math.sin(ang) * 0.26) * s)
    ctx.lineTo((0.5 + Math.cos(ang) * 0.4) * s, (0.5 + Math.sin(ang) * 0.4) * s)
   }
   ctx.stroke()
   ctx.beginPath(); ctx.arc(0.5 * s, 0.5 * s, 0.26 * s, 0, Math.PI * 2); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.5 * s, 0.5 * s, 0.1 * s, 0, Math.PI * 2); ctx.stroke()
  } else if (kind === "eye" || kind === "eye-off") {
   // Show the password: an eye; hide it: the eye crossed out.
   ctx.beginPath(); ctx.moveTo(0.08 * s, 0.5 * s); ctx.quadraticCurveTo(0.5 * s, 0.1 * s, 0.92 * s, 0.5 * s)
   ctx.quadraticCurveTo(0.5 * s, 0.9 * s, 0.08 * s, 0.5 * s); ctx.closePath(); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.5 * s, 0.5 * s, 0.13 * s, 0, Math.PI * 2); ctx.fill()
   if (kind === "eye-off") { ctx.beginPath(); ctx.moveTo(0.18 * s, 0.82 * s); ctx.lineTo(0.82 * s, 0.18 * s); ctx.stroke() }
  } else if (kind === "minimize") {
   // A line at the bottom: the window goes down to the task bar.
   ctx.beginPath(); ctx.moveTo(0.22 * s, 0.72 * s); ctx.lineTo(0.78 * s, 0.72 * s); ctx.stroke()
  } else if (kind === "maximize") {
   // One big frame: the window fills the screen.
   ctx.beginPath(); ctx.roundedRect(0.22 * s, 0.22 * s, 0.56 * s, 0.56 * s, 0.05 * s, 0.05 * s); ctx.stroke()
  } else if (kind === "restore") {
   // Two frames: back to a smaller window.
   ctx.beginPath(); ctx.roundedRect(0.2 * s, 0.34 * s, 0.46 * s, 0.46 * s, 0.05 * s, 0.05 * s); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.34 * s, 0.34 * s); ctx.lineTo(0.34 * s, 0.2 * s); ctx.lineTo(0.8 * s, 0.2 * s)
   ctx.lineTo(0.8 * s, 0.66 * s); ctx.lineTo(0.66 * s, 0.66 * s); ctx.stroke()
  } else if (kind === "display") {
   // A monitor on a stand with an arrow to the right: to the other display.
   ctx.beginPath(); ctx.roundedRect(0.1 * s, 0.2 * s, 0.62 * s, 0.44 * s, 0.05 * s, 0.05 * s); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.41 * s, 0.64 * s); ctx.lineTo(0.41 * s, 0.78 * s); ctx.moveTo(0.27 * s, 0.8 * s); ctx.lineTo(0.55 * s, 0.8 * s); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.6 * s, 0.42 * s); ctx.lineTo(0.92 * s, 0.42 * s); ctx.moveTo(0.82 * s, 0.32 * s); ctx.lineTo(0.92 * s, 0.42 * s); ctx.lineTo(0.82 * s, 0.52 * s); ctx.stroke()
  } else if (kind === "keys") {
   // «Гарячі клавіші» (owner 2026-12-11): a «?» in a thin circle.
   ctx.lineWidth = Math.max(1.2, s * 0.06)
   ctx.beginPath(); ctx.arc(0.5 * s, 0.5 * s, 0.4 * s, 0, Math.PI * 2); ctx.stroke()
   ctx.lineWidth = Math.max(1.5, s * 0.08)
   ctx.beginPath(); ctx.arc(0.5 * s, 0.4 * s, 0.12 * s, Math.PI * 1.1, Math.PI * 2.35); ctx.quadraticCurveTo(0.5 * s, 0.5 * s, 0.5 * s, 0.6 * s); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.5 * s, 0.73 * s, 0.045 * s, 0, Math.PI * 2); ctx.fill()
  } else if (kind === "power") {
   // The power sign: leave the program.
   ctx.beginPath(); ctx.arc(0.5 * s, 0.54 * s, 0.28 * s, -Math.PI * 0.32, Math.PI * 1.32); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.5 * s, 0.16 * s); ctx.lineTo(0.5 * s, 0.5 * s); ctx.stroke()
  } else if (kind === "landing") {
   // The probable landing area (owner 2026-12-10: the ↓ was not understood): a small quadcopter above, its fall
   // dotted down to a target on the ground.
   ctx.beginPath(); ctx.moveTo(0.36 * s, 0.12 * s); ctx.lineTo(0.64 * s, 0.3 * s); ctx.moveTo(0.64 * s, 0.12 * s); ctx.lineTo(0.36 * s, 0.3 * s); ctx.stroke()
   var rotors = [[0.33, 0.1], [0.67, 0.1], [0.33, 0.32], [0.67, 0.32]]
   for (var r = 0; r < rotors.length; r++) { ctx.beginPath(); ctx.arc(rotors[r][0] * s, rotors[r][1] * s, 0.07 * s, 0, Math.PI * 2); ctx.stroke() }
   for (var d = 0; d < 3; d++) { ctx.beginPath(); ctx.arc(0.5 * s, (0.44 + d * 0.1) * s, 0.025 * s, 0, Math.PI * 2); ctx.fill() }
   ctx.beginPath(); ctx.ellipse(0.14 * s, 0.7 * s, 0.72 * s, 0.24 * s); ctx.stroke()
   ctx.beginPath(); ctx.ellipse(0.38 * s, 0.77 * s, 0.24 * s, 0.1 * s); ctx.fill()
  } else if (kind === "zone") {
   // The zone (owner 2026-12-10: the magnifier was not understood): the video's frame with the enlarged target in
   // its corner — the small window with a crosshair, as the camera lays it into the video.
   ctx.beginPath(); ctx.roundedRect(0.06 * s, 0.16 * s, 0.88 * s, 0.68 * s, 0.06 * s, 0.06 * s); ctx.stroke()
   ctx.beginPath(); ctx.arc(0.3 * s, 0.4 * s, 0.07 * s, 0, Math.PI * 2); ctx.stroke()
   ctx.beginPath(); ctx.rect(0.48 * s, 0.44 * s, 0.4 * s, 0.34 * s); ctx.fill()
   ctx.save(); ctx.strokeStyle = "#000000"; ctx.globalCompositeOperation = "destination-out"
   ctx.beginPath(); ctx.arc(0.68 * s, 0.61 * s, 0.09 * s, 0, Math.PI * 2); ctx.stroke()
   ctx.beginPath(); ctx.moveTo(0.68 * s, 0.47 * s); ctx.lineTo(0.68 * s, 0.75 * s); ctx.moveTo(0.53 * s, 0.61 * s); ctx.lineTo(0.83 * s, 0.61 * s); ctx.stroke()
   ctx.restore()
  } else if (kind === "target") {
   // Target capture (owner 2026-12-11): the held target's four corner marks round a dot.
   var c = [[0.14, 0.14, 1, 1], [0.86, 0.14, -1, 1], [0.14, 0.86, 1, -1], [0.86, 0.86, -1, -1]]
   for (var k = 0; k < 4; k++) {
    ctx.beginPath()
    ctx.moveTo(c[k][0] * s, (c[k][1] + c[k][3] * 0.22) * s); ctx.lineTo(c[k][0] * s, c[k][1] * s)
    ctx.lineTo((c[k][0] + c[k][2] * 0.22) * s, c[k][1] * s); ctx.stroke()
   }
   ctx.beginPath(); ctx.arc(0.5 * s, 0.5 * s, 0.08 * s, 0, Math.PI * 2); ctx.fill()
  }
 }
}
