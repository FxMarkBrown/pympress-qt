pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

Row {
    id: bar
    required property var media
    required property bool blanked
    required property string shortcut
    spacing: Fluent.spacing
    function time(ms: real): string {
        const seconds = Math.floor(ms / 1000)
        return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0")
    }
    Tool {
        objectName: "mediaToggle"
        symbol: bar.media.playing ? "\ue769" : "\ue768"
        hint: (bar.media.playing ? qsTr("Pause media") : qsTr("Resume playback")) + bar.shortcut
        enabled: bar.media.ready && !bar.blanked
        onClicked: bar.media.toggle()
    }
    Text {
        id: elapsed
        anchors.verticalCenter: parent.verticalCenter
        font.family: Fluent.numerals; font.pixelSize: 13; font.features: ({"tnum": 1})
        color: Fluent.secondary
        text: !bar.media.ready ? qsTr("Loading…") : bar.time(seek.pressed ? seek.value : bar.media.position)
              + (bar.width >= 360 ? "  /  " + bar.time(bar.media.duration) : "")
    }
    Slider {
        id: seek
        objectName: "mediaSeek"
        Accessible.name: qsTr("Media position")
        anchors.verticalCenter: parent.verticalCenter
        width: bar.width - elapsed.width - 2 * Fluent.toolSize - 3 * bar.spacing
               - (mute.visible ? mute.width + bar.spacing : 0)
        enabled: bar.media.seekable && bar.media.duration > 0 && !bar.blanked
        from: 0; to: Math.max(1, bar.media.duration)
        Binding on value {
            when: !seek.pressed
            value: bar.media.position
            restoreMode: Binding.RestoreNone
        }
        implicitHeight: Fluent.toolSize
        horizontalPadding: 8
        background: Rectangle {
            x: seek.leftPadding; width: seek.availableWidth
            anchors.verticalCenter: parent.verticalCenter
            height: 3; radius: 1.5; color: Fluent.stroke
            Rectangle {
                width: parent.width * seek.visualPosition; height: parent.height
                color: Fluent.accent; radius: parent.radius
            }
        }
        handle: Rectangle {
            x: seek.leftPadding + seek.availableWidth * seek.visualPosition - width / 2
            anchors.verticalCenter: parent.verticalCenter
            implicitWidth: seek.pressed || seek.hovered ? 14 : 10
            implicitHeight: implicitWidth; radius: width / 2
            color: seek.visualFocus ? Fluent.ink : Fluent.accent
        }
        onPressedChanged: if (!pressed && enabled) bar.media.seek(value)
        onMoved: if (!pressed) bar.media.seek(value)
    }
    Tool {
        id: mute
        objectName: "mediaMute"
        visible: !bar.media.clips[bar.media.index]?.animation
        symbol: bar.media.muted ? "\ue74f" : "\ue767"
        hint: bar.media.muted ? qsTr("Unmute") : qsTr("Mute")
        selected: bar.media.muted
        onClicked: bar.media.muted = !bar.media.muted
    }
    Tool {
        objectName: "mediaStop"
        symbol: "\ue71a"; hint: qsTr("Stop playback   Esc")
        onClicked: bar.media.stop()
    }
}
