import QtQuick
import QtQuick.Controls

Item {
 id:root
 property string text:""
 property Item target:parent
 property int delay:5000
 // The tip under the item instead of above it (a heading above stays readable).
 property bool below:false
 // A long hint wraps: in one line it was wider than half the screen (bench 2.1.45, the camera 2 tile, the capture).
 property int widest:380
 anchors.fill:target
 z:1000
 HoverHandler{id:hover;acceptedDevices:PointerDevice.Mouse|PointerDevice.TouchPad}
 // A press closes the tip (passive: the click still reaches the item). A click that changes the layout under a
 // still mouse never told the hover «left» and the tip stayed (owner, OSD settings 2026-12-09).
 PointHandler{acceptedButtons:Qt.AllButtons;onActiveChanged:if(active){showTimer.stop();tip.close()}}
 Timer{id:showTimer;interval:root.delay;repeat:false;onTriggered:tip.open()}
 onVisibleChanged:if(!visible){showTimer.stop();tip.close()}
 Connections{target:hover;function onHoveredChanged(){if(hover.hovered&&root.visible&&root.text!==""){showTimer.restart()}else{showTimer.stop();tip.close()}}}
 // Never forever: gone after 10 s even when a «left» was missed.
 // Not enabled: a hint only shows. Under the mouse it took the wheel and the window behind it stood (bench 2.1.53, F6).
 // Its text is there only under the mouse: 150 hidden hints measured theirs anew with every change of the page.
 ToolTip{id:tip;objectName:"hoverHintTip";enabled:false;text:hover.hovered||tip.visible?root.text:"";contentWidth:Math.min(Math.ceil(measure.implicitWidth),root.widest)
  contentItem:PlainText{text:tip.text;font:tip.font;color:tip.palette.toolTipText;wrapMode:Text.Wrap}
  PlainText{id:measure;visible:false;text:tip.text;font:tip.font}
  delay:0;timeout:10000;visible:false;y:root.below?root.height+4:-implicitHeight-3}
}
