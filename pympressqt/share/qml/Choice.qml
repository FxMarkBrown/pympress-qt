pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

ComboBox {
    id: choice
    implicitWidth: 292; implicitHeight: Fluent.toolSize
    leftPadding: 12; rightPadding: 36
    background: Rectangle {
        color: choice.hovered ? "#454545" : "#393939"
        radius: Fluent.radius; border.color: choice.visualFocus ? Fluent.accent : Fluent.line
    }
    contentItem: Label {
        text: choice.displayText; textFormat: Text.PlainText
        elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter
    }
    delegate: ItemDelegate {
        id: option
        required property int index
        width: choice.width - 2; height: Fluent.toolSize
        highlighted: index === choice.highlightedIndex
        contentItem: Label {
            text: choice.textAt(option.index); textFormat: Text.PlainText
            color: option.index === choice.currentIndex ? Fluent.accent : Fluent.ink
            verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
        }
        background: Rectangle { color: option.highlighted ? Fluent.hover : Fluent.surface }
    }
    indicator: Label {
        x: choice.width - 26; y: (choice.height - height) / 2
        font.family: Fluent.icons; font.pixelSize: 12; text: "\ue70d"
    }
}
