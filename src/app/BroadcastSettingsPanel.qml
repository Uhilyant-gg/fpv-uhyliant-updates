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

 component Choice: RowLayout {
  id: choice
  property string key
  property string label
  property var values: []
  spacing: 4
  Text { text: choice.label; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; Layout.preferredWidth: 60 }
  Repeater {
   model: choice.values
   delegate: Button {
    required property var modelData
    objectName: "broadcastOption-" + choice.key + "-" + modelData.value
    readonly property bool on: root.opts[choice.key] === modelData.value
    text: modelData.text
    enabled: !root.locked
    font.family: theme.font; font.pixelSize: 14
    implicitHeight: 34
    onClicked: broadcastRuntime.setOption(choice.key, modelData.value)
    HoverHint { text: modelData.hint || "" }
    background: Rectangle { radius: 14; opacity: parent.enabled ? 1 : 0.5; color: parent.on ? theme.winAccentBg : (parent.hovered ? theme.winTile : "transparent"); border.width: 1; border.color: parent.on ? theme.winAccentBorder : theme.winBorderStrong }
    contentItem: Text { text: parent.text; font: parent.font; opacity: parent.enabled ? 1 : 0.5; color: parent.on ? theme.winAccentText : theme.winText; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
   }
  }
 }

 Flickable {
  anchors.fill: parent
  contentWidth: width
  contentHeight: column.implicitHeight
  clip: true
  ColumnLayout {
   id: column
   width: parent.width
   spacing: 12
   WindowHeader { icon: "broadcast"; title: "Трансляція відео"; closable: false }
   Text {
    text: "Запуск, зупинка й поточний стан — на польотному екрані, кнопка «◉ LIVE» поруч із записом. Трансляція йде через інтернет комп’ютера і не додає навантаження на канал дрона."
    color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text {
    objectName: "broadcastLockedNote"
    visible: root.locked
    text: "Трансляція запущена: щоб змінити налаштування, спершу зупиніть її."
    color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }

   // 1. Where to.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: addressColumn.implicitHeight + 20
    radius: 10; color: theme.winTile
    ColumnLayout {
     id: addressColumn
     anchors.fill: parent; anchors.margins: 10; spacing: 8
     Text { text: "Куди передавати"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
     Text {
      text: "Вставте адресу сервера або сервісу: rtsp://, rtsps://, rtmp://, rtmps:// (YouTube, Facebook, Telegram) або srt://. Логін і пароль можна вписати прямо в адресу."
      color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     RowLayout {
      Layout.fillWidth: true; spacing: 8
      visible: broadcastRuntime.destinationSet
      Text { text: "Зараз:"; color: theme.winText2; font.family: theme.font; font.pixelSize: 14 }
      Text { objectName: "broadcastDestinationMasked"; text: broadcastRuntime.destinationMasked; color: theme.winText; font.family: theme.font; font.pixelSize: 14; elide: Text.ElideMiddle; Layout.fillWidth: true }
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
     Text { objectName: "broadcastFieldProblem"; visible: root.fieldProblem !== ""; text: root.fieldProblem; color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Text {
      objectName: "broadcastSettingsStatus"
      visible: broadcastRuntime.status !== "" && !broadcastRuntime.active
      text: broadcastRuntime.status
      color: broadcastRuntime.statusLevel === "error" ? theme.winBadText : (broadcastRuntime.statusLevel === "ok" ? theme.winOkText : theme.winText2)
      font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
    }
   }

   // 2b. The USB camera's second stream (owner decision C): on air as its window over the main video, or not.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: secondRow.implicitHeight + 20
    radius: 10; color: theme.winTile
    Choice {
     id: secondRow
     anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 10
     key: "second"; label: "USB-відео"
     values: [{value: "0", text: "Лише основне", hint: "У трансляції лише відео з камери."},
              {value: "1", text: "Основне + тепловізор", hint: "Вікно другого відео (USB-пристрій) поверх основного, там, де воно на екрані."}]
    }
   }
   // 2c. The camera's sound on air (owner 2026-12-16): on by default, may change while on air.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: soundCheck.implicitHeight + 16
    radius: 10; color: theme.winTile
    WinCheckBox {
     id: soundCheck
     objectName: "broadcastOption-sound"
     anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 10
     text: "Передавати звук"
     checked: root.opts.sound !== "0"
     onToggled: broadcastRuntime.setOption("sound", checked ? "1" : "0")
     hint: "Звук з мікрофона камери — у трансляцію. Можна змінити й під час трансляції. Вимкнено: глядачі чують тишу."
    }
   }
   // 2. What goes on air.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: contentColumn.implicitHeight + 20
    radius: 10; color: theme.winTile
    ColumnLayout {
     id: contentColumn
     anchors.fill: parent; anchors.margins: 10; spacing: 8
     Text { text: "Що транслювати"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
     Repeater {
      model: [
       {value: "clean", text: "Чисте відео", detail: "Лише картинка камери, без OSD станції і без вікон. OSD камери чи польотника, якщо він є у відео, лишається."},
       {value: "osd", text: "Відео з OSD", detail: "Основний потік і OSD станції: телеметрія, батарея, зв’язок — як на польотному екрані, але без додаткових вікон."},
       {value: "screen", text: "Усе як на екрані", detail: "Основний потік, OSD і всі вікна додаткових потоків поверх нього — рівно те, що бачить пілот."}
      ]
      delegate: Button {
       id: card
       required property var modelData
       objectName: "broadcastContent-" + modelData.value
       readonly property bool on: root.opts.content === modelData.value
       Layout.fillWidth: true
       Layout.preferredHeight: contentRow.implicitHeight + 14
       enabled: !root.locked
       onClicked: broadcastRuntime.setOption("content", modelData.value)
       background: Rectangle { radius: 8; opacity: parent.enabled ? 1 : 0.5; color: parent.on ? theme.winAccentBg : (parent.hovered ? theme.winBg : "transparent"); border.width: 1; border.color: parent.on ? theme.winAccentBorder : theme.winBorder }
       contentItem: RowLayout {
        id: contentRow
        spacing: 10
        Rectangle {
         Layout.preferredWidth: 14; Layout.preferredHeight: 14; radius: 7; color: "transparent"; border.width: 1.5
         border.color: card.on ? theme.winAccentFill : theme.winMuted
         Rectangle { anchors.centerIn: parent; width: 8; height: 8; radius: 4; color: theme.winAccentFill; visible: card.on }
        }
        ColumnLayout {
         spacing: 1
         Layout.fillWidth: true
         Text { text: card.modelData.text; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
         Text { text: card.modelData.detail; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        }
       }
      }
     }
    }
   }

   // 3. How it looks.
   Rectangle {
    Layout.fillWidth: true
    implicitHeight: qualityColumn.implicitHeight + 20
    radius: 10; color: theme.winTile
    ColumnLayout {
     id: qualityColumn
     anchors.fill: parent; anchors.margins: 10; spacing: 8
     Text { text: "Якість трансляції"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold }
     Choice { key: "size"; label: "Розмір"; values: [{value: "screen", text: "Як є", hint: "Розмір картинки без змін (до 1080p)."}, {value: "1080", text: "1080p"}, {value: "720", text: "720p", hint: "Добрий вибір для більшості сервісів."}, {value: "480", text: "480p", hint: "Для слабкого інтернету."}] }
     Choice { key: "fps"; label: "Кадри"; values: [{value: "60", text: "60", hint: "Плавніше, але більше навантаження на комп’ютер."}, {value: "30", text: "30", hint: "Звичайний вибір."}, {value: "25", text: "25", hint: "Легше для слабкого комп’ютера й каналу."}] }
     Choice { key: "quality"; label: "Бітрейт"; values: [{value: "high", text: "Висока · 4 Мбіт/с", hint: "Чіткіше, потрібен швидкий інтернет на відвантаження."}, {value: "normal", text: "Середня · 2,5 Мбіт/с", hint: "Робочий вибір для Starlink і мобільного інтернету."}, {value: "low", text: "Економна · 1,2 Мбіт/с", hint: "Для слабкого каналу."}] }
     Text {
      objectName: "broadcastNoSignalNote"
      text: "Трансляція не обривається сама: якщо сигнал з дрона пропаде, глядачі бачитимуть заставку «Немає сигналу з дрона»; якщо інтернет не встигає, станція сама знизить бітрейт і поверне його, коли канал знову тягне; поки йде трансляція, Windows не засинає."
      color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
    }
   }

   Text {
    objectName: "broadcastEncoderNote"
    visible: !broadcastRuntime.encoderAvailable
    text: "Кодувальник із комплекту станції не знайдено, тому трансляція не почнеться. Перевстановіть станцію."
    color: theme.winWarnText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   Text { text: "Запис відео й трансляція налаштовуються окремо й не вмикають одне одного."; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Item { Layout.preferredHeight: 8 }
  }
 }
}
