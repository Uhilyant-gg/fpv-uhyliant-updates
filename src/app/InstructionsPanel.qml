import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

// «Інструкції» from the home menu (owner, 2026-12-03). First: the radio (TX16S) sending every channel to the
// station through our Lua script; the station writes the script onto the radio by itself.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 readonly property bool known: typeof radioSetup !== "undefined" && radioSetup !== null
 // How the main video comes now (LowLatencyPlayer.transport): "udp", "tcp" or "" (no video) — for the UDP guide.
 property string transport: ""

 Component.onCompleted: if (known) radioSetup.setWatching(true)
 Component.onDestruction: if (known) radioSetup.setWatching(false)

 component Step: RowLayout {
  property int number: 0
  property string title: ""
  property string body: ""
  property bool done: false
  default property alias extra: extraColumn.data
  Layout.fillWidth: true
  spacing: 12
  Rectangle {
   Layout.alignment: Qt.AlignTop
   Layout.preferredWidth: 30; Layout.preferredHeight: 30; radius: 15
   color: parent.done ? theme.ok : theme.surface2; border.color: theme.line
   Text { anchors.centerIn: parent; text: parent.parent.done ? "✓" : parent.parent.number; color: parent.parent.done ? theme.bg : theme.text; font.bold: true }
  }
  ColumnLayout {
   id: extraColumn
   Layout.fillWidth: true
   spacing: 4
   Text { text: parent.parent.title; color: theme.text; font.pixelSize: 15; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   Text { visible: text !== ""; text: parent.parent.body; color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true; textFormat: Text.StyledText }
  }
 }

 // One instruction (owner, 2026-12-03: there will be several): its title folds, a click opens it.
 property string openKey: ""
 component Guide: ColumnLayout {
  id: guide
  property string key: ""
  property string title: ""
  property string summary: ""
  readonly property bool open: root.openKey === key
  default property alias content: guideBody.data
  Layout.fillWidth: true
  spacing: 10
  Button {
   objectName: "instructionsGuide_" + guide.key
   Layout.fillWidth: true
   onClicked: root.openKey = guide.open ? "" : guide.key
   background: Rectangle { radius: 8; color: guide.open || parent.hovered ? theme.surface2 : "transparent"; border.color: guide.open ? theme.lineStrong : theme.line }
   contentItem: RowLayout {
    spacing: 10
    ColumnLayout {
     spacing: 2
     Layout.fillWidth: true
     Text { text: guide.title; color: theme.text; font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
     Text { visible: text !== ""; text: guide.summary; color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }
    Text { text: guide.open ? "▾" : "›"; color: theme.textDim; font.pixelSize: 18 }
   }
   padding: 12
  }
  ColumnLayout {
   id: guideBody
   objectName: "instructionsBody_" + guide.key
   visible: guide.open
   Layout.fillWidth: true
   Layout.leftMargin: 12; Layout.rightMargin: 4
   spacing: 14
  }
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   Text { text: "ІНСТРУКЦІЇ"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { text: "Закрити"; onClicked: root.closeRequested() }
  }

  ScrollView {
   id: scroll
   Layout.fillWidth: true
   Layout.fillHeight: true
   clip: true
   contentWidth: availableWidth

   ColumnLayout {
    width: scroll.availableWidth - theme.scrollGutter
    spacing: 14

    Text { text: "Натисніть на інструкцію, щоб її розгорнути."; color: theme.textDim; font.pixelSize: 12; Layout.fillWidth: true }

    Guide {
    key: "radio"
    title: "Пульт RadioMaster TX16S (EdgeTX): усі канали на станцію"
    summary: root.known && radioSetup.installed ? "✓ Скрипт уже на пульті" : "5 кроків, один раз, близько 2 хвилин"
    Text {
     text: "Станція бачитиме кожен канал пульта так, як його видає сам пульт: тумблер на 3 положення — 3 значення. Для цього на пульт ставиться наш маленький скрипт. Один раз, займає 2 хвилини."
     color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
    }

    Step {
     objectName: "instructionsStep1"
     number: 1
     done: root.known && radioSetup.installed
     title: "Підключіть пульт до комп’ютера USB-кабелем і виберіть на пульті «USB Storage (SD)»"
     body: "Станція сама знайде пульт і запише на нього скрипт."
     Text {
      objectName: "instructionsCard"
      text: !root.known ? "" : (radioSetup.installed ? "✓ Скрипт уже на пульті (" + radioSetup.card + ")"
            : (radioSetup.card !== "" ? "Пульт знайдено: " + radioSetup.card : "Пульт як флешку поки не видно…"))
      color: root.known && radioSetup.installed ? theme.ok : theme.text; font.pixelSize: 13; font.bold: true
      wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     RowLayout {
      spacing: 8
      Button { objectName: "instructionsInstall"; text: "Записати скрипт на пульт"; visible: root.known && radioSetup.card !== "" && !radioSetup.installed; onClicked: radioSetup.install() }
      Button { objectName: "instructionsSave"; text: "Зберегти скрипт…"; flat: true; onClicked: saveDialog.open() }
     }
     Text {
      text: "Вручну: збережіть скрипт і скопіюйте його на картку пульта в папку SCRIPTS/FUNCTIONS."
      color: theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
    }
    Step {
     number: 2
     title: "Відключіть USB. На пульті: SYS → «Hardware» (Обладнання) → «USB-VCP» = «LUA»"
    }
    Step {
     number: 3
     title: "SYS → «Global Functions» (Глобальні функції): нова функція"
     body: "Перемикач <b>ON</b>, дія <b>Lua Script</b>, скрипт <b>uhpult</b>. Так скрипт працює в кожній моделі пульта."
    }
    Step {
     number: 4
     title: "Підключіть USB знову і виберіть на пульті «USB Serial (VCP)»"
     body: "Щоб пульт не питав щоразу: SYS → «Hardware» → «USB Mode» = «USB Serial (VCP)»."
    }
    Step {
     objectName: "instructionsStep5"
     number: 5
     done: typeof controllerActions !== "undefined" && controllerActions && controllerActions.via === "script"
     title: "Перевірте: верхня панель → «Пульт» показує «усі канали з пульта»"
     body: "Поворушіть стіки й тумблери — кожен канал рухається так само, як у моніторі каналів пульта. Далі там же призначте тумблери (шторка, потоки, пресет, запис, зум) і один раз налаштуйте стіки."
    }

    }

    // Owner, 2026-12-04: a detailed instruction for UDP (video always over UDP, TCP only the spare way).
    Guide {
    key: "udp"
    title: "Відео по UDP: найменша затримка"
    summary: root.transport === "udp" ? "✓ Зараз відео йде по UDP" : (root.transport === "tcp" ? "⚠ Зараз відео йде по TCP — дивіться кроки нижче" : "Що робити, якщо в рядку камери жовте «TCP»")
    Text {
     text: "Станція завжди бере відео з камери по <b>UDP</b>: втрачений пакет просто пропадає, а наступні кадри не чекають на нього. Тому затримка найменша, а при поганому зв’язку картинка лише на мить «сиплеться», а не зависає. Якщо UDP не доходить, станція сама вмикає запасний спосіб — <b>TCP</b>: відео є, але затримка більша, а при втратах воно може зависати. Тоді в рядку камери на польотній панелі видно жовте <b>«TCP»</b>."
     color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true; textFormat: Text.StyledText
    }
    Step {
     objectName: "instructionsUdpStep1"
     number: 1
     done: root.transport === "udp"
     title: "Перевірте, як іде відео зараз"
     body: "Польотна панель: біля «Кам 1» немає жовтого «TCP» — усе добре. Або «Зв’язок» → рядок «Спосіб відео»: «UDP» (зелена крапка) чи «TCP (запасний)» (жовта)."
     Text {
      objectName: "instructionsUdpNow"
      text: root.transport === "udp" ? "✓ Зараз: UDP" : (root.transport === "tcp" ? "Зараз: TCP (запасний) — UDP не доходить" : "Зараз відео немає — перевірте після підключення до камери")
      color: root.transport === "udp" ? theme.ok : (root.transport === "tcp" ? theme.warn : theme.textDim)
      font.pixelSize: 13; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
    }
    Step {
     number: 2
     title: "Найнадійніше: одна мережа або «Через WireGuard»"
     body: "Коли станція і камера в одній локальній мережі (один роутер чи точка доступу), UDP проходить завжди. Через інтернет виберіть на картці камери «Через WireGuard» (камери з прошивкою Uhiles у групі): відео йде всередині захищеного каналу до ПК групи. Канал ще й зашифрований (зелений замок)."
    }
    Step {
     objectName: "instructionsUdpStep3"
     number: 3
     readonly property bool fwKnown: typeof videoFirewall !== "undefined" && videoFirewall !== null
     done: fwKnown && videoFirewall.state === "ok"
     title: "Дозвольте станції UDP у брандмауері Windows"
     body: "Найпростіше: натисніть <b>«Дозволити UDP»</b> нижче — станція сама додасть правило для себе (Windows один раз спитає дозвіл, натисніть «Так»). Вручну: коли Windows уперше питає «Дозволити доступ?» для FPV Uhyliant — натисніть <b>«Дозволити»</b> і поставте обидві галочки: «Приватні» і «Загальнодоступні» мережі. Якщо колись натиснули «Скасувати»: Пуск → «Брандмауер Захисника Windows» → «Дозволити взаємодію з програмою через брандмауер» → «Змінити параметри» → знайдіть <b>FPV-Uhyliant</b> (немає в списку — «Дозволити іншу програму…» і виберіть FPV-Uhyliant.exe у папці станції) → обидві галочки → OK. Антивірус зі своїм брандмауером: так само дозвольте йому FPV-Uhyliant.exe."
     Text {
      objectName: "instructionsUdpFirewall"
      visible: parent.parent.fwKnown && text !== ""
      text: parent.parent.fwKnown ? videoFirewall.text : ""
      color: parent.parent.fwKnown && videoFirewall.state === "ok" ? theme.ok : theme.text
      font.pixelSize: 13; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true
     }
     Button {
      objectName: "instructionsAllowUdp"
      visible: parent.parent.fwKnown && videoFirewall.needed
      text: "Дозволити UDP"
      onClicked: videoFirewall.allow()
     }
    }
    Step {
     number: 4
     title: "Прямо через інтернет: «Адреса станції» або «Адреса камери»"
     body: "«Адреса станції»: камера сама шле відео на цей ПК по UDP. У налаштуваннях камери натисніть «Прив’язати до цієї мережі» — станція відкриє порт на роутері сама; там же видно номер порту (5600, 5602…). Якщо роутер не дає відкрити його автоматично, відкрийте цей порт <b>UDP</b> на роутері вручну і направте на цей ПК. «Адреса камери» (наприклад, IPv6 від Starlink): якщо роутер станції блокує вхідний UDP, виберіть «Через WireGuard» (крок 2)."
    }
    Step {
     number: 5
     title: "Мережі, які блокують UDP"
     body: "Деякі мережі не пропускають UDP взагалі: готельний чи офісний Wi-Fi, частина мобільних операторів, VPN. У таких мережах вмикайте «Через WireGuard»: камера сама дзвонить на ПК групи, тож працює, якщо до ПК групи можна дістатися з інтернету."
    }
    Step {
     objectName: "instructionsUdpStep6"
     number: 6
     done: root.transport === "udp"
     title: "Нічого перезапускати не треба"
     body: "Поки відео йде по TCP, станція раз на 30 секунд сама перевіряє UDP і, щойно він проходить, переводить відео на нього без перерви. Якщо відео обірветься в польоті, станція одночасно пробує UDP і TCP і бере те, що першим дасть картинку."
    }
    }

    Text { objectName: "instructionsMessage"; visible: text !== ""; text: root.known ? radioSetup.message : ""; color: theme.warn; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
   }
  }
 }

 FileDialog {
  id: saveDialog
  title: "Зберегти скрипт для пульта"
  fileMode: FileDialog.SaveFile
  nameFilters: ["Скрипт Lua (*.lua)"]
  onAccepted: if (root.known) radioSetup.saveScript(selectedFile)
 }
}
