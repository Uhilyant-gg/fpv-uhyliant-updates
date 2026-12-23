import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One state per line (owner, 2026-12-02: compact windows «Зв’язок» and «Обладнання»): a dot, a name,
// the value, optional small buttons at the end. A grey explanation, when there is one, opens with a
// click on the line; anything else (settings, results) goes under it through `below`.
ColumnLayout {
 id: line
 Theme { id: theme }
 property string title: ""
 property string value: ""
 property string detail: ""
 property color dot: theme.textDim
 property bool expanded: false
 property int titleWidth: 110
 property int titlePx: 13  // «Обладнання» asks for 14
 property int detailPx: 12
 // A line that opens its own window (owner, 2026-12-05: «Пульт» in «Обладнання»): ▸ at the end, a click opens.
 property bool opens: false
 // A line whose ▸ unfolds what is put in `below` (owner, «Тести 2.0.50» test 1: «Пульт»'s ▸ shows more,
 // «Налаштувати» opens the window); a second click folds it.
 property bool foldable: false
 signal openRequested()
 default property alias extra: tail.data
 // Buttons before the ▸, so the ▸ stays in one column with the other lines (owner, 2026-12-05: «Пульт»).
 property alias beforeArrow: lead.data
 property alias below: under.data
 // A plain-words hint on hover (owner 2026-12-10, «Обладнання» point 7): what this line means.
 property string hint: ""
 // No folding (owner 2026-12-12, «Обладнання»: nothing folds): the explanation is in the hover hint and shows under
 // the line by itself only while `detailShown` (the panel: while the line is amber/red).
 property bool folds: true
 property bool detailShown: false
 Layout.fillWidth: true
 spacing: 2
 RowLayout {
  Layout.fillWidth: true
  spacing: 8
  Rectangle { width: 10; height: 10; radius: 5; color: line.dot }
  PlainText { text: line.title; color: theme.textDim; font.pixelSize: line.titlePx; Layout.preferredWidth: line.titleWidth; elide: Text.ElideRight }
  // A long value wraps (owner, 2.0.45 tests: nothing cut with «…»); the ▸ stays in one column at the right.
  PlainText { text: line.value; color: theme.text; font.pixelSize: 14; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
  Row { id: lead; spacing: 4; visible: children.length > 0; Layout.alignment: Qt.AlignVCenter }
  PlainText { text: line.opens ? "▸" : (!line.folds || (line.detail === "" && !line.foldable) ? "" : (line.expanded ? "▾" : "▸")); color: theme.textDim; font.pixelSize: 13; Layout.preferredWidth: 14; Layout.alignment: Qt.AlignTop; horizontalAlignment: Text.AlignHCenter }
  Row { id: tail; spacing: 4 }
 }
 PlainText { objectName: "compactLineDetail"; visible: (line.folds ? line.expanded : line.detailShown) && line.detail !== ""; text: line.detail; color: theme.textDim; font.pixelSize: line.detailPx; wrapMode: Text.Wrap; Layout.fillWidth: true; Layout.leftMargin: 18 }
 ColumnLayout { id: under; Layout.fillWidth: true; Layout.leftMargin: 18; visible: children.length > 0; spacing: 4 }
 HoverHandler { id: hintHover; acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad }
 ToolTip { id: tip; objectName: "compactLineHint"; visible: hintHover.hovered && line.hint !== ""; text: line.folds || line.detail === "" || line.detailShown ? line.hint : line.hint + "\n\n" + line.detail; delay: 700; timeout: 10000
  contentItem: PlainText { text: tip.text; font: tip.font; color: tip.palette.toolTipText; wrapMode: Text.Wrap } }
 TapHandler { enabled: line.opens || (line.folds && (line.foldable || line.detail !== "")); onTapped: line.opens ? line.openRequested() : (line.expanded = !line.expanded) }
}
