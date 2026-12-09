import QtQuick
import QtQuick.Controls

Item {
 id:root
 property string text:""
 property Item target:parent
 property int delay:5000
 // The tip under the item instead of above it (a heading above stays readable).
 property bool below:false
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
 ToolTip{id:tip;text:root.text;delay:0;timeout:10000;visible:false;y:root.below?root.height+4:-implicitHeight-3}
}
