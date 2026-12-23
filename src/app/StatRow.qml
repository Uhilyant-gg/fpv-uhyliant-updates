import QtQuick

// The key numbers of a side window in ONE low row (owner 2026-12-15: «дуже великі плитки значень»): a small label and the
// value side by side, coloured by level, e.g. «Затримка 42 мс · Втрати 0,0 % · Обриви 1». Wraps to a second row only when
// the window is narrow. items: [{obj, valueObj, label, value, unit, level}]; level is ok/warn/bad/off or ready/attention/
// problem/unknown. Used by «Зв’язок», «Starlink» and «Обладнання».
Flow {
    id: row
    property var items: []
    property int chipHeight: 32
    spacing: 6
    Theme { id: theme }
    function tone(level) {
        return level === "bad" || level === "problem" ? theme.bad : (level === "warn" || level === "attention" ? theme.warn
            : (level === "ok" || level === "ready" ? theme.ok : theme.textDim))
    }
    function tint(level) {
        return level === "bad" || level === "problem" ? theme.badTint : (level === "warn" || level === "attention" ? theme.warnTint
            : (level === "ok" || level === "ready" ? theme.okTint : theme.unknownTint))
    }
    Repeater {
        model: row.items
        Rectangle {
            required property var modelData
            objectName: modelData.obj || ""
            readonly property string valueText: modelData.value
            readonly property string level: modelData.level || ""
            height: row.chipHeight
            width: Math.min(row.width, chipRow.implicitWidth + 18)
            radius: 8
            color: row.tint(level)
            border.color: level === "" || level === "off" || level === "unknown" ? theme.line : row.tone(level)
            Row {
                id: chipRow
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left; anchors.leftMargin: 9
                spacing: 6
                PlainText { id: labelText; objectName: "tileTitle"; text: modelData.label; color: theme.textDim; font.pixelSize: 14 }
                PlainText {
                    id: valueLabel
                    objectName: modelData.valueObj || "tileValue"
                    text: modelData.value
                    elide: Text.ElideRight
                    width: Math.min(implicitWidth, Math.max(30, row.width - 18 - 6 - labelText.width - (modelData.unit ? 50 : 0)))
                    color: parent.parent.level === "" ? theme.text : row.tone(parent.parent.level)
                    font.pixelSize: 17; font.bold: true; font.features: { "tnum": 1 }
                }
                PlainText { visible: !!modelData.unit; text: modelData.unit || ""; color: theme.textDim; font.pixelSize: 13 }
            }
        }
    }
}
