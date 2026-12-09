import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Картинка» of an Uhiles camera, on the camera itself (owner, 2026-12-09; on the flight screen's stream ⚙, owner chose
// it there the same day): brightness, contrast, saturation, the longest shutter, anti-flicker, 3DNR, WDR — never
// mirror/flip. Applied live, kept per camera by the station (camera_picture.py); only what this camera's firmware has.
// The camera is asked while ``watching`` is true (the ⚙ open). The block is there for every camera of ours: when it
// cannot show the controls, one line says why («Тести 2.1.3», 2026-12-10: it used to hide without a word).
ColumnLayout {
 id: box
 objectName: "cameraPicture"
 property string deviceId: ""
 property bool watching: false
 Theme { id: theme }
 property color fg: theme.text
 property color sub: theme.textDim
 property color red: theme.bad
 readonly property bool pictureKnown: typeof cameraPicture !== "undefined" && cameraPicture !== null
 readonly property var picture: pictureKnown && deviceId !== "" ? (cameraPicture.revision, cameraPicture.stateFor(deviceId)) : ({})
 readonly property bool ready: picture.known === true && (picture.keys || []).length > 0
 function follow() { if (!pictureKnown) return; if (watching && deviceId !== "") cameraPicture.watch(deviceId); else cameraPicture.unwatch() }
 onWatchingChanged: follow()
 onDeviceIdChanged: follow()
 Component.onCompleted: follow()
 readonly property string reason: ready ? "" : (picture.reason || "Читаю налаштування камери…")
 visible: deviceId !== ""
 Layout.fillWidth: true
 spacing: 6
 function has(key) { return (box.picture.keys || []).indexOf(key) >= 0 }
 RowLayout {
  Layout.fillWidth: true
  Text { text: "Камера"; color: box.fg; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true }
  Text { visible: box.ready && box.picture.busy === true; text: "застосовую…"; color: box.sub; font.pixelSize: 11 }
  Button {
   objectName: "pictureReset"
   visible: box.ready
   text: "Як у камери"
   onClicked: cameraPicture.resetAll(box.deviceId)
   HoverHint { text: "Повернути все, як задумав виробник сенсора: яскравість, контраст, насиченість, шумозаглушення і WDR — «Авто», витримка — як у камери, мерехтіння — 50 Гц." }
  }
 }
 Repeater {
  model: [
   {key: "brightness", label: "Яскравість", max: 100, neutral: 50, unit: "", hint: "Світліше або темніше все зображення. 50 — як знімає камера."},
   {key: "contrast", label: "Контраст", max: 100, neutral: 50, unit: "", hint: "Різниця між світлим і темним. 50 — як знімає камера."},
   {key: "saturation", label: "Насиченість", max: 200, neutral: 100, unit: " %", hint: "Яскравість кольорів. 100 % — як знімає камера, 0 % — чорно-біле."}
  ]
  RowLayout {
   id: levelRow
   required property var modelData
   objectName: "pictureLevel-" + modelData.key
   visible: box.has(modelData.key)
   Layout.fillWidth: true
   spacing: 6
   readonly property var value: box.picture[modelData.key]
   readonly property bool auto: value === "auto" || value === undefined
   Text { text: levelRow.modelData.label; color: box.fg; font.pixelSize: 13; Layout.preferredWidth: 96; HoverHint { text: levelRow.modelData.hint } }
   Slider {
    id: levelSlider
    objectName: "pictureSlider-" + levelRow.modelData.key
    from: 0; to: levelRow.modelData.max; stepSize: 1
    value: levelRow.auto ? levelRow.modelData.neutral : Number(levelRow.value)
    Layout.fillWidth: true
    onMoved: levelSend.restart()
    Timer { id: levelSend; interval: 150; onTriggered: cameraPicture.set(box.deviceId, levelRow.modelData.key, Math.round(levelSlider.value)) }
   }
   Text {
    text: levelRow.auto ? "авто" : Math.round(Number(levelRow.value)) + levelRow.modelData.unit
    color: levelRow.auto ? box.sub : box.fg; font.pixelSize: 12; horizontalAlignment: Text.AlignRight
    Layout.preferredWidth: 44
   }
   Button {
    objectName: "pictureAuto-" + levelRow.modelData.key
    text: "Авто"; highlighted: levelRow.auto
    onClicked: cameraPicture.set(box.deviceId, levelRow.modelData.key, "auto")
    HoverHint { text: "Як задумав виробник сенсора: камера сама підлаштовує під освітлення." }
   }
  }
 }
 Repeater {
  model: [
   {key: "shutter", label: "Найдовша витримка", hint: "Коротша витримка — менше змазування в русі, але в сутінках темніше й більше шуму. Коротша за 1/100 під лампами може дати мерехтіння.",
    options: [{v: 0, t: "Авто"}, {v: 8333, t: "1/120"}, {v: 4000, t: "1/250"}, {v: 2000, t: "1/500"}, {v: 1000, t: "1/1000"}]},
   {key: "flicker", label: "Лампи мерехтять", hint: "Прибирає смуги й пульсацію під лампами. В Україні мережа 50 Гц.",
    options: [{v: "50", t: "50 Гц"}, {v: "60", t: "60 Гц"}, {v: "off", t: "Вимкнено"}]},
   {key: "nr3d", label: "Шумозаглушення 3DNR", hint: "Менше зерна в сутінках. Вимкнене — менше «шлейфів» за предметами в швидкому русі.",
    options: [{v: "auto", t: "Авто"}, {v: 1, t: "Увімк."}, {v: 0, t: "Вимк."}]},
   {key: "wdr", label: "WDR", hint: "Видно і світле небо, і темну землю в одному кадрі. Може додати шуму в тінях.",
    options: [{v: "auto", t: "Авто"}, {v: 1, t: "Увімк."}, {v: 0, t: "Вимк."}]}
  ]
  ColumnLayout {
   id: choiceRow
   required property var modelData
   objectName: "pictureChoice-" + modelData.key
   visible: box.has(modelData.key)
   Layout.fillWidth: true
   spacing: 2
   Text {
    text: choiceRow.modelData.label + ((choiceRow.modelData.key === "nr3d" || choiceRow.modelData.key === "wdr") && box.picture[choiceRow.modelData.key] === "auto"
          ? (box.picture[choiceRow.modelData.key + "On"] ? " · зараз увімкнено" : " · зараз вимкнено") : "")
    color: box.sub; font.pixelSize: 12
    HoverHint { text: choiceRow.modelData.hint }
   }
   RowLayout {
    Layout.fillWidth: true
    spacing: 4
    Repeater {
     model: choiceRow.modelData.options
     Button {
      required property var modelData
      objectName: "pictureOption-" + choiceRow.modelData.key + "-" + modelData.v
      readonly property bool chosen: String(box.picture[choiceRow.modelData.key]) === String(modelData.v)
      text: (chosen ? "● " : "") + modelData.t
      highlighted: chosen
      Layout.fillWidth: true
      onClicked: cameraPicture.set(box.deviceId, choiceRow.modelData.key, modelData.v)
      HoverHint { text: choiceRow.modelData.hint }
     }
    }
   }
  }
 }
 Text { objectName: "pictureReason"; visible: !box.ready; text: box.reason; color: box.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
 Text { objectName: "pictureMessage"; visible: box.ready && text !== ""; text: box.picture.message || ""; color: box.red; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
}
