import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Додавання камери» (owner, 2026-12-05, option «А»): one window from «found» to «on the home screen».
// The steps run by themselves (camera_add); one question before the camera is wiped; on a failure a short reason
// and ONE action. When the network flash cannot work, the adapter / programmer steps open right here.
Item {
 id: root
 objectName: "cameraAddDialog"
 Theme { id: theme }
 readonly property bool known: typeof cameraAdd !== "undefined" && cameraAdd !== null
 readonly property string phase: known ? cameraAdd.phase : ""
 readonly property bool adapter: phase === "adapter"

 function icon(state) { return ({ok: "✓", skip: "—", work: "●", ask: "?", fail: "✗", wait: "○"})[state] || "○" }
 function tone(state) { return state === "ok" ? theme.ok : (state === "fail" ? theme.bad : (state === "work" || state === "ask" ? theme.accent : (state === "skip" ? theme.textDim : theme.textFaint))) }

 ColumnLayout {
  anchors.fill: parent
  spacing: 14

  RowLayout {
   Layout.fillWidth: true
   ColumnLayout {
    spacing: 2
    Text { text: "Додавання камери"; color: theme.text; font.pixelSize: theme.title; font.bold: true }
    Text { text: root.known ? cameraAdd.name + (cameraAdd.host ? " · " + cameraAdd.host : "") : ""; color: theme.textDim; font.pixelSize: 13 }
   }
   Item { Layout.fillWidth: true }
   Button {
    objectName: "cameraAddClose"
    flat: true
    text: root.phase === "done" ? "Готово" : "Закрити"
    onClicked: cameraAdd.close()
    HoverHint { text: root.phase === "flash" || root.phase === "reboot" || root.phase === "prepare" || root.phase === "video" ? "Сховати вікно. Станція продовжить сама; на головному екрані буде «Готую камеру…»." : "Закрити вікно." }
   }
  }

  // The steps, each with its state.
  Rectangle {
   visible: !root.adapter
   Layout.fillWidth: true
   implicitHeight: stepsColumn.implicitHeight + 24
   radius: theme.radius; color: theme.surface2; border.color: theme.line
   Column {
    id: stepsColumn
    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 14
    spacing: 10
    Repeater {
     model: root.known ? cameraAdd.steps : []
     delegate: Row {
      objectName: "cameraAddStep"
      required property var modelData
      spacing: 12
      Text { width: 22; horizontalAlignment: Text.AlignHCenter; text: root.icon(modelData.state); color: root.tone(modelData.state); font.pixelSize: 17; font.bold: true }
      Text {
       width: stepsColumn.width - 34
       wrapMode: Text.WordWrap
       text: modelData.title + (modelData.state === "skip" ? " — не потрібна, камеру прошила ваша станція" : "")
       color: modelData.state === "wait" ? theme.textFaint : theme.text
       font.pixelSize: 15; font.bold: modelData.state === "work" || modelData.state === "ask" || modelData.state === "fail"
      }
     }
    }
   }
  }

  // What happens now (or why it stopped).
  Text {
   objectName: "cameraAddText"
   visible: !root.adapter && text !== ""
   Layout.fillWidth: true
   text: root.known ? cameraAdd.text : ""
   color: root.phase === "failed" ? theme.bad : (root.phase === "done" ? theme.ok : theme.text)
   font.pixelSize: 15; font.bold: root.phase === "failed" || root.phase === "done"
   wrapMode: Text.WordWrap
  }
  BusyIndicator { visible: ["check", "flash", "reboot", "prepare", "video"].indexOf(root.phase) >= 0; running: visible; Layout.preferredHeight: 34; Layout.preferredWidth: 34 }

  // The one question, before the camera is wiped.
  Rectangle {
   objectName: "cameraAddQuestion"
   visible: root.phase === "confirm"
   Layout.fillWidth: true
   implicitHeight: questionColumn.implicitHeight + 28
   radius: theme.radius; color: theme.warnTint; border.color: theme.warn
   ColumnLayout {
    id: questionColumn
    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.margins: 14
    spacing: 12
    Text { Layout.fillWidth: true; text: root.known ? cameraAdd.question : ""; color: theme.text; font.pixelSize: 16; font.bold: true; wrapMode: Text.WordWrap }
    RowLayout {
     spacing: 12
     PrimaryButton { objectName: "cameraAddConfirm"; big: false; text: "Так, прошити"; onClicked: cameraAdd.confirm() }
     Button { text: "Скасувати"; flat: true; onClicked: cameraAdd.close() }
    }
   }
  }

  // The ONE action of a failure.
  PrimaryButton {
   objectName: "cameraAddAction"
   visible: root.phase === "failed" && root.known && cameraAdd.actionText !== ""
   big: false
   text: root.known ? cameraAdd.actionText : ""
   onClicked: cameraAdd.act()
  }

  // No network flash possible: the adapter / programmer steps, here in the same window.
  Loader {
   visible: root.adapter
   active: root.adapter
   Layout.fillWidth: true
   Layout.fillHeight: true
   sourceComponent: Component {
    CameraFlashPanel {
     onCloseRequested: cameraAdd.close()
    }
   }
  }
  Item { Layout.fillHeight: !root.adapter }
 }
}
