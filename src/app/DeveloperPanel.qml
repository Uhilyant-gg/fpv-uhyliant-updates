import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Панель розробника» (owner 2026-12-21; only the developer account sees it, licences.py): licences to an e-mail and
// back, every account's balance and history, the «безкоштовно» (tester) status, prices and packs — all kept in the
// cloud, changed here without a release.
Item {
 id: root
 objectName: "developerPanel"
 Theme { id: theme }
 signal closeRequested()
 readonly property bool known: typeof licences !== "undefined" && licences !== null
 readonly property var accounts: known ? licences.adminAccounts : []
 readonly property var history: known ? licences.adminHistory : []
 readonly property string chosen: known ? licences.adminEmail : ""
 property var packRows: []
 function loadPacks() {
  var rows = []
  var packs = known ? licences.packs : []
  for (var i = 0; i < packs.length; i++)
   rows.push({licences: packs[i].licences, price: packs[i].price === null || packs[i].price === undefined ? "" : String(packs[i].price)})
  packRows = rows
 }
 Component.onCompleted: loadPacks()
 Connections { target: root.known ? licences : null; function onChanged() { if (!pricesEdited) root.loadPacks() } }
 property bool pricesEdited: false
 function amount() { return Math.max(1, parseInt(countField.text) || 0) }
 function kindText(entry) {
  var k = entry.kind
  if (k === "grant") return "видано " + entry.n
  if (k === "take") return "забрано " + entry.n
  if (k === "buy") return "куплено " + entry.n
  if (k === "free-on") return "безкоштовно: так"
  if (k === "free-off") return "безкоштовно: ні"
  if (k === "spend") return (entry.n > 0 ? "прошито нову камеру (−1)" : "прошито нову камеру (без ліцензії)") + (entry.label ? " «" + entry.label + "»" : "")
  return k
 }
 function when(at) { var d = new Date(at * 1000); return Qt.formatDateTime(d, "dd.MM.yyyy HH:mm") }

 ColumnLayout {
  anchors.fill: parent
  anchors.margins: 4  // and the popup's own 12
  spacing: 12

  RowLayout {
   Layout.fillWidth: true
   PlainText { text: "Панель розробника"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   CloseButton { onClicked: root.closeRequested() }
  }

  // Grant / take back / tester by e-mail (an e-mail with no account yet keeps them till it signs up).
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   TextField { id: emailField; objectName: "developerEmail"; placeholderText: "Пошта користувача"; text: root.chosen; Layout.fillWidth: true }
   TextField {
    id: countField; objectName: "developerCount"; text: "1"; inputMethodHints: Qt.ImhDigitsOnly; Layout.preferredWidth: 70
    validator: IntValidator { bottom: 1; top: 1000 }
   }
   PrimaryButton { objectName: "developerGrant"; big: false; text: "Видати"; enabled: emailField.text.indexOf("@") > 0 && !licences.adminBusy; onClicked: licences.adminGrant(emailField.text.trim(), root.amount()) }
   Button { objectName: "developerTake"; text: "Забрати"; enabled: emailField.text.indexOf("@") > 0 && !licences.adminBusy; Layout.preferredHeight: theme.target; onClicked: licences.adminTake(emailField.text.trim(), root.amount()) }
  }
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   Button { objectName: "developerFreeOn"; text: "Безкоштовно (тестувальник)"; enabled: emailField.text.indexOf("@") > 0 && !licences.adminBusy; onClicked: licences.adminFree(emailField.text.trim(), true) }
   Button { objectName: "developerFreeOff"; text: "Звичайний акаунт"; flat: true; enabled: emailField.text.indexOf("@") > 0 && !licences.adminBusy; onClicked: licences.adminFree(emailField.text.trim(), false) }
   Item { Layout.fillWidth: true }
   PlainText { objectName: "developerMessage"; text: root.known ? (licences.adminBusy ? "Зачекайте…" : licences.adminMessage) : ""; color: theme.textDim; font.pixelSize: 13 }
  }

  // Every account with licences: click one for its history.
  PlainText { text: "Акаунти"; color: theme.text; font.pixelSize: 15; font.bold: true }
  Rectangle {
   Layout.fillWidth: true
   Layout.preferredHeight: Math.min(170, Math.max(40, accountList.contentHeight + 8))
   color: theme.surface2; radius: 8; border.color: theme.line
   ListView {
    id: accountList
    objectName: "developerAccounts"
    anchors.fill: parent; anchors.margins: 4
    clip: true
    model: root.accounts
    delegate: Rectangle {
     required property var modelData
     width: accountList.width; height: 30; radius: 6
     color: modelData.email === root.chosen ? theme.busyTint : (rowMouse.containsMouse ? theme.hover : "transparent")
     RowLayout {
      anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 8
      PlainText { text: modelData.email; color: theme.text; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true }
      PlainText { text: modelData.free ? "безкоштовно" : ""; color: theme.ok; font.pixelSize: 12 }
      PlainText { text: "залишок " + modelData.balance; color: theme.text; font.pixelSize: 13; font.bold: true; Layout.preferredWidth: 95 }
      PlainText { text: "витрачено " + modelData.spent; color: theme.textDim; font.pixelSize: 12; Layout.preferredWidth: 95 }
      PlainText { text: "камер " + modelData.devices; color: theme.textDim; font.pixelSize: 12; Layout.preferredWidth: 65 }
     }
     MouseArea { id: rowMouse; anchors.fill: parent; hoverEnabled: true; onClicked: licences.adminShow(modelData.email) }
    }
    PlainText { anchors.centerIn: parent; visible: accountList.count === 0; text: "Ще нікому не видано."; color: theme.textFaint; font.pixelSize: 13 }
   }
  }

  PlainText { text: root.chosen === "" ? "Історія (оберіть акаунт)" : "Історія: " + root.chosen; color: theme.text; font.pixelSize: 15; font.bold: true }
  Rectangle {
   Layout.fillWidth: true
   Layout.fillHeight: true
   Layout.minimumHeight: 80
   color: theme.surface2; radius: 8; border.color: theme.line
   ListView {
    id: historyList
    objectName: "developerHistory"
    anchors.fill: parent; anchors.margins: 6
    clip: true
    model: root.history
    delegate: RowLayout {
     required property var modelData
     width: historyList.width
     PlainText { text: root.when(modelData.at); color: theme.textDim; font.pixelSize: 12; Layout.preferredWidth: 120 }
     PlainText { text: root.kindText(modelData); color: theme.text; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true }
     PlainText { text: "залишок " + modelData.balance; color: theme.textDim; font.pixelSize: 12 }
    }
   }
  }

  // Prices and packs: kept in the cloud, so changed without a release. An empty price = not set yet.
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   PlainText { text: "Пакети й ціни"; color: theme.text; font.pixelSize: 15; font.bold: true }
   TextField { id: currencyField; text: root.known ? licences.currency : "UAH"; maximumLength: 3; Layout.preferredWidth: 60; onTextEdited: root.pricesEdited = true }
   Item { Layout.fillWidth: true }
   PlainText { text: root.known ? licences.paymentText : ""; color: theme.textFaint; font.pixelSize: 12 }
  }
  Flow {
   Layout.fillWidth: true
   spacing: 8
   Repeater {
    model: root.packRows
    delegate: RowLayout {
     required property var modelData
     required property int index
     spacing: 4
     TextField {
      text: String(modelData.licences); Layout.preferredWidth: 52
      onTextEdited: { root.packRows[index].licences = parseInt(text) || 0; root.pricesEdited = true }
      validator: IntValidator { bottom: 1; top: 1000 }
     }
     PlainText { text: "шт ="; color: theme.textDim; font.pixelSize: 13 }
     TextField { text: modelData.price; placeholderText: "ціна"; Layout.preferredWidth: 80; onTextEdited: { root.packRows[index].price = text; root.pricesEdited = true } }
    }
   }
   Button { text: "+ пакет"; flat: true; onClicked: { var r = root.packRows.slice(); r.push({licences: 1, price: ""}); root.packRows = r; root.pricesEdited = true } }
   PrimaryButton {
    objectName: "developerSavePrices"
    big: false
    text: "Зберегти ціни"
    enabled: root.pricesEdited && !licences.adminBusy
    onClicked: {
     var packs = []
     for (var i = 0; i < root.packRows.length; i++)
      packs.push({licences: root.packRows[i].licences, price: root.packRows[i].price === "" ? null : Number(root.packRows[i].price)})
     licences.adminPrices(currencyField.text.toUpperCase(), packs)
     root.pricesEdited = false
    }
   }
  }
 }
}
