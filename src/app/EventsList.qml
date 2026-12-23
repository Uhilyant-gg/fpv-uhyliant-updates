import QtQuick
import QtQuick.Layouts

// What happened, newest first (approved design 2026-12-15): «12:31  обрив 46 с · відео не надходило».
// rows: [{time, text, level, obj}]; at most `limit` rows, then «і ще N раніше».
ColumnLayout {
    id: events
    property var rows: []
    property int limit: 8
    property string rowName: ""
    property string moreName: ""
    property int timeLength: 5      // «12:31»; 8 = with seconds
    Theme { id: theme }
    spacing: 8
    Layout.fillWidth: true
    Repeater {
        model: Math.min(events.limit, events.rows.length)
        RowLayout {
            required property int index
            readonly property var row: events.rows[index]
            objectName: row.obj || events.rowName
            Layout.fillWidth: true
            spacing: 6
            PlainText { text: String(row.time || "").slice(0, events.timeLength); color: theme.winText; font.family: theme.font; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.minimumWidth: 36; Layout.alignment: Qt.AlignTop }
            PlainText {
                text: row.text || ""
                color: row.level === "bad" || row.level === "warn" ? theme.winTextOf(row.level) : theme.winText2
                font.family: theme.font; font.pixelSize: 13
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
        }
    }
    PlainText {
        objectName: events.moreName
        visible: events.rows.length > events.limit
        text: "і ще " + (events.rows.length - events.limit) + " раніше"
        color: theme.winText2; font.family: theme.font; font.pixelSize: 13
    }
}
