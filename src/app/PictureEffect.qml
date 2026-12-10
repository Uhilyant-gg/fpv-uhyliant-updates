import QtQuick

// The pilot's picture settings of one stream (StreamSettingsPanel), as an item's layer effect:
//   layer.enabled: display.adjusted === true; layer.effect: PictureEffect { settings: display }
// Values are stored from -100 to 100 (sharpness 0 to 100); 0 means "as the camera sends it".
// Being part of the picture on screen, it is in the recording and broadcast «з OSD» / «усе як на
// екрані»; «чисте відео» is the camera's own stream, copied as it is.
ShaderEffect {
 property var settings: ({})
 function v(key) { var n = Number((settings || {})[key] || 0); return isFinite(n) ? Math.max(-100, Math.min(100, n)) / 100 : 0 }
 property vector2d texel: Qt.vector2d(1 / Math.max(width, 1), 1 / Math.max(height, 1))
 property real brightness: v("brightness") * 0.25
 property real contrast: 1 + v("contrast") * 0.6
 property real saturation: 1 + v("saturation")
 property real gamma: Math.pow(2, v("gamma"))
 property real sharpness: Math.max(0, v("sharpness"))
 property real antifog: (settings || {}).antifog === true ? 1 : 0
 // The shader's damaged-link inputs, unused since the simulation left (owner, 2026-12-05): kept at 0 so the
 // compiled shader stays as it is.
 readonly property real blocks: 0
 readonly property real grain: 0  // "noise" is reserved in shaders
 property real aspect: width / Math.max(height, 1)
 readonly property real soft: 0
 // «Чіткість відео» (owner, 2026-12-06; the quality bench: +1.5…2.5 VMAF on 720p video): a contrast-adaptive
 // sharpening of the whole picture on the graphics card, on by default, a switch in the OSD settings. It
 // sharpens flat detail more than strong edges, so no halos; the pilot's own «Різкість» adds on top.
 // Its strength follows the camera's gain (Тести 2.1.3: in the dark it doubled the sensor's noise, «черв’яки»):
 // cameraGain.sharpen 1 … 0; above 0 the enlarging (Catmull-Rom) stays even when nothing is sharpened.
 property real cas: (typeof station !== "undefined" && station && station.videoSharpen === true)
                    ? Math.max(0.001, (typeof cameraGain !== "undefined" && cameraGain) ? cameraGain.sharpen : 1) : 0
 // The layer's own size (VideoZoom.layerSize): smaller than the item while the shader enlarges the video.
 property size sourceSize: Qt.size(width, height)
 property vector2d srcTexel: Qt.vector2d(1 / Math.max(sourceSize.width, 1), 1 / Math.max(sourceSize.height, 1))
 // The mouse-wheel zoom (VideoZoom.rect): the part of the picture shown, x, y, width, height.
 property vector4d zoom: Qt.vector4d(0, 0, 1, 1)
 readonly property real time: 0
 fragmentShader: Qt.resolvedUrl("shaders/picture.frag.qsb")
}
