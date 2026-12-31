import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Configuration only. Starting/stopping and live status belong on the flight screen ("◉ LIVE").
// The address is a secret: it goes to the Windows secret store and is shown only masked.
Item {
 id: root
 Theme { id: theme }
 readonly property var opts: broadcastRuntime.options
 readonly property bool locked: broadcastRuntime.active
 property string fieldProblem: ""

 function save() {
  if (broadcastRuntime.saveDestination(destinationField.text)) destinationField.text = ""
 }
 // Closed by a click outside or Esc (CenterPopup.saveEdits): a typed address is saved first; a wrong one keeps the window open.
 function saveBeforeClose() {
  if (destinationField.text.trim() === "") return true
  if (root.fieldProblem !== "" || root.locked) return false
  save()
  return destinationField.text === ""
 }

 readonly property var contents: [
  {value: "clean", text: "Чисте відео", detail: "Лише картинка основної камери, навіть коли на екрані велика інша. Без OSD станції і без вікон. OSD камери чи польотника, якщо він є у відео, лишається."},
  {value: "osd", text: "Відео з OSD", detail: "Велике відео, як на екрані, і OSD станції: дані польотника, батарея, зв’язок. Без додаткових вікон і без мапи."},
  {value: "screen", text: "Усе як на екрані", detail: "Велике відео, OSD і всі вікна додаткових потоків там, де вони на екрані, також після обміну місцями. Кнопки, панелі й повідомлення станції глядачі не бачать. Мапу можна сховати галочкою нижче."}
 ]
 function contentDetail() {
  for (var i = 0; i < contents.length; i++) if (contents[i].value === root.opts.content) return contents[i].detail
  return ""
 }
 // The verdict: the one thing that matters now, a problem in red.
 readonly property var verdict: {
  var rt = broadcastRuntime, failed = rt.statusLevel === "error"
  if (!rt.encoderAvailable) return {level: "bad", title: "Трансляція не почнеться", text: ""}
  if (rt.active) return {level: failed ? "bad" : (rt.streaming ? "ok" : "warn"), title: rt.streaming ? "● Йде трансляція" : "Трансляція запускається…", text: rt.status}
  if (failed) return {level: "bad", title: "Трансляція не вдалася", text: rt.status}
  if (!rt.destinationSet) return {level: "off", title: "Адресу не задано", text: "Вставте адресу нижче. Запуск — «◉ LIVE» на екрані польоту."}
  return {level: "ok", title: "Готово до трансляції", text: "Запуск — «◉ LIVE» на екрані польоту."}
 }

 Flickable {
  id: pageScroll
  anchors.fill: parent
  contentWidth: width
  contentHeight: column.implicitHeight
  clip: true
  ScrollBar.vertical: ScrollBar { policy: pageScroll.contentHeight > pageScroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
  ColumnLayout {
   id: column
   width: Math.min(parent.width, 760)
   spacing: 12
   WindowHeader { icon: "broadcast"; title: "Трансляція"; closable: false }
   VerdictCard {
    objectName: "broadcastVerdict"
    level: root.verdict.level
    title: root.verdict.title
    text: root.verdict.text
    titleName: "broadcastVerdictTitle"
    textName: "broadcastVerdictText"
    PlainText {
     objectName: "broadcastEncoderNote"
     visible: !broadcastRuntime.encoderAvailable
     text: "Кодувальник із комплекту станції не знайдено, тому трансляція не почнеться. Перевстановіть станцію."
     color: theme.winBadText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
    PlainText {
     objectName: "broadcastLockedNote"
     visible: root.locked
     text: "Щоб змінити налаштування, спершу зупиніть трансляцію."
     color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
   }

   // 1. Where to.
   SettingCard {
    title: "Куди передавати"
    info: "Адреса сервера або сервісу: rtsp://, rtsps://, rtmp://, rtmps:// (YouTube, Facebook, Telegram) або srt://. Логін і пароль можна вписати прямо в адресу. Запуск, зупинка й поточний стан — на польотному екрані, кнопка «◉ LIVE» поруч із записом. Трансляція йде через інтернет комп’ютера і не додає навантаження на канал дрона."
    RowLayout {
     Layout.fillWidth: true; spacing: 8
     visible: broadcastRuntime.destinationSet
     PlainText { text: "Зараз:"; color: theme.winText2; font.family: theme.font; font.pixelSize: 14 }
     PlainText { objectName: "broadcastDestinationMasked"; text: broadcastRuntime.destinationMasked; color: theme.winText; font.family: theme.font; font.pixelSize: 14; elide: Text.ElideMiddle; Layout.fillWidth: true }
     WindowButton { objectName: "broadcastClear"; text: "Видалити"; danger: true; enabled: !root.locked; onClicked: broadcastRuntime.clearDestination() }
    }
    RowLayout {
     Layout.fillWidth: true; spacing: 8
     TextField {
      id: destinationField
      objectName: "broadcastDestination"
      placeholderText: broadcastRuntime.destinationSet ? "Нова адреса (щоб замінити)" : "rtmp://a.rtmp.youtube.com/live2/ключ-трансляції"
      echoMode: TextInput.Password
      passwordCharacter: "•"
      enabled: !root.locked
      Layout.fillWidth: true
      Layout.preferredHeight: 34
      font.family: theme.font; font.pixelSize: 14
      color: theme.winText
      placeholderTextColor: theme.winMuted
      selectionColor: theme.winAccentFill
      leftPadding: 10; rightPadding: 10; topPadding: 0; bottomPadding: 0
      background: Rectangle { radius: 8; color: "transparent"; border.width: 1; border.color: destinationField.activeFocus ? theme.winAccentFill : theme.winBorderStrong }
      onTextChanged: root.fieldProblem = text.trim() === "" ? "" : broadcastRuntime.checkDestination(text)
      onAccepted: root.save()
     }
     WindowButton {
      objectName: "broadcastSave"
      text: "Зберегти"
      primary: true
      enabled: !root.locked && destinationField.text.trim() !== "" && root.fieldProblem === ""
      Layout.preferredHeight: 34
      onClicked: root.save()
     }
    }
    PlainText { objectName: "broadcastFieldProblem"; visible: root.fieldProblem !== ""; text: root.fieldProblem; color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    PlainText {
     objectName: "broadcastSettingsStatus"
     visible: broadcastRuntime.status !== "" && !broadcastRuntime.active
     text: broadcastRuntime.status
     color: broadcastRuntime.statusLevel === "error" ? theme.winBadText : (broadcastRuntime.statusLevel === "ok" ? theme.winOkText : theme.winText2)
     font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }
   }

   // 2. What goes on air.
   SettingCard {
    title: "Що транслювати"
    info: "Запис відео й трансляція налаштовуються окремо й не вмикають одне одного."
    SettingRow {
     label: "Вміст"; prefix: "broadcastContent"; current: root.opts.content; enabled: !root.locked
     onChosen: function(value) { broadcastRuntime.setOption("content", value) }
     values: root.contents.map(function(c) { return {value: c.value, text: c.text, hint: c.detail} })
    }
    PlainText {
     objectName: "broadcastContentDetail"
     text: root.contentDetail()
     color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap
     Layout.fillWidth: true; Layout.leftMargin: 130
    }
    // The USB camera's second stream (owner decision C): on air as its window over the main video, or not.
    SettingRow {
     label: "Камера 2 · USB"; prefix: "broadcastOption-second"; current: root.opts.second; enabled: !root.locked && root.opts.content !== "screen"
     onChosen: function(value) { broadcastRuntime.setOption("second", value) }
     values: [{value: "0", text: "Лише основна", hint: "У трансляції лише відео з камери."},
              {value: "1", text: "Основна + камера 2", hint: "Вікно другого відео (USB-пристрій) поверх основного, там, де воно на екрані."}]
    }
    PlainText {
     objectName: "broadcastSecondNote"
     visible: root.opts.content === "screen"
     text: "Не використовується: «Усе як на екрані» — камера 2 вже є в трансляції, якщо вона на екрані."
     color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap
     Layout.fillWidth: true; Layout.leftMargin: 130
    }
    // The drone's place is on the map: shown unless the pilot hides it (owner 2026-12-24), may change while on air.
    WinCheckBox {
     objectName: "broadcastOption-map"
     visible: root.opts.content === "screen"
     text: "Показувати мапу глядачам"
     checked: root.opts.map === "1"
     onToggled: broadcastRuntime.setOption("map", checked ? "1" : "0")
     hint: "На мапі видно місце й координати дрона. Вимкнено: глядачі мапи не бачать, а коли вона на весь екран, бачать основну камеру. У записі мапа лишається."
    }
    PlainText {
     objectName: "broadcastMapNote"
     visible: root.opts.content === "screen" && root.opts.map === "1"
     text: "Глядачі побачать, де дрон і дім."
     color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap
     Layout.fillWidth: true; Layout.leftMargin: 26
    }
    // The camera's sound on air (owner 2026-12-16): on by default, may change while on air.
    WinCheckBox {
     objectName: "broadcastOption-sound"
     text: "Передавати звук"
     checked: root.opts.sound !== "0"
     onToggled: broadcastRuntime.setOption("sound", checked ? "1" : "0")
     hint: "Звук з мікрофона камери — у трансляцію. Можна змінити й під час трансляції. Вимкнено: глядачі чують тишу."
    }
   }

   // 3. How it looks.
   SettingCard {
    title: "Якість"
    info: "Трансляція не обривається сама: якщо сигнал з дрона пропаде, глядачі бачитимуть заставку «Немає сигналу з дрона»; якщо інтернет не встигає, станція сама знизить бітрейт і поверне його, коли канал знову тягне; поки йде трансляція, Windows не засинає."
    SettingRow {
     label: "Розмір"; prefix: "broadcastOption-size"; current: root.opts.size; enabled: !root.locked
     onChosen: function(value) { broadcastRuntime.setOption("size", value) }
     values: [{value: "screen", text: "Як є", hint: "Розмір картинки без змін (до 1080p)."}, {value: "1080", text: "1080p"}, {value: "720", text: "720p", hint: "Добрий вибір для більшості сервісів."}, {value: "480", text: "480p", hint: "Для слабкого інтернету."}]
    }
    SettingRow {
     label: "Кадри"; prefix: "broadcastOption-fps"; current: root.opts.fps; enabled: !root.locked
     onChosen: function(value) { broadcastRuntime.setOption("fps", value) }
     values: [{value: "60", text: "60", hint: "Плавніше, але більше навантаження на комп’ютер."}, {value: "30", text: "30", hint: "Звичайний вибір."}, {value: "25", text: "25", hint: "Легше для слабкого комп’ютера й каналу."}]
    }
    SettingRow {
     label: "Бітрейт"; prefix: "broadcastOption-quality"; current: root.opts.quality; enabled: !root.locked
     onChosen: function(value) { broadcastRuntime.setOption("quality", value) }
     values: [{value: "high", text: "Висока · 4 Мбіт/с", hint: "Чіткіше, потрібен швидкий інтернет на відвантаження."}, {value: "normal", text: "Середня · 2,5 Мбіт/с", hint: "Робочий вибір для Starlink і мобільного інтернету."}, {value: "low", text: "Економна · 1,2 Мбіт/с", hint: "Для слабкого каналу."}]
    }
   }
   Item { Layout.preferredHeight: 8 }
  }
 }
}
