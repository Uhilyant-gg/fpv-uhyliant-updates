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
    width: scroll.availableWidth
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
