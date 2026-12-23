import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A section of the station menu: tabs on the left, the selected page on the right.
// Pages are loaded only while their tab is open, so closing the hub releases them.
Item {
 Theme { id: theme }
 id: root
 objectName: "tabbedHub"
 signal closeRequested()
 signal pageLoaded(string key, var item)
 property string title: ""
 property string icon: "settings"
 // Tab icons by key when a tab brings none (the tab list in the popup stays plain data).
 readonly property var tabIcons: ({controller: "device-gamepad-2", osd: "layout-grid", streams: "video", recording: "movie", broadcast: "broadcast", station: "device-floppy"})
 property string subtitle: ""   // one line under the title: what this section is for
 property var tabs: []          // [{key, label, detail}]
 property var pages: ({})       // key -> Component
 // The tab chosen last time in this window (owner, 2026-12-08: the station remembers everything), else the first.
 readonly property var prefs: typeof uiPreferences !== "undefined" && uiPreferences ? uiPreferences : null
 // Chosen once and again only when the tab goes: a binding on the saved tab would loop back through rememberTab.
 property string currentKey: ""
 function hasTab(key) { for (var i = 0; i < tabs.length; i++) if (tabs[i].key === key) return true; return false }
 function savedOrFirst() {
  var saved = prefs && prefs.ui.hubTabs ? prefs.ui.hubTabs[title] : undefined
  return hasTab(saved) ? saved : (tabs.length ? tabs[0].key : "")
 }
 Component.onCompleted: if (!hasTab(currentKey)) currentKey = savedOrFirst()
 onTabsChanged: if (!hasTab(currentKey)) currentKey = savedOrFirst()
 onCurrentKeyChanged: if (prefs && title !== "" && currentKey !== "") prefs.rememberTab(title, currentKey)
 // A busy page keeps the window open: also against a click outside and Esc (CenterPopup.busy).
 readonly property bool closeBlocked: page.item !== null && page.item.closeBlocked === true

 function requestClose() {
  if (page.item && typeof page.item.closePanel === "function") page.item.closePanel()
  else root.closeRequested()
 }
 function select(key) {
  for (var i = 0; i < tabs.length; i++) {
   if (tabs[i].key === key) { currentKey = key; return true }
  }
  return false
 }

 ColumnLayout {
  anchors.fill: parent
  spacing: 10

  // The window's top line (approved design): icon · title · what this section is for · ×.
  WindowHeader {
   icon: root.icon
   title: root.title
   subtitle: root.subtitle
   closeName: "hubClose"
   onCloseRequested: if (!root.closeBlocked) root.requestClose()
  }

  RowLayout {
   Layout.fillWidth: true
   Layout.fillHeight: true
   spacing: 14

   ColumnLayout {
    Layout.preferredWidth: 210
    Layout.maximumWidth: 210
    Layout.fillHeight: true
    spacing: 4
    Repeater {
     model: root.tabs
     delegate: Button {
      id: tab
      required property var modelData
      objectName: "hubTab-" + modelData.key
      Layout.fillWidth: true
      implicitHeight: tabLines.implicitHeight + 14
      checkable: true
      checked: root.currentKey === modelData.key
      onClicked: root.currentKey = modelData.key
      background: Rectangle {
       radius: 8
       color: tab.checked ? theme.winAccentBg : (tab.hovered ? theme.winTile : "transparent")
       border.width: 1
       border.color: tab.checked ? theme.winAccentBorder : "transparent"
      }
      contentItem: RowLayout {
       spacing: 8
       Icon { readonly property string glyph: tab.modelData.icon || root.tabIcons[tab.modelData.key] || ""; visible: glyph !== ""; name: glyph; size: 18; color: tab.checked ? theme.winAccentText : theme.winText2 }
       ColumnLayout {
        id: tabLines
        spacing: 1
        Layout.fillWidth: true
        PlainText { text: tab.modelData.label; color: tab.checked ? theme.winAccentText : theme.winText; font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold; Layout.fillWidth: true; elide: Text.ElideRight }
        PlainText { visible: text !== ""; text: tab.modelData.detail || ""; color: theme.winText2; font.family: theme.font; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideMiddle }
       }
      }
     }
    }
    Item { Layout.fillHeight: true }
   }

   Rectangle { Layout.preferredWidth: 1; Layout.fillHeight: true; color: theme.winBorder }

   Loader {
    id: page
    objectName: "hubPage"
    Layout.fillWidth: true
    Layout.fillHeight: true
    sourceComponent: root.pages[root.currentKey] || null
    onLoaded: { if (item && item.inHub !== undefined) item.inHub = true; root.pageLoaded(root.currentKey, item) }
   }
   Connections {
    target: page.item
    ignoreUnknownSignals: true
    function onCloseRequested() { root.closeRequested() }
   }
  }
 }
}
