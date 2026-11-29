import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
Item {
 Theme { id: theme }
 signal closeRequested();property var ready:hardwareE2ERuntime.readiness;property var captures:hardwareE2ERuntime.captures;property var evidenceReady:hardwareE2ERuntime.evidenceReadiness
 function mark(v){return v?"✓":"○"}
 ColumnLayout{anchors.fill:parent;spacing:8
  RowLayout{Layout.fillWidth:true;Text{text:"ПЕРЕВІРКА OPENIPC НА ОБЛАДНАННІ";color:theme.text;font.pixelSize:18;font.bold:true;Layout.fillWidth:true}Button{text:"Закрити";onClicked:closeRequested()}}
  Text{text:ready.ready?"Передумови підтверджені":"Потрібно підтвердити всі передумови";color:ready.ready?theme.ok:theme.warn;font.bold:true}
  Text{text:mark(ready.checks.deviceSelected)+" Вибрано пристрій";color:theme.textDim}
  Text{text:mark(ready.checks.openipcVerified)+" OpenIPC підтверджено";color:theme.textDim}
  Text{text:mark(ready.checks.hardwareIdentityObserved)+" Platform і sensor спостережені";color:theme.textDim}
  Text{text:mark(ready.checks.networkRouteObserved)+" Безпечний локальний маршрут спостережено";color:theme.textDim}
  Text{text:mark(ready.checks.deviceReachableObserved)+" Доступність пристрою спостережена";color:theme.textDim}
  Text{text:mark(ready.checks.firmwareArtifactVerified)+" Firmware artifact перевірений SHA-256";color:theme.textDim}
  Text{text:mark(ready.checks.executionPlanReady)+" План оновлення прив'язаний до цієї камери";color:theme.textDim}
  Text{text:mark(ready.checks.credentialsPresent)+" Дані доступу введені для цієї сесії";color:theme.textDim}
  Text{text:(ready.artifact&&ready.artifact.sha256)?("Artifact: "+ready.artifact.sha256.substring(0,12)+"… / "+(ready.artifact.build||"build невідомий")):"Artifact: не готовий";color:theme.textDim}
  CheckBox{text:"Підтверджую оновлення вибраної камери";checked:hardwareE2ERuntime.updateConfirmed;onToggled:hardwareE2ERuntime.confirmDeviceUpdate(checked);HoverHint{text:"Ця позначка дозволяє оновити вибрану камеру. Вона не змушує програму довіряти невідомому пристрою: якщо з'єднання не перевірено, оновлення зупиниться."}}
  Text{text:"E2E evidence";color:theme.text;font.bold:true}
  RowLayout{Layout.fillWidth:true;Button{text:"Зберегти preflight";enabled:evidenceReady.preflight;onClicked:hardwareE2ERuntime.capture("preflight")}Text{Layout.fillWidth:true;text:captures.preflight||"доступно після готового preflight";color:captures.preflight?theme.ok:theme.textDim;elide:Text.ElideMiddle}}
  RowLayout{Layout.fillWidth:true;Button{text:"Зберегти post-update";enabled:evidenceReady.postUpdate;onClicked:hardwareE2ERuntime.capture("post-update")}Text{Layout.fillWidth:true;text:captures["post-update"]||(evidenceReady.postUpdate?"готово до збереження":"доступно лише після verified update");color:captures["post-update"]?theme.ok:theme.textDim;elide:Text.ElideMiddle}}
  RowLayout{Layout.fillWidth:true;Button{text:"Зберегти failure";enabled:evidenceReady.failure;onClicked:hardwareE2ERuntime.capture("failure")}Text{Layout.fillWidth:true;text:captures.failure||(evidenceReady.failure?"готово до збереження":"доступно після blocked/error outcome");color:captures.failure?theme.warn:theme.textDim;elide:Text.ElideMiddle}}
  Text{text:evidenceReady.state?"Lifecycle state: "+evidenceReady.state:"Lifecycle state: ще не розпочато";color:theme.textDim}
  Text{text:evidenceReady.observedFirmware?"Observed firmware: "+evidenceReady.observedFirmware:"Observed firmware: ще не підтверджено";color:evidenceReady.postUpdate?theme.ok:theme.textDim}
  Item{Layout.fillHeight:true}
  Text{text:"Цей екран лише фіксує evidence. Destructive update залишається в окремому контрольованому workflow.";color:theme.warn;wrapMode:Text.Wrap;Layout.fillWidth:true}
 }
}
