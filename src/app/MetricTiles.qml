import QtQuick
import QtQuick.Layouts

// The key numbers of a window (approved design 2026-12-15): a grid of 3 (or 4) small grey tiles, each a label, the
// value and its unit, e.g. «Затримка / 42 мс». items: [{obj, valueObj, label, value, unit, trend, alert, level, hint}]
// - trend: "↑" / "↓" next to the unit; alert: true paints the unit and the arrow red (the mockup's «79 °C ↑»);
// - level: bad paints the value red (the mockup keeps every other value white).
// «—» for a value the station does not know.
Item {
    id: grid
    property var items: []
    property int cols: 3
    readonly property int columnSpacing: 5
    // Equal columns (the mockup's minmax(0, 1fr)): every tile exactly a share of the width, whatever its text.
    readonly property real tileWidth: Math.max(0, (width - (cols - 1) * columnSpacing) / cols)
    Theme { id: theme }
    Layout.fillWidth: true
    implicitHeight: tilesGrid.implicitHeight
    Grid {
      id: tilesGrid
      width: grid.width
      columns: grid.cols
      columnSpacing: grid.columnSpacing
      rowSpacing: 5
      Repeater {
        model: grid.items
        Rectangle {
            id: tile
            required property var modelData
            objectName: modelData.obj || ""
            readonly property string valueText: String(modelData.value === undefined || modelData.value === null || modelData.value === "" ? "—" : modelData.value)
            readonly property string label: modelData.label || ""
            readonly property string level: modelData.level || ""
            width: grid.tileWidth
            implicitHeight: tileCol.implicitHeight + 14
            radius: 8
            color: theme.winTile
            Column {
                id: tileCol
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                anchors.leftMargin: 7; anchors.rightMargin: 7; anchors.topMargin: 5
                spacing: 1
                PlainText {
                    objectName: "tileTitle"
                    width: parent.width
                    text: tile.label
                    color: theme.winText2
                    font.family: theme.font; font.pixelSize: 13
                    elide: Text.ElideRight
                }
                Row {
                    width: parent.width
                    spacing: 3
                    PlainText {
                        id: valueLabel
                        objectName: tile.modelData.valueObj || "tileValue"
                        text: tile.valueText
                        color: tile.level === "bad" || tile.level === "problem" ? theme.winBadText : theme.winText
                        font.family: theme.font; font.pixelSize: 17; font.weight: Font.DemiBold
                        elide: Text.ElideRight
                        width: Math.min(implicitWidth, parent.width - (unitLabel.visible ? unitLabel.implicitWidth + 3 : 0))
                    }
                    PlainText {
                        id: unitLabel
                        visible: text !== ""
                        anchors.baseline: valueLabel.baseline
                        text: (tile.modelData.unit || "") + (tile.modelData.trend ? (tile.modelData.unit ? " " : "") + tile.modelData.trend : "")
                        color: tile.modelData.alert ? theme.winBadText : theme.winText2
                        font.family: theme.font; font.pixelSize: 13
                        elide: Text.ElideRight
                        width: Math.min(implicitWidth, Math.max(0, parent.width - valueLabel.implicitWidth - 3))
                    }
                }
            }
            HoverHint { text: tile.modelData.hint || "" }
        }
    }
}
}
