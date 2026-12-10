import QtQuick
import QtQuick.Controls

// A modal window in the middle of the station: never larger than the main window minus a margin.
// A click outside it or Esc closes it, and that click does nothing else (owner 2.1.14); what was typed and not yet
// saved is saved first (saveEdits). Not while an irreversible step runs or a «Точно…?» question waits (`busy`, by
// default the content's own `closeBlocked`): then only its explicit buttons, and Esc breaks nothing off.
Popup {
    id: popup
    property int maxWidth: 760
    property int maxHeight: 640
    property color fill: theme.glass
    property color edge: theme.lineStrong
    readonly property var content: contentItem && contentItem.item !== undefined ? contentItem.item : contentItem
    property bool busy: content !== null && content !== undefined && content.closeBlocked === true
    modal: true
    // Focused when open: Esc reaches it (an unfocused popup never sees the key).
    focus: true
    closePolicy: busy ? Popup.NoAutoClose : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
    anchors.centerIn: Overlay.overlay
    width: Math.min(maxWidth, w.width - 40)
    height: Math.min(maxHeight, w.height - 48)
    // Closing by a click outside or Esc (owner 2.1.14): every part of the window that holds typed but not yet saved text
    // saves it first, like the fields that save themselves. A part says so with `function saveBeforeClose()`, returning
    // false when it could not save (the window then stays open and that part shows why). Passwords are only cleared.
    function saveEdits(item) {
        if (!item)
            return true;
        var ok = true;
        if (typeof item.saveBeforeClose === "function")
            ok = item.saveBeforeClose() !== false;
        var kids = item.children || [];
        for (var i = 0; i < kids.length; i++)
            ok = saveEdits(kids[i]) && ok;
        return ok;
    }
    // Something typed could not be saved: the window stays (its part says why).
    onAboutToHide: if (!saveEdits(contentItem)) Qt.callLater(popup.open)
    background: Rectangle {
        color: fill
        border.color: edge
        radius: 14
    }
}
