import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
Item {
 Theme { id: theme }
 signal closeRequested();property var ready:hardwareE2ERuntime.readiness;property var captures:hardwareE2ERuntime.captures;property var evidenceReady:hardwareE2ERuntime.evidenceReadiness
 function mark(v){return v?"✓":"○"}
 ScrollView{id:e2eScroll;anchors.fill:parent;contentWidth:availableWidth;ScrollBar.horizontal.policy:ScrollBar.AlwaysOff
 ColumnLayout{width:e2eScroll.availableWidth-theme.scrollGutter;spacing:8
  RowLayout{Layout.fillWidth:true;Text{text:"ПЕРЕВІРКА КАМЕРИ НА ОБЛАДНАННІ";color:theme.text;font.pixelSize:18;font.bold:true;Layout.fillWidth:true}Button{text:"Закрити";onClicked:closeRequested()}}
  Text{text:ready.ready?"Передумови підтверджені":"Потрібно підтвердити всі передумови";color:ready.ready?theme.ok:theme.warn;font.bold:true}
  Text{text:mark(ready.checks.deviceSelected)+" Вибрано пристрій";color:theme.textDim}
  Text{text:mark(ready.checks.openipcVerified)+" OpenIPC підтверджено";color:theme.textDim}
  Text{text:mark(ready.checks.hardwareIdentityObserved)+" Чип і сенсор камери прочитано";color:theme.textDim}
  Text{text:mark(ready.checks.networkRouteObserved)+" Камеру видно в локальній мережі";color:theme.textDim}
  Text{text:mark(ready.checks.deviceReachableObserved)+" Камера відповідає";color:theme.textDim}
  Text{text:mark(ready.checks.firmwareArtifactVerified)+" Прошивку завантажено й перевірено (SHA-256)";color:theme.textDim}
  Text{text:mark(ready.checks.executionPlanReady)+" План оновлення прив'язаний до цієї камери";color:theme.textDim}
  Text{text:mark(ready.checks.credentialsPresent)+" Дані доступу введені для цієї сесії";color:theme.textDim}
  Text{text:(ready.artifact&&ready.artifact.sha256)?("Прошивка: "+ready.artifact.sha256.substring(0,12)+"… / "+(ready.artifact.build||"збірка невідома")):"Прошивка: не готова";color:theme.textDim}
  CheckBox{text:"Підтверджую оновлення вибраної камери";checked:hardwareE2ERuntime.updateConfirmed;onToggled:hardwareE2ERuntime.confirmDeviceUpdate(checked);HoverHint{text:"Ця позначка дозволяє оновити вибрану камеру. Вона не змушує програму довіряти невідомому пристрою: якщо з'єднання не перевірено, оновлення зупиниться."}}
  Text{text:"Звіти перевірки";color:theme.text;font.bold:true}
  RowLayout{Layout.fillWidth:true;Button{text:"Зберегти звіт до оновлення";enabled:evidenceReady.preflight;onClicked:hardwareE2ERuntime.capture("preflight")}Text{Layout.fillWidth:true;text:captures.preflight||"буде доступно, коли все вище позначено";color:captures.preflight?theme.ok:theme.textDim;elide:Text.ElideMiddle}}
  RowLayout{Layout.fillWidth:true;Button{text:"Зберегти звіт після оновлення";enabled:evidenceReady.postUpdate;onClicked:hardwareE2ERuntime.capture("post-update")}Text{Layout.fillWidth:true;text:captures["post-update"]||(evidenceReady.postUpdate?"готово до збереження":"буде доступно після перевіреного оновлення");color:captures["post-update"]?theme.ok:theme.textDim;elide:Text.ElideMiddle}}
  RowLayout{Layout.fillWidth:true;Button{text:"Зберегти звіт про збій";enabled:evidenceReady.failure;onClicked:hardwareE2ERuntime.capture("failure")}Text{Layout.fillWidth:true;text:captures.failure||(evidenceReady.failure?"готово до збереження":"буде доступно, якщо оновлення зупиниться");color:captures.failure?theme.warn:theme.textDim;elide:Text.ElideMiddle}}
  Text{text:evidenceReady.state?"Стан: "+evidenceReady.state:"Стан: ще не розпочато";color:theme.textDim}
  Text{text:evidenceReady.observedFirmware?"Прошивка на камері: "+evidenceReady.observedFirmware:"Прошивка на камері: ще не прочитано";color:evidenceReady.postUpdate?theme.ok:theme.textDim}
  Text{text:"Цей екран лише зберігає звіти. Саме оновлення камери робиться в «Прошивка камери».";color:theme.warn;wrapMode:Text.Wrap;Layout.fillWidth:true}
 }
 }
}
