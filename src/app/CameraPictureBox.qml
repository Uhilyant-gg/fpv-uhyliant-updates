import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Картинка» of an Uhiles camera, on the camera itself (owner, 2026-12-09; on the flight screen's stream ⚙, owner chose
// it there the same day): brightness, contrast, saturation, the longest shutter, 3DNR, WDR — never mirror/flip.
// Applied live, kept per camera by the station (camera_picture.py); only what this camera's firmware has.
// The camera is asked while ``watching`` is true (the ⚙ open). The block is there for every camera of ours: when it
// cannot show the controls, one line says why («Тести 2.1.3», 2026-12-10: it used to hide without a word).
// Owner's recording of 2.1.5 (2026-12-10: «виправ роботу вікна», «… подумай над оптимізацію вікна»): the rows a
// camera has never come and go (camera_picture remembers them), every row has a fixed height, a fixed slot shows
// «застосовую…» / a refusal; choices are compact segmented rows with the label on the left. Then (owner, same day):
// «мерехтіння лампи не потрібна функція, просто вистав 50 і прибери налаштування на станції, підказки при наведенні на
// функцію» — no anti-flicker row (the station sets 50 Hz itself), the explanations are hover hints on each control.
ColumnLayout {
 id: box
 objectName: "cameraPicture"
 property string deviceId: ""
 property bool watching: false
 Theme { id: theme }
 property color fg: theme.winText
 property color sub: theme.winText2
 property color red: theme.winBadText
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
 readonly property int labelWidth: 146
 readonly property int hintDelay: 600  // the explanations are read by hovering: no long wait
 readonly property var labels: ({brightness: "Яскравість", contrast: "Контраст", saturation: "Насиченість", shutter: "Найдовша витримка", nr3d: "Шумозаглушення", wdr: "WDR"})
 function has(key) { return (box.picture.keys || []).indexOf(key) >= 0 }
 function applying(key) { return (box.picture.applying || []).indexOf(key) >= 0 }
 function failed(key) { return (box.picture.failed || {})[key] || "" }
 // The camera's own problem first, else the first control it did not take (shown without hovering).
 readonly property string problem: {
  if (box.picture.message) return box.picture.message
  var failed = box.picture.failed || {}
  for (var key in failed) return (box.labels[key] || key) + ": " + failed[key]
  return ""
 }

 // A control's name with its explanation as a hover hint, and a fixed slot after it: «…» while the camera takes a click,
 // a red ⚠ when it did not (the reason on hover and in the line under «Камера»). Nothing moves.
 component Label: RowLayout {
  id: label
  property string key: ""
  property string text: ""
  property string hint: ""
  spacing: 2
  Layout.preferredWidth: box.labelWidth
  Layout.maximumWidth: box.labelWidth
  PlainText {
   objectName: "pictureLabel-" + label.key
   text: label.text; color: box.fg; font.family: theme.font; font.pixelSize: 14; elide: Text.ElideRight
   Layout.fillWidth: true
   HoverHint { text: label.hint; delay: box.hintDelay }
  }
  PlainText {
   objectName: "pictureState-" + label.key
   readonly property string why: box.failed(label.key)
   text: why !== "" ? "⚠" : (box.applying(label.key) ? "…" : "")
   color: why !== "" ? box.red : theme.winAccentText
   font.family: theme.font; font.pixelSize: 14; font.bold: true
   horizontalAlignment: Text.AlignHCenter
   Layout.preferredWidth: 14
   HoverHint { text: parent.why !== "" ? parent.why : "Застосовую на камері…"; delay: box.hintDelay }
  }
 }

 // A segmented choice: one flat button per value, the chosen one filled.
 component Choice: Button {
  id: option
  property bool chosen: false
  property color tone: theme.winAccentFill
  property string hint: ""
  implicitHeight: 32
  padding: 0
  Layout.fillWidth: true
  Layout.preferredWidth: 10  // equal shares of the row
  background: Rectangle {
   radius: 8
   color: option.chosen ? option.tone : (option.hovered ? Qt.lighter(theme.winTile, 1.1) : theme.winTile)
   border.width: 1
   border.color: option.chosen ? option.tone : theme.winBorder
  }
  contentItem: PlainText {
   text: option.text
   color: option.chosen ? "#ffffff" : box.fg
   font.family: theme.font; font.pixelSize: 13
   font.weight: option.chosen ? Font.DemiBold : Font.Normal
   horizontalAlignment: Text.AlignHCenter
   verticalAlignment: Text.AlignVCenter
   elide: Text.ElideRight
  }
  HoverHint { text: option.hint; delay: box.hintDelay }
 }

 RowLayout {
  Layout.fillWidth: true
  PlainText {
   text: "Камера"; color: box.fg; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold; Layout.fillWidth: true
   HoverHint { text: "Змінюється на самій камері: видно й на екрані, і в записі, і в трансляції. Лампи — завжди 50 Гц, станція ставить сама."; delay: box.hintDelay }
  }
  Choice {
   objectName: "pictureReset"
   visible: box.ready
   text: "Як у камери"
   hint: "Повернути все, як задумав виробник сенсора: яскравість, контраст, насиченість і WDR — «Авто», витримка — як у камери. Шумозаглушення — вимкнене, як ставить станція."
   Layout.fillWidth: false
   Layout.preferredWidth: 110
   onClicked: cameraPicture.resetAll(box.deviceId)
  }
 }
 // What went wrong with the camera, or what this block is: one line, so nothing moves.
 PlainText {
  objectName: "pictureMessage"
  visible: box.ready
  text: box.problem !== "" ? "⚠ " + box.problem : "Змінюється на самій камері: і на екрані, і в записі, і в трансляції."
  color: box.problem !== "" ? box.red : box.sub
  font.family: theme.font; font.pixelSize: 13
  elide: Text.ElideRight
  maximumLineCount: 1
  Layout.fillWidth: true
 }
 PlainText { objectName: "pictureReason"; visible: !box.ready; text: box.reason; color: box.sub; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }

 // The picture: three levels, one group.
 Rectangle {
  visible: box.ready && (box.has("brightness") || box.has("contrast") || box.has("saturation"))
  Layout.fillWidth: true
  Layout.preferredHeight: levels.implicitHeight + 12
  radius: 10
  color: "transparent"
  border.color: theme.winBorder
  ColumnLayout {
   id: levels
   anchors.fill: parent
   anchors.margins: 6
   spacing: 4
   Repeater {
    model: [
     {key: "brightness", max: 100, neutral: 50, unit: "", hint: "Світліше чи темніше все зображення. «Авто» — камера сама підлаштовує під світло."},
     {key: "contrast", max: 100, neutral: 50, unit: "", hint: "Різниця між світлим і темним. Більше — чіткіше в імлі й проти сонця, менше — видно більше в тінях. «Авто» — як знімає камера."},
     {key: "saturation", max: 200, neutral: 100, unit: " %", hint: "Сила кольорів: 100 % — як знімає камера, 0 % — чорно-біле. «Авто» — як знімає камера."}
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
     Label { key: levelRow.modelData.key; text: box.labels[levelRow.modelData.key]; hint: levelRow.modelData.hint; Layout.preferredWidth: box.labelWidth - 6; Layout.maximumWidth: box.labelWidth - 6 }
     Slider {
      id: levelSlider
      objectName: "pictureSlider-" + levelRow.modelData.key
      from: 0; to: levelRow.modelData.max; stepSize: 1
      implicitHeight: 34
      Layout.fillWidth: true
      // While the pilot drags, nothing the camera says moves the handle under the mouse.
      Binding on value {
       when: !levelSlider.pressed
       value: levelRow.auto ? levelRow.modelData.neutral : Number(levelRow.value)
       restoreMode: Binding.RestoreNone
      }
      onMoved: levelSend.restart()
      onPressedChanged: if (!pressed && levelSend.running) { levelSend.stop(); levelSend.triggered() }
      Timer { id: levelSend; interval: 150; onTriggered: cameraPicture.set(box.deviceId, levelRow.modelData.key, Math.round(levelSlider.value)) }
      HoverHint { text: levelRow.modelData.hint; delay: box.hintDelay }
     }
     PlainText {
      text: levelRow.auto && !levelSlider.pressed ? "авто" : Math.round(levelSlider.pressed ? levelSlider.value : Number(levelRow.value)) + levelRow.modelData.unit
      color: levelRow.auto && !levelSlider.pressed ? box.sub : box.fg; font.family: theme.font; font.pixelSize: 13; horizontalAlignment: Text.AlignRight
      Layout.preferredWidth: 40
     }
     Choice {
      objectName: "pictureAuto-" + levelRow.modelData.key
      text: "Авто"; chosen: levelRow.auto
      hint: "Як задумав виробник сенсора: камера сама підлаштовує під освітлення."
      Layout.fillWidth: false
      Layout.preferredWidth: 56
      onClicked: cameraPicture.set(box.deviceId, levelRow.modelData.key, "auto")
     }
    }
   }
  }
 }

 // The exposure and the cleaning: one compact row each, the label on the left. No anti-flicker: always 50 Hz.
 Repeater {
  model: [
   {key: "shutter", hint: "Найдовша витримка кадру. Коротша — менше змазування в русі, але в сутінках темніше й більше шуму. Коротша за 1/100 під лампами може дати мерехтіння.",
    options: [{v: 0, t: "Авто"}, {v: 8333, t: "1/120"}, {v: 4000, t: "1/250"}, {v: 2000, t: "1/500"}, {v: 1000, t: "1/1000"}]},
   {key: "nr3d", hint: "Шумозаглушення 3DNR: менше зерна в сутінках. Станція вимикає його сама: увімкнений 3DNR у швидкому русі (поворот, проліт повз предмети) може давати «мозаїку» — великі квадрати застиглої картинки на пів кадру, що зникають за мить. Увімкніть, лише якщо в сутінках забагато зерна.",
    options: [{v: "auto", t: "Авто"}, {v: 1, t: "Увімк."}, {v: 0, t: "Вимк."}]},
   {key: "wdr", hint: "WDR: видно і світле небо, і темну землю в одному кадрі. Може додати шуму в тінях.",
    options: [{v: "auto", t: "Авто"}, {v: 1, t: "Увімк."}, {v: 0, t: "Вимк."}]}
  ]
  RowLayout {
   id: choiceRow
   required property var modelData
   objectName: "pictureChoice-" + modelData.key
   visible: box.ready && box.has(modelData.key)
   Layout.fillWidth: true
   spacing: 3
   readonly property bool switchKey: modelData.key === "nr3d" || modelData.key === "wdr"
   Label { key: choiceRow.modelData.key; text: box.labels[choiceRow.modelData.key]; hint: choiceRow.modelData.hint }
   Repeater {
    model: choiceRow.modelData.options
    Choice {
     required property var modelData
     objectName: "pictureOption-" + choiceRow.modelData.key + "-" + modelData.v
     chosen: String(box.picture[choiceRow.modelData.key]) === String(modelData.v)
     hint: choiceRow.modelData.hint
     // «Авто» of 3DNR/WDR says what the camera does now.
     text: modelData.t + (choiceRow.switchKey && modelData.v === "auto" && chosen
                          ? (box.picture[choiceRow.modelData.key + "On"] ? " · увімк." : " · вимк.") : "")
     Layout.preferredWidth: choiceRow.switchKey && modelData.v === "auto" ? 16 : 10
     onClicked: cameraPicture.set(box.deviceId, choiceRow.modelData.key, modelData.v)
    }
   }
  }
 }
 // 3DNR on (owner 2026-12-10: «додай пояснення, що може бути»): what it can bring, without hovering. Under the last row,
 // so no row above moves when it comes or goes.
 PlainText {
  objectName: "pictureNr3dWarning"
  visible: box.ready && box.has("nr3d") && box.picture.nr3dOn === true
  text: "⚠ Шумозаглушення увімкнене: у швидкому русі може з’являтися «мозаїка» — великі квадрати застиглої картинки, що зникають за мить. «Вимк.» прибирає її, але в сутінках буде більше зерна."
  color: theme.winWarnText
  font.family: theme.font; font.pixelSize: 13
  wrapMode: Text.WordWrap
  Layout.fillWidth: true
 }
}
