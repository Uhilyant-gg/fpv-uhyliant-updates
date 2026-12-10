import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Картинка» of an Uhiles camera, on the camera itself (owner, 2026-12-09; on the flight screen's stream ⚙, owner chose
// it there the same day): brightness, contrast, saturation, the longest shutter, anti-flicker, 3DNR, WDR — never
// mirror/flip. Applied live, kept per camera by the station (camera_picture.py); only what this camera's firmware has.
// The camera is asked while ``watching`` is true (the ⚙ open). The block is there for every camera of ours: when it
// cannot show the controls, one line says why («Тести 2.1.3», 2026-12-10: it used to hide without a word).
// Owner's recording of 2.1.5 (2026-12-10: «виправ роботу вікна», «додай пояснення до функціоналу та подумай над
// оптимізацію вікна»): the rows a camera has never come and go (camera_picture remembers them), every line has a fixed
// height (a state or a refusal replaces the grey explanation on the same line), the explanations are visible under
// each control instead of hover-only, choices are compact segmented rows with the label on the left.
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
 spacing: 4
 readonly property int labelWidth: 128
 function has(key) { return (box.picture.keys || []).indexOf(key) >= 0 }
 function applying(key) { return (box.picture.applying || []).indexOf(key) >= 0 }
 function failed(key) { return (box.picture.failed || {})[key] || "" }

 // One line under a control: what it does and when to change it; while the camera takes a click «застосовую…», a
 // refusal in red (the choice stays, sent again by itself). Always one line: nothing moves.
 component Explain: Text {
  property string key: ""
  property string hint: ""
  readonly property string why: box.failed(key)
  text: why !== "" ? "⚠ " + why : (box.applying(key) ? "застосовую…" : hint)
  color: why !== "" ? box.red : (box.applying(key) ? theme.accent : box.sub)
  font.pixelSize: 11
  elide: Text.ElideRight
  maximumLineCount: 1
  Layout.fillWidth: true
  Layout.leftMargin: 2
  Layout.bottomMargin: 3
  HoverHint { text: parent.hint; below: true }
 }

 // A segmented choice: one flat button per value, the chosen one filled.
 component Choice: Button {
  id: option
  property bool chosen: false
  property color tone: theme.accent
  implicitHeight: 28
  padding: 0
  Layout.fillWidth: true
  Layout.preferredWidth: 10  // equal shares of the row
  background: Rectangle {
   radius: 6
   color: option.chosen ? option.tone : (option.hovered ? theme.hover : theme.surface2)
   border.color: option.chosen ? option.tone : theme.line
  }
  contentItem: Text {
   text: option.text
   color: option.chosen ? theme.onAccent : box.fg
   font.pixelSize: 12
   font.bold: option.chosen
   horizontalAlignment: Text.AlignHCenter
   verticalAlignment: Text.AlignVCenter
   elide: Text.ElideRight
  }
 }

 RowLayout {
  Layout.fillWidth: true
  Text { text: "Камера"; color: box.fg; font.pixelSize: 15; font.bold: true; Layout.fillWidth: true }
  Choice {
   objectName: "pictureReset"
   visible: box.ready
   text: "Як у камери"
   Layout.fillWidth: false
   Layout.preferredWidth: 110
   onClicked: cameraPicture.resetAll(box.deviceId)
   HoverHint { text: "Повернути все, як задумав виробник сенсора: яскравість, контраст, насиченість, шумозаглушення і WDR — «Авто», витримка — як у камери, мерехтіння — 50 Гц."; below: true }
  }
 }
 // What this block is, or what went wrong with the camera as a whole: one line, so nothing moves.
 Text {
  objectName: "pictureMessage"
  visible: box.ready
  readonly property string message: box.picture.message || ""
  text: message !== "" ? "⚠ " + message : "Змінюється на самій камері: видно й на екрані, і в записі, і в трансляції."
  color: message !== "" ? box.red : box.sub
  font.pixelSize: 12
  elide: Text.ElideRight
  maximumLineCount: 1
  Layout.fillWidth: true
  Layout.bottomMargin: 4
 }
 Text { objectName: "pictureReason"; visible: !box.ready; text: box.reason; color: box.sub; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }

 // The picture: three levels, one group.
 Rectangle {
  visible: box.ready && (box.has("brightness") || box.has("contrast") || box.has("saturation"))
  Layout.fillWidth: true
  Layout.preferredHeight: levels.implicitHeight + 12
  radius: 8
  color: "transparent"
  border.color: theme.line
  ColumnLayout {
   id: levels
   anchors.fill: parent
   anchors.margins: 6
   spacing: 0
   Repeater {
    model: [
     {key: "brightness", label: "Яскравість", max: 100, neutral: 50, unit: "", hint: "Світліше чи темніше все. «Авто» — камера сама підлаштовує під світло."},
     {key: "contrast", label: "Контраст", max: 100, neutral: 50, unit: "", hint: "Більше — чіткіше в імлі й проти сонця, менше — видно більше в тінях."},
     {key: "saturation", label: "Насиченість", max: 200, neutral: 100, unit: " %", hint: "Сила кольорів: 100 % — як знімає камера, 0 % — чорно-біле."}
    ]
    ColumnLayout {
     id: levelRow
     required property var modelData
     objectName: "pictureLevel-" + modelData.key
     visible: box.has(modelData.key)
     Layout.fillWidth: true
     spacing: 0
     readonly property var value: box.picture[modelData.key]
     readonly property bool auto: value === "auto" || value === undefined
     RowLayout {
      Layout.fillWidth: true
      spacing: 6
      Text { text: levelRow.modelData.label; color: box.fg; font.pixelSize: 13; Layout.preferredWidth: box.labelWidth - 6 }
      Slider {
       id: levelSlider
       objectName: "pictureSlider-" + levelRow.modelData.key
       from: 0; to: levelRow.modelData.max; stepSize: 1
       implicitHeight: 28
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
      }
      Text {
       text: levelRow.auto && !levelSlider.pressed ? "авто" : Math.round(levelSlider.pressed ? levelSlider.value : Number(levelRow.value)) + levelRow.modelData.unit
       color: levelRow.auto && !levelSlider.pressed ? box.sub : box.fg; font.pixelSize: 12; horizontalAlignment: Text.AlignRight
       Layout.preferredWidth: 40
      }
      Choice {
       objectName: "pictureAuto-" + levelRow.modelData.key
       text: "Авто"; chosen: levelRow.auto
       Layout.fillWidth: false
       Layout.preferredWidth: 56
       onClicked: cameraPicture.set(box.deviceId, levelRow.modelData.key, "auto")
      }
     }
     Explain { key: levelRow.modelData.key; hint: levelRow.modelData.hint }
    }
   }
  }
 }

 // The exposure and the cleaning: one compact row each, the label on the left.
 Repeater {
  model: [
   {key: "shutter", label: "Найдовша витримка", hint: "Коротша — менше змазування в русі, але в сутінках темніше й більше шуму.",
    options: [{v: 0, t: "Авто"}, {v: 8333, t: "1/120"}, {v: 4000, t: "1/250"}, {v: 2000, t: "1/500"}, {v: 1000, t: "1/1000"}]},
   {key: "flicker", label: "Лампи мерехтять", hint: "Прибирає смуги й пульсацію під лампами. В Україні — 50 Гц.",
    options: [{v: "50", t: "50 Гц"}, {v: "60", t: "60 Гц"}, {v: "off", t: "Вимкнено"}]},
   {key: "nr3d", label: "Шумозаглушення", hint: "3DNR: менше зерна в сутінках. «Вимк.» — менше шлейфів у швидкому русі.",
    options: [{v: "auto", t: "Авто"}, {v: 1, t: "Увімк."}, {v: 0, t: "Вимк."}]},
   {key: "wdr", label: "WDR", hint: "Видно і світле небо, і темну землю в одному кадрі. Може додати шуму в тінях.",
    options: [{v: "auto", t: "Авто"}, {v: 1, t: "Увімк."}, {v: 0, t: "Вимк."}]}
  ]
  ColumnLayout {
   id: choiceRow
   required property var modelData
   objectName: "pictureChoice-" + modelData.key
   visible: box.ready && box.has(modelData.key)
   Layout.fillWidth: true
   spacing: 0
   readonly property bool switchKey: modelData.key === "nr3d" || modelData.key === "wdr"
   RowLayout {
    Layout.fillWidth: true
    spacing: 3
    Text { text: choiceRow.modelData.label; color: box.fg; font.pixelSize: 13; elide: Text.ElideRight; Layout.preferredWidth: box.labelWidth }
    Repeater {
     model: choiceRow.modelData.options
     Choice {
      required property var modelData
      objectName: "pictureOption-" + choiceRow.modelData.key + "-" + modelData.v
      chosen: String(box.picture[choiceRow.modelData.key]) === String(modelData.v)
      // «Авто» of 3DNR/WDR says what the camera does now.
      text: modelData.t + (choiceRow.switchKey && modelData.v === "auto" && chosen
                           ? (box.picture[choiceRow.modelData.key + "On"] ? " · увімк." : " · вимк.") : "")
      Layout.preferredWidth: choiceRow.switchKey && modelData.v === "auto" ? 16 : 10
      onClicked: cameraPicture.set(box.deviceId, choiceRow.modelData.key, modelData.v)
     }
    }
   }
   Explain { key: choiceRow.modelData.key; hint: choiceRow.modelData.hint }
  }
 }
}
