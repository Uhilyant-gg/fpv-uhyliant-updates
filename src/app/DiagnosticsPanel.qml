import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
Item {
 Theme { id: theme }
 id: root
 signal closeRequested()
 // Inside «Сервіс» the hub has the one «Закрити».
 property bool inHub: false
 property var snap: diagnosticsRuntime.snapshot
 property var health: snap.networkHealth || ({})
 function show(v){return v===undefined||v===null||v===""?"невідомо":v}
 function networkWord(v){var m={"ready":"готова","degraded":"працює нестабільно","error":"помилка з’єднання","stale":"дані застаріли","unavailable":"немає даних"};return m[v]||"невідомо"}
 function healthText(v){var m={"ready":"Готово","attention":"Потребує уваги","problem":"Проблема","unknown":"Невідомо"};return m[v]||"Невідомо"}
 ColumnLayout{anchors.fill:parent;spacing:8
  Text{text:"Діагностика";color:theme.text;font.pixelSize:theme.title;font.bold:true}
  Text{text:"Зведений фактичний стан для пошуку проблем. Невідомі значення не вгадуються.";color:theme.textDim;wrapMode:Text.Wrap;Layout.fillWidth:true}
  Rectangle{Layout.fillWidth:true;height:128;radius:10;color:theme.surface2;border.color:health.state==="problem"?theme.bad:health.state==="attention"?theme.warn:theme.line
   ColumnLayout{anchors.fill:parent;anchors.margins:12
    Text{text:"Мережа · "+healthText(health.state);color:theme.text;font.bold:true}
    Text{text:show(health.problem);color:theme.textDim;wrapMode:Text.Wrap;Layout.fillWidth:true}
    RowLayout{visible:health.remediation!==null&&health.remediation!==undefined;Layout.fillWidth:true
     Text{text:health.remediation?"Рекомендована дія: "+health.remediation.title:"";color:theme.ok;Layout.fillWidth:true}
     Button{text:"Виправити";enabled:health.remediation!==null&&health.remediation!==undefined;onClicked:diagnosticsRuntime.applyRemediation(health.remediation.action);HoverHint{text:"Виконати лише запропоновану безпечну дію та повторно оцінити стан."}}
    }
   }
  }
  Rectangle{Layout.fillWidth:true;Layout.fillHeight:true;radius:10;color:theme.surface2;border.color:theme.line
   ColumnLayout{anchors.fill:parent;anchors.margins:12;spacing:6
    Text{text:"Телеметрія: "+(snap.protocols.available?"є дані"+(snap.protocols.active?" ("+snap.protocols.active+")":""):"даних немає");color:theme.text}
    Text{text:"Мережа: "+networkWord(snap.network.network&&snap.network.network.state);color:theme.textDim}
    Text{text:"Оновлення програми: "+show(snap.updater.status);color:theme.textDim;wrapMode:Text.Wrap;Layout.fillWidth:true}
    Text{text:"Останнє виправлення: "+(snap.lastRemediation&&snap.lastRemediation.action?(snap.lastRemediation.title||"безпечна дія станції")+" · "+(snap.lastRemediation.ok?"виконано":"не виконано"):"немає");color:theme.textDim}
    Item{Layout.fillHeight:true}
   }
  }
  RowLayout{Layout.fillWidth:true
   Button{text:"Експортувати діагностику";onClicked:exportPath.text=diagnosticsRuntime.export();HoverHint{text:"Зберегти очищений від секретів діагностичний пакет."}}
   Text{id:exportPath;Layout.fillWidth:true;color:theme.ok;elide:Text.ElideMiddle}
   Button{visible:!root.inHub;text:"Закрити";onClicked:closeRequested();HoverHint{text:"Закрити діагностику."}}
  }
 }
}
