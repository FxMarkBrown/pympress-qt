import QtQuick
import QtQuick.Controls.Basic

CheckBox {
    id: tick
    leftPadding: 0
    indicator: Rectangle {
        width: 18; height: 18; radius: Fluent.radius; y: (tick.height - height) / 2
        color: tick.checked ? Fluent.accent : Fluent.bar
        border.color: tick.visualFocus ? Fluent.ink : tick.checked ? Fluent.accent : Fluent.stroke
        Text {
            anchors.centerIn: parent; font.family: Fluent.icons; font.pixelSize: 12
            text: "\ue73e"; visible: tick.checked; color: Fluent.accentInk
        }
    }
    contentItem: Label { text: tick.text; leftPadding: 28; color: Fluent.ink }
}
