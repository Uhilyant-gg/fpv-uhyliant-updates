import QtQuick

// The video's layer effect on this PC's graphics card: «Антитуман» (the stream's ⚙), «Чіткість відео» and the
// mouse-wheel zoom:
//   layer.enabled: display.antifog === true || ...; layer.effect: PictureEffect { settings: display }
// Being part of the picture on screen, it is in the recording and broadcast «з OSD» / «усе як на екрані»; «чисте
// відео» is the camera's own stream, copied as it is. The pilot's own brightness/contrast/saturation/shadows/sharpness
// on this PC are gone (owner, 2026-12-10: «приберай, але потрібно щоб був антитуман»): set on the camera instead.
ShaderEffect {
 property var settings: ({})
 property vector2d texel: Qt.vector2d(1 / Math.max(width, 1), 1 / Math.max(height, 1))
 property real antifog: (settings || {}).antifog === true ? 1 : 0
 // Camera 2's brightness / contrast / saturation on this PC (owner 2026-12-17), only when its USB device cannot:
 // extra_windows' pcBrightness… −100…100 → −1…1. Not in the camera's own recording.
 property real pcBrightness: ((settings || {}).pcBrightness || 0) / 100
 property real pcContrast: ((settings || {}).pcContrast || 0) / 100
 property real pcSaturation: ((settings || {}).pcSaturation || 0) / 100
 // «Чіткість відео» (owner, 2026-12-06; the quality bench: +1.5…2.5 VMAF on 720p video): a contrast-adaptive
 // sharpening of the whole picture on the graphics card, always on (owner 2026-12-12: no switch any more). It
 // sharpens flat detail more than strong edges, so no halos.
 // Its strength follows the camera's gain (Тести 2.1.3: in the dark it doubled the sensor's noise, «черв’яки»):
 // cameraGain.sharpen 1 … 0; above 0 the enlarging (Catmull-Rom) stays even when nothing is sharpened.
 property real cas: (typeof station !== "undefined" && station && station.videoSharpen === true)
                    ? Math.max(0.001, (typeof cameraGain !== "undefined" && cameraGain) ? cameraGain.sharpen : 1) : 0
 // The layer's own size (VideoZoom.layerSize): smaller than the item while the shader enlarges the video.
 property size sourceSize: Qt.size(width, height)
 property vector2d srcTexel: Qt.vector2d(1 / Math.max(sourceSize.width, 1), 1 / Math.max(sourceSize.height, 1))
 // The mouse-wheel zoom (VideoZoom.rect): the part of the picture shown, x, y, width, height.
 property vector4d zoom: Qt.vector4d(0, 0, 1, 1)
 // The part shown turned about its middle (cos, sin): the held-still zoom window's counter-roll (TargetZoom).
 property vector2d spin: Qt.vector2d(1, 0)
 fragmentShader: Qt.resolvedUrl("shaders/picture.frag.qsb")
}
