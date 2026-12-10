import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

// The flights journal: every flight of the black box, newest first, grouped by day.
// On the left the list, on the right what happened in the chosen flight.
Item {
 Theme { id: theme }
 id: root
 property bool keptOpen: false
 signal closeRequested()
 property bool inHub: false  // in a hub the hub's one «Закрити» serves
 property color fg: theme.text
 property color sub: theme.textDim
 property color line: theme.line
 property color green: theme.ok
 property color red: theme.bad
 property color amber: theme.warn
 property string selected: ""
 property var details: ({})
 property bool confirmDelete: false
 // «Точно видалити?» waits: only its button or a click on the list (owner 2.1.14).
 readonly property bool closeBlocked: confirmDelete

 function choose(path) {
  selected = path
  confirmDelete = false
  details = path ? blackBox.flightDetails(path) : ({})
 }
 Component.onCompleted: {
  blackBox.refresh()
  if (blackBox.flights.length > 0) choose(blackBox.flights[0].path)
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   Text { text: "Польотні логи"; color: root.fg; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "flightLogWhatIsKept"; flat: true; Layout.preferredHeight: theme.target; text: root.keptOpen ? "Що записується ▾" : "Що записується ▸"; onClicked: root.keptOpen = !root.keptOpen }
   Button { objectName: "flightLogClose"; visible: !root.inHub; flat: true; Layout.preferredHeight: theme.target; text: "Закрити"; onClicked: root.closeRequested() }
  }

  // Where the flight log is kept: set here, in the flight log itself.
  RowLayout {
   objectName: "flightLogFolderRow"
   Layout.fillWidth: true
   spacing: 8
   Text { text: "Папка журналу:"; color: root.sub; font.pixelSize: 13 }
   Text {
    objectName: "blackBoxFolderText"
    text: blackBox.folder + (blackBox.folderIsDefault ? "  (типова)" : "")
    color: root.fg; font.pixelSize: 13; font.bold: true; elide: Text.ElideMiddle; Layout.fillWidth: true
   }
   Button { objectName: "chooseBlackBoxFolder"; flat: true; text: "Змінити…"; enabled: !blackBox.active; onClicked: boxDialog.open()
    HoverHint { text: "Куди записується журнал кожного польоту: мережа, відео, Starlink, польотник щосекунди і події. Зберігаються останні 200 польотів." } }
   Button { objectName: "flightLogFolder"; flat: true; text: "Відкрити"; onClicked: blackBox.openFolder() }
   Button { objectName: "resetBlackBoxFolder"; flat: true; text: "Типова"; visible: !blackBox.folderIsDefault; enabled: !blackBox.active; onClicked: blackBox.resetFolder() }
  }
  Text { visible: blackBox.error !== ""; text: blackBox.error; color: root.red; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  // Everything a flight log keeps, in plain words (owner decision: a full list, no GPS position).
  Rectangle {
   objectName: "flightLogKeptList"
   visible: root.keptOpen
   Layout.fillWidth: true
   implicitHeight: keptText.implicitHeight + 20
   radius: theme.radius; color: theme.surface2; border.color: theme.line
   Text {
    id: keptText
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 10
    wrapMode: Text.WordWrap; color: root.fg; font.pixelSize: 13; textFormat: Text.PlainText
    text: "Щосекунди, від відкриття екрана польоту до виходу:\n"
     + "• Відео: кадри/с, чи є відео, розмір кадру; кадри/с кожного додаткового потоку.\n"
     + "• Зв’язок: затримка до дрона, пінг до сервера групи, втрати пакетів, нерівність доставки, реальний бітрейт, згладжування, чи є інтернет, висновок станції.\n"
     + "• Налаштування: пресет відео, чи йде запис, скільки вікон відкрито, чи грає звук.\n"
     + "• Польотник: ARM, режим, напруга й заряд АКБ, висота, швидкість, курс, нахил і крен, супутники, відстань додому, якість лінку (LQ).\n"
     + "• Вітер (прогноз): швидкість і напрямок.  • Starlink: затримка антени, втрати, перешкода в небі.\n"
     + "Події з часом: відео зникло / повернулося з причиною; зміна пресета; перемикання «Авто» (на що й чому); ARM / роззброєння; режим польоту; запис почато / зупинено; перешкода Starlink; точки, поставлені на мапі.\n"
     + "Після польоту — підсумок простими словами. Відео польоту — окремо, вкладка «Відео».\n"
     + "Положення дрона (GPS-координати) не записується."
   }
  }

  Text {
   visible: blackBox.flights.length === 0
   text: "Польотів ще немає. Кожен політ записується сам, коли відкривається екран польоту."
   color: root.sub; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Item { visible: blackBox.flights.length === 0; Layout.fillHeight: true }

  RowLayout {
   visible: blackBox.flights.length > 0
   Layout.fillWidth: true
   Layout.fillHeight: true
   spacing: 12

   Rectangle {
    Layout.preferredWidth: 330
    Layout.fillHeight: true
    radius: 10
    color: theme.surface2
    border.color: root.line
    ListView {
     id: list
     objectName: "flightLogList"
     anchors.fill: parent
     anchors.margins: 6
     clip: true
     spacing: 4
     model: blackBox.flights
     section.property: "day"
     section.delegate: Text {
      required property string section
      text: section
      color: root.sub; font.pixelSize: 12; font.bold: true
      topPadding: 8; bottomPadding: 4; leftPadding: 6
     }
     delegate: Button {
      id: row
      required property var modelData
      objectName: "flightLogItem"
      width: list.width
      height: 56
      padding: 8
      background: Rectangle {
       radius: 8
       color: root.selected === row.modelData.path ? theme.okTint : (row.hovered ? theme.surface2 : theme.surface2)
       border.color: root.selected === row.modelData.path ? root.green : theme.hover
      }
      contentItem: RowLayout {
       spacing: 10
       Text { text: row.modelData.time; color: root.fg; font.pixelSize: 16; font.bold: true; font.family: theme.mono }
       ColumnLayout {
        spacing: 0
        Layout.fillWidth: true
        Text { text: row.modelData.camera || "Камера"; color: root.fg; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true }
        Text { text: row.modelData.finished ? row.modelData.duration : "не завершено"; color: root.sub; font.pixelSize: 11 }
       }
       Rectangle { // dropouts at a glance
        radius: 6
        implicitWidth: badge.implicitWidth + 12
        implicitHeight: 20
        color: !row.modelData.finished ? theme.warnTint : (row.modelData.outages > 0 ? theme.badTint : theme.okTint)
        Text {
         id: badge
         anchors.centerIn: parent
         text: !row.modelData.finished ? "?" : (row.modelData.outages > 0 ? "обривів: " + row.modelData.outages : "без обривів")
         color: !row.modelData.finished ? root.amber : (row.modelData.outages > 0 ? root.red : root.green)
         font.pixelSize: 11
        }
       }
      }
      onClicked: root.choose(modelData.path)
     }
    }
   }

   Rectangle {
    Layout.fillWidth: true
    Layout.fillHeight: true
    radius: 10
    color: theme.surface2
    border.color: root.line
    ColumnLayout {
     anchors.fill: parent
     anchors.margins: 14
     spacing: 6
     Text { objectName: "flightLogTitle"; text: (root.details.camera || "") + (root.details.started ? " · " + root.details.started : ""); color: root.fg; font.pixelSize: 17; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
     Text { visible: !!root.details.link; text: "Зв’язок: " + (root.details.link || ""); color: root.sub; font.pixelSize: 12 }
     Repeater {
      model: root.details.lines || []
      delegate: Text { required property string modelData; text: "• " + modelData; color: root.fg; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true }
     }
     Text { visible: (root.details.events || []).length > 0; text: "Події"; color: root.sub; font.pixelSize: 12; font.bold: true; Layout.topMargin: 6 }
     ListView {
      objectName: "flightLogEvents"
      Layout.fillWidth: true
      Layout.fillHeight: true
      clip: true
      model: root.details.events || []
      delegate: RowLayout {
       required property var modelData
       width: ListView.view.width
       spacing: 10
       Text { text: modelData.time; color: root.sub; font.pixelSize: 12; font.family: theme.mono }
       Text { text: modelData.text; color: root.fg; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
      }
     }
     Item { visible: (root.details.events || []).length === 0; Layout.fillHeight: true }
     RowLayout {
      Layout.fillWidth: true
      Button { objectName: "flightLogOpen"; text: "Відкрити папку польоту"; enabled: root.selected !== ""; onClicked: blackBox.openFlight(root.selected) }
      Item { Layout.fillWidth: true }
      Button {
       objectName: "flightLogDelete"
       text: root.confirmDelete ? "Точно видалити?" : "Видалити"
       enabled: root.selected !== ""
       onClicked: {
        if (!root.confirmDelete) { root.confirmDelete = true; return }
        blackBox.deleteFlight(root.selected)
        root.choose(blackBox.flights.length > 0 ? blackBox.flights[0].path : "")
       }
      }
     }
    }
   }
  }
 }
 FolderDialog {
  id: boxDialog
  title: "Папка журналу польотів"
  currentFolder: blackBox.folderUrl
  onAccepted: blackBox.setFolder(selectedFolder.toString())
 }
}
