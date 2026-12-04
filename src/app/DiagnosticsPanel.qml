import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
// «Налаштування станції» → «Діагностика» (owner, 2.0.45 tests: say what it is for, keep it compact):
// one line per part of the station with a coloured dot, the safe fix when there is one, and the file
// for the developer.
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 // Inside the station settings the hub has the one «Закрити».
 property bool inHub: false
 property var snap: diagnosticsRuntime.snapshot
 property var health: snap.networkHealth || ({})
 function show(v){return v===undefined||v===null||v===""?"невідомо":v}
 function networkWord(v){var m={"ready":"готова","degraded":"працює нестабільно","error":"помилка з’єднання","stale":"дані застаріли","unavailable":"немає даних"};return m[v]||"невідомо"}
 function healthText(v){var m={"ready":"усе добре","attention":"потребує уваги","problem":"проблема","unknown":"невідомо"};return m[v]||"невідомо"}
 function dot(level){return level==="ok"?theme.ok:level==="warn"?theme.warn:level==="bad"?theme.bad:theme.textFaint}
 readonly property var rows: [
  {title:"Мережа: ",value:healthText(health.state)+(health.problem?" · "+health.problem:""),level:health.state==="ready"?"ok":health.state==="problem"?"bad":health.state==="attention"?"warn":""},
  {title:"Зв’язок: ",value:networkWord(snap.network&&snap.network.network&&snap.network.network.state),level:snap.network&&snap.network.network&&snap.network.network.state==="ready"?"ok":""},
  {title:"Телеметрія: ",value:snap.protocols&&snap.protocols.available?"є дані"+(snap.protocols.active?" ("+snap.protocols.active+")":""):"даних немає",level:snap.protocols&&snap.protocols.available?"ok":""},
  {title:"Оновлення програми: ",value:show(snap.updater&&snap.updater.status),level:""},
  {title:"Останнє виправлення: ",value:snap.lastRemediation&&snap.lastRemediation.action?(snap.lastRemediation.title||"безпечна дія станції")+" · "+(snap.lastRemediation.ok?"виконано":"не виконано"):"немає",level:""}
 ]
 ColumnLayout{anchors.fill:parent;spacing:10
  Text{text:"Діагностика";color:theme.text;font.pixelSize:theme.title;font.bold:true}
  Text{
   objectName:"diagnosticsWhy"
   text:"Для чого: коли щось не працює, тут видно, що бачить станція. Якщо не зрозуміло, у чому справа, натисніть «Експортувати діагностику» і надішліть файл розробнику: у ньому немає паролів і ключів."
   color:theme.textDim;font.pixelSize:13;wrapMode:Text.Wrap;Layout.fillWidth:true
  }
  Rectangle{Layout.fillWidth:true;implicitHeight:list.implicitHeight+20;radius:10;color:theme.surface2;border.color:theme.line
   ColumnLayout{id:list;anchors.left:parent.left;anchors.right:parent.right;anchors.top:parent.top;anchors.margins:10;spacing:6
    Repeater{model:root.rows
     delegate:RowLayout{required property var modelData;Layout.fillWidth:true;spacing:8
      Rectangle{Layout.preferredWidth:8;Layout.preferredHeight:8;radius:4;color:root.dot(modelData.level)}
      Text{text:modelData.title;color:theme.text;font.pixelSize:13;Layout.preferredWidth:170}
      Text{text:modelData.value;color:theme.textDim;font.pixelSize:13;wrapMode:Text.Wrap;Layout.fillWidth:true}
     }
    }
    RowLayout{visible:health.remediation!==null&&health.remediation!==undefined;Layout.fillWidth:true;Layout.topMargin:4
     Text{text:health.remediation?"Станція може виправити: "+health.remediation.title:"";color:theme.ok;font.pixelSize:13;wrapMode:Text.Wrap;Layout.fillWidth:true}
     Button{text:"Виправити";enabled:health.remediation!==null&&health.remediation!==undefined;onClicked:diagnosticsRuntime.applyRemediation(health.remediation.action);HoverHint{delay:400;text:"Виконати лише запропоновану безпечну дію та повторно оцінити стан."}}
    }
   }
  }
  RowLayout{Layout.fillWidth:true
   Button{text:"Експортувати діагностику";onClicked:exportPath.text=diagnosticsRuntime.export();HoverHint{delay:400;text:"Зберегти файл для розробника (без паролів і ключів)."}}
   Text{id:exportPath;Layout.fillWidth:true;color:theme.ok;elide:Text.ElideMiddle}
   Button{visible:!root.inHub;text:"Закрити";onClicked:closeRequested();HoverHint{text:"Закрити діагностику."}}
  }
  Item{Layout.fillHeight:true}
 }
}
