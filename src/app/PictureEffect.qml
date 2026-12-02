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
 fragmentShader: Qt.resolvedUrl("shaders/picture.frag.qsb")
}
