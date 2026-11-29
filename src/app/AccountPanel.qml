import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Accounts of this station: which is active, switching (restarts the station with that
// account's cameras and settings), adding one, and the active account's details.
Item {
 id: root
 Theme { id: theme }
 signal closeRequested()
 signal addRequested()
 property string message: ""
 property string switchTo: ""

 Flickable {
  id: scroll
  anchors.fill: parent
  contentHeight: body.implicitHeight
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  ScrollBar.vertical: ScrollBar { policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
 ColumnLayout {
  id: body
  width: scroll.width - 14
  spacing: 12
  RowLayout {
   Layout.fillWidth: true
   Text { text: "АКАУНТИ"; color: theme.text; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
   Button { objectName: "accountAdd"; text: "＋  Додати акаунт"; Layout.preferredHeight: theme.target; onClicked: root.addRequested() }
   Button { text: "Закрити"; flat: true; onClicked: root.closeRequested() }
  }
  Repeater {
   model: account.accounts
   delegate: Rectangle {
    required property var modelData
    Layout.fillWidth: true
    implicitHeight: 54
    radius: 10
    color: modelData.active ? theme.surface2 : "transparent"
    border.color: modelData.active ? theme.accent : theme.line
    RowLayout {
     anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 10
     spacing: 10
     Text { text: modelData.active ? "●" : "○"; color: modelData.active ? theme.accent : theme.textDim; font.pixelSize: 14 }
     ColumnLayout {
      spacing: 0; Layout.fillWidth: true
      Text { text: modelData.callsign; color: theme.text; font.pixelSize: 15; font.bold: true }
      Text { text: modelData.modeLabel + (modelData.email ? " · " + modelData.email : ""); color: theme.textDim; font.pixelSize: 12 }
     }
     Text { visible: modelData.active; text: "активний"; color: theme.accent; font.pixelSize: 12; font.bold: true }
     Button { objectName: "accountSwitch"; visible: !modelData.active; text: "Перейти"; Layout.preferredHeight: 36; onClicked: root.switchTo = modelData.id }
    }
   }
  }
  Text {
   visible: account.accounts.length === 0
   text: "Акаунта ще немає. Створіть його — ваші камери й налаштування перейдуть у нього."
   color: theme.textDim; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
  }
  Rectangle {
   visible: root.switchTo !== ""
   Layout.fillWidth: true
   implicitHeight: confirmRow.implicitHeight + 20
   radius: 10; color: theme.warnTint; border.color: theme.warn
   RowLayout {
    id: confirmRow
    anchors.fill: parent; anchors.margins: 10
    Text { text: "Станція перезапуститься з камерами й налаштуваннями іншого акаунта."; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Button { text: "Скасувати"; flat: true; onClicked: root.switchTo = "" }
    Button { objectName: "accountSwitchConfirm"; text: "Перейти"; onClicked: account.switchTo(root.switchTo) }
   }
  }
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line; visible: account.accounts.length > 0 }
  GridLayout {
   visible: account.accounts.length > 0
   columns: 2; columnSpacing: 12; rowSpacing: 10
   Layout.fillWidth: true
   Text { text: "Позивний"; color: theme.text; font.pixelSize: 14 }
   TextField { id: callsignField; objectName: "accountCallsign"; text: account.callsign; maximumLength: 40; Layout.fillWidth: true }
   Text { text: "Пошта для відновлення"; color: theme.text; font.pixelSize: 14 }
   TextField { id: emailField; objectName: "accountEmail"; text: account.email; placeholderText: "name@example.com"; maximumLength: 120; Layout.fillWidth: true }
   Text { text: "Назва станції"; color: theme.text; font.pixelSize: 14 }
   TextField { id: stationField; objectName: "accountStation"; text: account.stationName; placeholderText: "Наприклад, Станція 1"; maximumLength: 40; Layout.fillWidth: true }
  }
  RowLayout {
   visible: account.accounts.length > 0
   Layout.fillWidth: true
   Text { text: root.message; color: root.message === "Збережено." ? theme.ok : theme.bad; font.pixelSize: 13; Layout.fillWidth: true }
   Button {
    objectName: "accountSave"
    text: "Зберегти"
    Layout.preferredHeight: theme.target
    onClicked: root.message = account.save(callsignField.text, emailField.text, stationField.text) ? "Збережено." : "Перевірте позивний і пошту."
   }
  }
  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.line }
  // The group server of this account: the owner's controls, or the member's state.
  ColumnLayout {
   objectName: "accountGroup"
   Layout.fillWidth: true
   spacing: 8
   Text { text: groupServer.role === "" ? "Сервер групи" : "Група «" + groupServer.serverName + "»"; color: theme.text; font.pixelSize: 16; font.bold: true }
   Text {
    visible: groupServer.role === ""
    text: "Цей акаунт локальний. Щоб працювати з групою, додайте акаунт: «Створити свій сервер» або «Доєднатися до сервера»."
    color: theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
   }
   RowLayout {
    visible: groupServer.role !== ""
    Text { text: groupServer.message; color: groupServer.status === "failed" || groupServer.status === "declined" ? theme.bad : theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    Button { visible: groupServer.role === "member" && (groupServer.status === "failed" || groupServer.status === "declined"); text: "Спробувати ще"; onClicked: groupServer.retryJoin() }
    Button { visible: groupServer.role === "owner" && groupServer.status === "failed"; text: "Спробувати ще"; onClicked: groupServer.retryCreate() }
   }
   RowLayout {
    visible: groupServer.role === "owner" && groupServer.inviteCode !== ""
    Layout.fillWidth: true
    InviteCodeRow { Layout.fillWidth: true }
    Button { objectName: "inviteNew"; text: "Новий код"; flat: true; onClicked: groupServer.newInviteCode()
     ToolTip.visible: hovered; ToolTip.text: "Старий код перестане діяти" }
   }
   Text { visible: groupServer.requests.length > 0; text: "Запити на приєднання"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.requests
    delegate: RowLayout {
     required property var modelData
     Layout.fillWidth: true
     Text { text: modelData.callsign + (modelData.email ? " · " + modelData.email : "") + (modelData.stationName ? " · " + modelData.stationName : ""); color: theme.text; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
     Button { objectName: "requestDecline"; text: "Відхилити"; flat: true; onClicked: groupServer.decline(modelData.requestId) }
     Button { objectName: "requestApprove"; text: "Погодити"; onClicked: groupServer.approve(modelData.requestId) }
    }
   }
   Text { visible: groupServer.members.length > 0; text: "Пілоти групи (" + groupServer.members.length + ")"; color: theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 4 }
   Repeater {
    model: groupServer.members
    delegate: RowLayout {
     required property var modelData
     Layout.fillWidth: true
     Text { text: modelData.callsign + (modelData.role === "owner" ? " · власник" : "") + (modelData.stationName ? " · " + modelData.stationName : ""); color: theme.textDim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideRight }
     Button { visible: modelData.role !== "owner"; text: "Відключити"; flat: true; onClicked: groupServer.removeMember(modelData.nodeId)
      ToolTip.visible: hovered; ToolTip.text: "Станція пілота одразу втратить доступ до мережі групи" }
    }
   }
  }
  Item { Layout.fillHeight: true }
 }
 }
}
