pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

Item {
    id: bar
    required property var session
    readonly property var brush: session.ink
    readonly property var controls: tools.item
    readonly property bool busy: controls?.busy ?? false
    readonly property bool zoomed: brush.view.width < 1
    property int pen: 5
    property int marker: 1
    readonly property int preset: brush.pen
    onPresetChanged: {
        if (preset >= 5) pen = preset
        else if (preset > 0) marker = preset
    }
    function dismiss() { controls?.dismiss() }
    function swatchColor(number: int): color {
        const c = brush.palette[number]
        return number ? Qt.rgba(c.r, c.g, c.b, 1) : "transparent"
    }
    function hint(action: string): string {
        const keys = session.shortcuts[action]
        return keys.length ? "   " + keys[0] : ""
    }
    Loader {
        id: tools
        active: false
        visible: bar.brush.active && !bar.brush.selecting
        onVisibleChanged: {
            if (visible) active = true
            else bar.dismiss()
        }
        anchors.verticalCenter: parent.verticalCenter
        sourceComponent: Row {
            readonly property bool busy: settings.visible
            function dismiss() { settings.close() }
            spacing: bar.width > 380 ? 6 : 2
            Tool {
                objectName: "penButton"
                symbol: "\ue70f"; selected: bar.preset >= 5
                hint: qsTr("Pen") + bar.hint("highlight-use-pen::" + bar.pen)
                onClicked: bar.brush.choose(bar.pen)
            }
            Tool {
                objectName: "markerButton"
                symbol: "\ue7e6"; selected: bar.preset > 0 && bar.preset < 5
                hint: qsTr("Highlighter") + bar.hint("highlight-use-pen::" + bar.marker)
                onClicked: bar.brush.choose(bar.marker)
            }
            Tool {
                objectName: "eraserButton"
                symbol: "\ue75c"; selected: bar.preset === 0
                hint: qsTr("Eraser") + bar.hint("highlight-use-pen::eraser") + "    " + qsTr("Hold Ctrl to erase")
                onClicked: bar.brush.choose(0)
            }
            Tool {
                id: picker
                objectName: "inkSettingsButton"
                hint: qsTr("Color and width"); width: 52
                onClicked: settings.open()
                contentItem: Row {
                    spacing: 6; leftPadding: 8
                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 18; height: width; radius: width / 2
                        color: bar.swatchColor(bar.preset); border.color: Fluent.secondary
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        font.family: Fluent.icons; font.pixelSize: 11; color: Fluent.secondary
                        text: "\ue70d"
                    }
                }
            }
            Item {
                width: bar.width > 380 ? 14 : 8; height: Fluent.toolSize
                Rectangle { anchors.centerIn: parent; width: 1; height: 18; color: Fluent.line }
            }
            Tool {
                objectName: "undoInkButton"
                symbol: "\ue7a7"; hint: qsTr("Undo ink") + bar.hint("undo-comment")
                enabled: bar.brush.canUndo; onClicked: bar.brush.step(false)
            }
            Tool {
                objectName: "redoInkButton"
                symbol: "\ue7a6"; hint: qsTr("Redo ink") + bar.hint("redo-comment")
                enabled: bar.brush.canRedo; onClicked: bar.brush.step(true)
            }
            Tool {
                objectName: "clearInkButton"
                symbol: "\ue74d"; hint: qsTr("Clear ink on this slide") + bar.hint("highlight-clear")
                enabled: bar.brush.marked; onClicked: bar.brush.clear()
            }
            Popup {
                id: settings
                objectName: "inkSettings"
                parent: bar
                x: Math.round(picker.x + (picker.width - width) / 2); y: bar.height
                padding: 16; focus: true; modal: true; dim: false
                background: Rectangle { color: Fluent.surface; border.color: Fluent.line; radius: Fluent.dialogRadius }
                contentItem: Column {
                    spacing: 8
                    component Swatches: Row {
                        id: colors
                        required property int first
                        spacing: 6
                        Repeater {
                            model: colors.first === 1 ? 4 : 5
                            delegate: Tool {
                                id: swatch
                                required property int index
                                readonly property int number: colors.first + index
                                objectName: "inkPreset" + number
                                hint: (number < 5 ? qsTr("Highlighter") : qsTr("Pen")) + bar.hint("highlight-use-pen::" + number)
                                selected: bar.preset === number
                                onClicked: { bar.brush.choose(number); settings.close() }
                                contentItem: Item {
                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: 20; height: width; radius: width / 2
                                        color: bar.swatchColor(swatch.number); border.color: Fluent.stroke
                                    }
                                }
                            }
                        }
                    }
                    Text { color: Fluent.secondary; text: qsTr("Pen") }
                    Swatches { first: 5 }
                    Text { color: Fluent.secondary; text: qsTr("Highlighter") }
                    Swatches { first: 1 }
                    Rectangle { width: parent.width; height: 1; color: Fluent.line }
                    Row {
                        width: parent.width
                        Text { color: Fluent.secondary; text: bar.preset ? qsTr("Stroke width") : qsTr("Eraser size") }
                        Text {
                            width: parent.width - x; horizontalAlignment: Text.AlignRight
                            color: Fluent.ink; text: bar.brush.thickness
                        }
                    }
                    Slider {
                        objectName: "inkWidth"
                        width: parent.width; from: 1; to: 100; stepSize: 1
                        Accessible.name: bar.preset ? qsTr("Stroke width") : qsTr("Eraser size")
                        value: bar.brush.thickness
                        onMoved: bar.brush.thickness = value
                    }
                }
            }
        }
    }
    Text {
        visible: bar.brush.selecting
        anchors.verticalCenter: parent.verticalCenter
        color: Fluent.secondary; text: qsTr("Drag to zoom    ·    Esc to cancel")
    }
    Tool {
        objectName: "zoomButton"
        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
        symbol: bar.brush.selecting ? "\ue711" : bar.zoomed ? "\ue71f" : "\ue8a3"
        hint: bar.brush.selecting ? qsTr("Cancel selection   Esc") : bar.zoomed ? qsTr("Fit slide") + bar.hint("unzoom")
                                                                  : qsTr("Zoom in") + bar.hint("zoom")
        selected: bar.zoomed && !bar.brush.selecting
        onClicked: bar.session.trigger(bar.zoomed && !bar.brush.selecting ? "unzoom" : "zoom")
    }
}
