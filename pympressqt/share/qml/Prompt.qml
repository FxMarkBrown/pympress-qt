import QtQuick
import QtQuick.Controls.Basic

Dialog {
    id: prompt
    required property string actionText
    property bool canAccept: true
    property string extraText: ""
    signal extra()
    readonly property real buttonWidth: !actionText ? availableWidth : extraText ? (availableWidth - 16) / 3
                                                                                  : (availableWidth - 8) / 2
    anchors.centerIn: parent
    modal: true
    focus: true
    padding: 24
    topPadding: 12
    Overlay.modal: Rectangle { color: "#70000000" }
    background: Rectangle {
        radius: Fluent.dialogRadius
        color: Fluent.surface
        border.color: Fluent.line
    }
    header: Label {
        text: prompt.title
        font.pixelSize: 20
        font.weight: Font.DemiBold
        color: Fluent.ink
        padding: prompt.padding; bottomPadding: 0
    }
    footer: Item {
        implicitHeight: Fluent.toolSize + 36
        Rectangle {
            anchors.fill: parent; anchors.margins: 1
            bottomLeftRadius: Fluent.dialogRadius - 1; bottomRightRadius: Fluent.dialogRadius - 1
            color: Fluent.bar
        }
        Row {
            anchors.centerIn: parent
            spacing: 8
            Tool {
                objectName: prompt.objectName + "Accept"
                width: prompt.buttonWidth
                text: prompt.actionText; hint: text; highlighted: true
                visible: !!prompt.actionText
                enabled: prompt.canAccept
                onClicked: prompt.accept()
            }
            Tool {
                objectName: prompt.objectName + "Extra"
                width: prompt.buttonWidth; visible: !!prompt.extraText
                text: prompt.extraText; hint: text; outlined: true
                onClicked: prompt.extra()
            }
            Tool {
                id: cancel
                objectName: prompt.objectName + "Cancel"
                width: prompt.buttonWidth
                text: prompt.actionText ? qsTr("Cancel") : qsTr("Close"); hint: text; outlined: true
                onClicked: prompt.reject()
            }
        }
    }
    function focusCancel() { cancel.forceActiveFocus(Qt.TabFocusReason) }
}
