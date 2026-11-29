import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ScrollView {
 Theme { id: theme }
 id:root;property var t:mavlinkRuntime.telemetry;property var l:t.link||({});clip:true
 function healthUa(value){if(value===undefined||value===null||value==="")return "недоступно";var states={"ok":"справно","connected":"підключено","disconnected":"відключено","stale":"застаріло","unknown":"невідомо","unavailable":"недоступно","error":"помилка"};return states[value]||value}
 ColumnLayout {width:root.availableWidth;spacing:8
  Label{text:"ІДЕНТИФІКАЦІЯ";font.bold:true;color:theme.textDim}
  GridLayout{columns:4;Layout.fillWidth:true
   Label{text:"Система / компонент";color:theme.textDim} Label{text:(t.systemId??"--")+" / "+(t.componentId??"--");color:theme.text}
   Label{text:"Літальний апарат";color:theme.textDim} Label{text:t.vehicleType||"--";color:theme.text}
   Label{text:"Автопілот";color:theme.textDim} Label{text:t.autopilotType||"--";color:theme.text}
   Label{text:"Стан системи";color:theme.textDim} Label{text:t.systemStatus||"--";color:theme.text}
   Label{text:"Поле MAVLink";color:theme.textDim} Label{text:t.mavlinkVersion===undefined?"--":String(t.mavlinkVersion);color:theme.text}
   Label{text:"Польотне ПЗ";color:theme.textDim} Label{text:t.flightSoftwareVersion||"не передається";color:theme.text}
   Label{text:"Виробник / продукт";color:theme.textDim} Label{text:(t.vendorId??"--")+" / "+(t.productId??"--");color:theme.text}
   Label{text:"UID";color:theme.textDim} Label{text:t.vehicleUid||"не передається";color:theme.text;elide:Text.ElideMiddle;Layout.fillWidth:true}
  }
  Rectangle{Layout.fillWidth:true;height:1;color:theme.line}
  Label{text:"ДІАГНОСТИКА КАНАЛУ";font.bold:true;color:theme.textDim}
  GridLayout{columns:4;Layout.fillWidth:true
   Label{text:"Стан";color:theme.textDim} Label{text:healthUa(t.health);color:t.connected===true?theme.ok:(t.connected===false?theme.bad:theme.textDim)}
   Label{text:"Частота повідомлень";color:theme.textDim} Label{text:l.messageRate===undefined?"--":Number(l.messageRate).toFixed(1)+" повід./с";color:theme.text}
   Label{text:"Останній пакет";color:theme.textDim} Label{text:l.lastPacketAge===undefined||l.lastPacketAge===null?"--":Number(l.lastPacketAge).toFixed(2)+" с";color:theme.text}
   Label{text:"Отримано";color:theme.textDim} Label{text:l.messagesReceived??"--";color:theme.text}
   Label{text:"Оцінка втрат";color:theme.textDim} Label{text:(l.packetsLost??"--")+(l.packetLossPercent===undefined?"":" ("+Number(l.packetLossPercent).toFixed(2)+"%)");color:(l.packetLossPercent||0)>5?theme.bad:theme.text}
   Label{text:"Некоректні дані";color:theme.textDim} Label{text:l.badData??"--";color:(l.badData||0)>0?theme.warn:theme.text}
   Label{text:"Помилки зв’язку";color:theme.textDim} Label{text:t.communicationErrors??"--";color:theme.text}
   Label{text:"Джерело RSSI";color:theme.textDim} Label{text:t.rssiSource||"--";color:theme.text}
   Label{text:"Локальний / віддалений RSSI";color:theme.textDim} Label{text:(t.rssi??"--")+" / "+(l.remoteRssi??"--");color:theme.text}
   Label{text:"Локальний / віддалений шум";color:theme.textDim} Label{text:(l.localNoise??"--")+" / "+(l.remoteNoise??"--");color:theme.text}
   Label{text:"Помилки RX / виправлені";color:theme.textDim} Label{text:(l.rxErrors??"--")+" / "+(l.fixedErrors??"--");color:theme.text}
   Label{text:"Буфер TX";color:theme.textDim} Label{text:l.txBuffer===undefined||l.txBuffer===null?"--":l.txBuffer+"%";color:theme.text}
   Label{text:"Завантаження контролера";color:theme.textDim} Label{text:t.controllerLoad===undefined||t.controllerLoad===null?"--":Number(t.controllerLoad).toFixed(1)+"%";color:theme.text}
  }
  Label{text:"Втрати оцінюються за розривами послідовності MAVLink. У маршрутизованих або резервованих мережах це лише діагностична оцінка.";color:theme.textDim;wrapMode:Text.WordWrap;Layout.fillWidth:true}
 }
}
