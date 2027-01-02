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
 property var videos: []
 property string wanted: ""     // a flight another tab asked for
 signal wantedShown()
 property bool confirmDelete: false
 // «Точно видалити?» waits: only its button or a click on the list (owner 2.1.14).
 readonly property bool closeBlocked: confirmDelete

 function choose(path) {
  selected = path
  confirmDelete = false
  details = ({})
  videos = []
  if (path) blackBox.askFlight(path, typeof dvrRuntime !== "undefined" && dvrRuntime ? dvrRuntime.folder : "")
 }
 function chooseFirst() {
  var list = blackBox.flights
  if (wanted !== "") {
   for (var i = 0; i < list.length; i++) {
    if (list[i].path !== wanted) continue
    choose(wanted)
    wanted = ""
    wantedShown()
    return
   }
  }
  if (selected === "" && list.length > 0) choose(list[0].path)
 }
 function removeSelected() {
  if (!confirmDelete) { confirmDelete = true; return }
  blackBox.deleteFlight(selected)
  choose("")
  chooseFirst()
 }
 Component.onCompleted: {
  blackBox.reload()
  chooseFirst()
 }
 Connections {
  target: blackBox
  function onChanged() { root.chooseFirst() }
  function onDetailsRead(path, details) { if (path === root.selected) root.details = details }
  function onVideosRead(path, videos) { if (path === root.selected) root.videos = videos }
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 12

  // The hub's header already says «Польотні логи»: this heading is only for the panel on its own.
  RowLayout {
   visible: !root.inHub
   Layout.fillWidth: true
   PlainText { text: "Польоти"; color: root.fg; font.pixelSize: theme.title; font.bold: true; Layout.fillWidth: true }
   CloseButton { objectName: "flightLogClose"; onClicked: root.closeRequested() }
  }
  PlainText { visible: blackBox.error !== ""; text: blackBox.error; color: root.red; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  PlainText {
   visible: blackBox.flights.length === 0
   objectName: "flightLogNote"
   text: blackBox.flightsNote
   color: root.sub; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Item { visible: blackBox.flights.length === 0; Layout.fillHeight: true }

  RowLayout {
   visible: blackBox.flights.length > 0
   Layout.fillWidth: true
   Layout.fillHeight: true
   spacing: 12

   Rectangle {
    Layout.preferredWidth: 310
    Layout.fillHeight: true
    radius: 10
    color: "transparent"
    border.color: theme.winBorder
    ListView {
     id: list
     objectName: "flightLogList"
     anchors.fill: parent
     anchors.margins: 8
     clip: true
     spacing: 4
     // The list is read and counted in parts: a new one leaves the pilot where he scrolled, on the same flight.
     readonly property var flights: blackBox.flights
     function show() {
      var at = -1, path = "", inside = 0
      for (var y = 0; !atYBeginning && at < 0 && y < 80; y += 4) at = indexAt(1, contentY + y)  // a day's name is no row
      if (at >= 0) { path = model[at].path; inside = contentY - itemAtIndex(at).y }
      model = flights
      for (var i = 0; path && i < flights.length; i++) {
       if (flights[i].path !== path) continue
       positionViewAtIndex(i, ListView.Beginning)
       contentY = itemAtIndex(i).y + inside
       returnToBounds()
       return
      }
     }
     onFlightsChanged: show()
     Component.onCompleted: show()
     ScrollBar.vertical: ScrollBar { policy: list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
     section.property: "day"
     section.delegate: PlainText {
      required property string section
      text: section
      color: theme.winText2; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold
      topPadding: 8; bottomPadding: 4; leftPadding: 6
     }
     delegate: Button {
      id: row
      required property var modelData
      objectName: "flightLogItem"
      width: list.width - theme.scrollGutter
      height: Math.max(58, rowLine.implicitHeight + 18)
      padding: 9
      background: Rectangle {
       radius: 8
       color: root.selected === row.modelData.path ? theme.winAccentBg : (row.hovered ? theme.winTile : "transparent")
       border.width: 1
       border.color: root.selected === row.modelData.path ? theme.winAccentBorder : theme.winBorder
      }
      contentItem: RowLayout {
       id: rowLine
       spacing: 9
       PlainText { text: row.modelData.time; color: theme.winText; font.family: theme.font; font.pixelSize: 17; font.weight: Font.DemiBold; Layout.alignment: Qt.AlignTop }
       ColumnLayout {
        spacing: 2
        Layout.fillWidth: true
        RowLayout {
         Layout.fillWidth: true
         spacing: 6
         PlainText { text: row.modelData.camera || "Камера"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
         Rectangle { // the breaks at a glance: the same count the details show
          visible: row.modelData.finished
          radius: 6
          implicitWidth: badge.implicitWidth + 12
          implicitHeight: badge.implicitHeight + 4
          color: row.modelData.breaks > 0 ? theme.winWarnBg : theme.winOkBg
          PlainText {
           id: badge
           objectName: "flightLogBadge"
           anchors.centerIn: parent
           text: row.modelData.breaks > 0 ? "обривів: " + row.modelData.breaks : "без обривів"
           color: row.modelData.breaks > 0 ? theme.winWarnText : theme.winOkText
           font.family: theme.font; font.pixelSize: 13
          }
         }
        }
        PlainText {
         objectName: "flightLogItemLine"
         text: [row.modelData.running ? "політ триває" : row.modelData.finished ? "" : "станцію закрито під час польоту", row.modelData.duration, row.modelData.reach].filter(function(x) { return !!x }).join(" · ")
         color: row.modelData.finished ? theme.winText2 : theme.winWarnText
         font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
        }
       }
      }
      onClicked: root.choose(modelData.path)
     }
    }
   }

   ColumnLayout {
    Layout.fillWidth: true
    Layout.fillHeight: true
    spacing: 8
    Flickable {
     id: scroll
     objectName: "flightLogDetails"
     Layout.fillWidth: true
     Layout.fillHeight: true
     clip: true
     contentWidth: width
     contentHeight: column.implicitHeight
     boundsBehavior: Flickable.StopAtBounds
     ScrollBar.vertical: ScrollBar { policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
     ColumnLayout {
      id: column
      width: scroll.width - theme.scrollGutter
      spacing: 8
      PlainText {
       objectName: "flightLogTitle"
       text: [root.details.camera, root.details.started, root.details.link].filter(function(x) { return !!x }).join(" · ")
       color: theme.winText; font.family: theme.font; font.pixelSize: 14; wrapMode: Text.Wrap; Layout.fillWidth: true
      }
      VerdictCard {
       objectName: "flightLogVerdict"
       titleName: "flightLogVerdictTitle"
       textName: "flightLogVerdictText"
       level: (root.details.card || {}).level || "off"
       title: (root.details.card || {}).title || ""
       text: (root.details.card || {}).text || ""
      }
      MetricTiles { objectName: "flightLogTiles"; items: root.details.tiles || [] }
      PlainText {
       objectName: "flightLogRecovery"
       visible: text !== ""
       text: root.details.recovery || ""
       color: theme.winText2; font.family: theme.font; font.pixelSize: 13; wrapMode: Text.Wrap; Layout.fillWidth: true
      }
      RowLayout {
       Layout.fillWidth: true
       spacing: 8
       UnifiedChart {
        id: latencyChart; statsBelow: latencyChart.crowded || lossChart.crowded; objectName: "flightLogLatencyChart"; Layout.preferredWidth: 10
        title: "Затримка, мс"; low: 0; showNow: false; spanText: "початок"; endText: "кінець"; emptyText: "немає даних для цього польоту"
        values: (root.details.latency || {}).values || []; lost: (root.details.latency || {}).lost || []
       }
       UnifiedChart {
        id: lossChart; statsBelow: latencyChart.crowded || lossChart.crowded; objectName: "flightLogLossChart"; Layout.preferredWidth: 10
        title: "Втрати пакетів, %"; low: 0; decimals: 1; showNow: false; spanText: "початок"; endText: "кінець"; emptyText: "немає даних для цього польоту"
        values: (root.details.loss || {}).values || []; lost: (root.details.loss || {}).lost || []
       }
      }
      PlainText { visible: (root.details.events || []).length > 0; text: "Події"; color: theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold; Layout.topMargin: 2 }
      EventsList { objectName: "flightLogEvents"; rowName: "flightLogEvent"; rows: root.details.events || []; limit: 200; timeLength: 8 }
     }
    }
    RowLayout {
     Layout.fillWidth: true
     spacing: 8
     WindowButton {
      objectName: "flightLogVideo"
      visible: root.videos.length > 0 && !root.confirmDelete
      primary: true
      text: "Переглянути відео цього польоту"
      hint: root.videos.length > 1 ? "Записів за цей політ: " + root.videos.length + ". Відкриється перший, решта — у вкладці «Відео»." : "Відкрити в програвачі, вибраному у Windows."
      onClicked: dvrRuntime.playRecording(root.videos[0].path)
     }
     WindowButton { objectName: "flightLogOpen"; visible: !root.confirmDelete; text: "Папка польоту"; onClicked: blackBox.openFlight(root.selected) }
     Item { Layout.fillWidth: true }
     PlainText { visible: root.confirmDelete; text: "Видалити цей політ назавжди?"; color: theme.winBadText; font.family: theme.font; font.pixelSize: 14 }
     WindowButton { objectName: "flightLogDeleteCancel"; visible: root.confirmDelete; text: "Ні, залишити"; onClicked: root.confirmDelete = false }
     WindowButton {
      objectName: "flightLogDelete"
      danger: true
      text: root.confirmDelete ? "Так, видалити" : "Видалити"
      enabled: root.selected !== ""
      onClicked: root.removeSelected()
     }
    }
   }
  }

  // Where the flight log is kept: a quiet settings line under everything.
  RowLayout {
   objectName: "flightLogFolderRow"
   Layout.fillWidth: true
   spacing: 8
   PlainText { text: "Папка журналу:"; color: theme.winText2; font.family: theme.font; font.pixelSize: 13 }
   PlainText {
    objectName: "blackBoxFolderText"
    text: blackBox.folder + (blackBox.folderIsDefault ? "  (типова)" : "")
    color: theme.winText; font.family: theme.font; font.pixelSize: 13; elide: Text.ElideMiddle; Layout.fillWidth: true
   }
   WindowButton { objectName: "chooseBlackBoxFolder"; text: "Змінити…"; enabled: !blackBox.active; onClicked: boxDialog.open()
    hint: "Куди записується журнал кожного польоту: мережа, відео, Starlink, польотник щосекунди і події. Журнали займають до 2 ГБ: далі найстаріші видаляються самі, спершу ті, де мотори не вмикали." }
   WindowButton { objectName: "flightLogFolder"; text: "Відкрити"; onClicked: blackBox.openFolder() }
   // The station's own reports (no tab for them, owner 2026-12-23): the folder is enough.
   WindowButton { objectName: "reportsFolder"; text: "Звіти"; visible: typeof stationReports !== "undefined" && stationReports !== null; onClicked: stationReports.openFolder()
    hint: "Відкрити папку звітів, які станція пише сама. Паролів і ключів у них немає." }
   WindowButton { objectName: "resetBlackBoxFolder"; text: "Типова"; visible: !blackBox.folderIsDefault; enabled: !blackBox.active; onClicked: blackBox.resetFolder() }
   WindowButton { objectName: "flightLogWhatIsKept"; text: root.keptOpen ? "Що записується ▾" : "Що записується ▸"; onClicked: root.keptOpen = !root.keptOpen }
  }
  // Everything a flight log keeps, in plain words (owner decision: a full list, no GPS position).
  Rectangle {
   objectName: "flightLogKeptList"
   visible: root.keptOpen
   Layout.fillWidth: true
   implicitHeight: keptText.implicitHeight + 20
   radius: theme.radius; color: theme.surface2; border.color: theme.line
   PlainText {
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

 }
 FolderDialog {
  id: boxDialog
  title: "Папка журналу польотів"
  currentFolder: blackBox.folderUrl
  onAccepted: blackBox.setFolder(selectedFolder.toString())
 }
}
