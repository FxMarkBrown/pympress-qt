import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button
    required property string hint
    property string symbol: ""
    property int labelSize: Fluent.bodySize
    property bool highlighted: false
    property bool outlined: false
    property bool selected: false
    property bool dark: true
    readonly property color ink: highlighted && enabled ? Fluent.accentInk
                                 : dark ? Fluent.ink : Fluent.paperInk
    Accessible.name: hint
    implicitHeight: Fluent.toolSize
    implicitWidth: Math.max(Fluent.toolSize, label.implicitWidth + (text ? 24 : 0))
    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    opacity: enabled ? 1 : 0.38
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()
    background: Rectangle {
        radius: Fluent.radius
        color: button.highlighted && button.enabled ? Fluent.accent
               : button.outlined || button.selected ? (button.dark ? Fluent.hover : Fluent.lightHover)
               : "transparent"
        border.width: button.outlined && !button.highlighted ? 1 : 0
        border.color: Fluent.line
        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            color: button.down ? (button.highlighted || !button.dark ? Fluent.lightPressed : Fluent.pressed)
                   : button.hovered ? (button.highlighted || !button.dark ? Fluent.lightHover : Fluent.hover)
                   : "transparent"
        }
        Rectangle {
            visible: button.selected
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            width: 16; height: 3; radius: 1.5
            color: button.dark ? Fluent.accent : Fluent.paperInk
        }
        Rectangle {
            visible: button.visualFocus
            anchors.fill: parent; anchors.margins: -2
            color: "transparent"; radius: Fluent.radius + 2
            border.width: 2; border.color: button.dark ? Fluent.ink : Fluent.paperInk
        }
    }
    contentItem: Item {
        Row {
            id: label
            anchors.centerIn: parent
            spacing: 8
            opacity: button.down ? 0.70 : 1
            Text {
                visible: button.symbol.length > 0
                anchors.verticalCenter: parent.verticalCenter
                color: button.ink
                font.family: Fluent.icons
                font.pixelSize: 16
                text: button.symbol
            }
            Text {
                visible: button.text.length > 0
                anchors.verticalCenter: parent.verticalCenter
                color: button.ink
                font.family: Fluent.body
                font.pixelSize: button.labelSize
                text: button.text
            }
        }
    }
    ToolTip.visible: hovered && !down && enabled && hint !== text
    ToolTip.delay: 600
    ToolTip.text: hint
}
