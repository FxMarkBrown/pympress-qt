pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

// Previews and the overview use PageView alone; only live slides own input handlers.
PageView {
    id: frame
    property var media: null
    property bool canPlay: false
    property var ink: null
    property bool acceptInk: false
    viewport: ink && ready ? ink.view : Qt.rect(0, 0, 1, 1)
    property bool laser: false
    property real dotX: -1
    property real dotY: -1

    // Only presenter views opt into interaction. Coordinates are relative to
    // the actual paper, excluding letterboxing around the image.
    property bool interactive: false
    signal linkTapped(var link)
    readonly property var links: interactive && valid ? renderer.linkRegions(page, notes) : []
    function linkAt(position: point): var {
        if (!ready || !interactive || !links.length) return null
        const x = viewport.x + position.x / image.width * viewport.width
        const y = viewport.y + position.y / image.height * viewport.height
        if (media && media.clips.some(r => x >= r.left && y >= r.top && x < r.left + r.width && y < r.top + r.height))
            return null
        return links.find(r => x >= r.left && y >= r.top && x < r.left + r.width && y < r.top + r.height) || null
    }
    HoverHandler {
        parent: image
        enabled: frame.interactive && frame.ready && frame.links.length > 0
        cursorShape: frame.linkAt(point.position) ? Qt.PointingHandCursor : Qt.ArrowCursor
    }
    TapHandler {
        parent: image
        enabled: frame.interactive && frame.ready && frame.links.length > 0
        onTapped: eventPoint => {
            const link = frame.linkAt(eventPoint.position)
            if (link) frame.linkTapped(link)
        }
    }

    Item {
        id: image
        parent: frame.surface
        anchors.fill: parent
        Repeater {
            model: frame.ready && frame.media ? frame.media.clips : []
            delegate: Item {
                id: clip
                required property int index
                required property var modelData
                readonly property bool selected: frame.media.index === index
                x: (modelData.left - frame.viewport.x) * image.width * frame.zoom
                y: (modelData.top - frame.viewport.y) * image.height * frame.zoom
                width: modelData.width * image.width * frame.zoom
                height: modelData.height * image.height * frame.zoom
                Rectangle {
                    anchors.fill: parent
                    color: clip.modelData.animation ? "transparent" : "black"; visible: video.active
                    Loader {
                        id: video
                        anchors.fill: parent
                        active: clip.selected && frame.media.video
                        source: "VideoLayer.qml"
                        onLoaded: frame.media.attach(item, frame.Window.window)
                    }
                }
                Tool {
                    id: play
                    objectName: "playClip" + clip.index
                    anchors.fill: parent
                    visible: frame.interactive && frame.canPlay
                    hint: clip.selected && frame.media.playing ? qsTr("Pause") : clip.modelData.audio
                          ? qsTr("Play audio") : clip.modelData.animation ? qsTr("Play animation") : qsTr("Play video")
                    ToolTip.visible: false
                    onClicked: frame.media.select(clip.index)
                    HoverHandler {
                        cursorShape: Qt.PointingHandCursor
                        onPointChanged: if (hovered) recentHover.restart()
                    }
                    Timer { id: recentHover; interval: 1000 }
                    background: Item {}
                    contentItem: Item {
                        Rectangle {
                            anchors.centerIn: parent
                            visible: !clip.selected || !frame.media.playing || play.visualFocus
                                     || (play.hovered && recentHover.running)
                            width: Math.min(36, play.width, play.height); height: width; radius: width / 2
                            color: play.hovered ? "#ed303030" : "#ce202020"
                            border.color: play.visualFocus ? Fluent.accent : Fluent.stroke
                            Text {
                                anchors.centerIn: parent
                                color: Fluent.ink; font.family: Fluent.icons
                                font.pixelSize: Math.max(1, Math.min(16, parent.width * 0.6))
                                text: clip.selected && frame.media.playing ? "\ue769" : "\ue768"
                            }
                        }
                    }
                }
            }
        }
        Item {
            anchors.fill: parent
            visible: frame.ready && !!frame.ink
            Component.onCompleted: if (frame.ink) frame.ink.attach(this)
        }
        HoverHandler { enabled: brush.enabled; cursorShape: Qt.CrossCursor }
        PointHandler {
            id: brush
            target: null
            property point start
            property point end
            property bool box: false
            enabled: frame.acceptInk && frame.ready && !!frame.ink && (frame.ink.active || frame.ink.selecting)
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            onActiveChanged: {
                if (!frame.ink) return
                if (active) {
                    start = end = point.position
                    box = frame.ink.selecting
                    if (box) return
                    const tip = point.device.pointerType
                    const pen = tip === PointerDevice.Pen || tip === PointerDevice.Eraser
                    const erase = tip === PointerDevice.Eraser || !!(point.pressedButtons & Qt.RightButton)
                                  || !!(point.modifiers & Qt.ControlModifier)
                    frame.ink.begin(start.x / image.width, start.y / image.height, erase,
                                    point.pressure, pen ? image.width / image.height : 0)
                } else if (box) {
                    box = false
                    if (enabled && frame.ink.selecting && Math.max(Math.abs(end.x - start.x), Math.abs(end.y - start.y)) >= 6)
                        frame.ink.zoomBox(start.x / image.width, start.y / image.height, end.x / image.width, end.y / image.height)
                } else {
                    if (enabled) frame.ink.extend(point.position.x / image.width, point.position.y / image.height, 0)
                    frame.ink.finish()
                }
            }
            onPointChanged: {
                if (!active || !enabled) return
                const p = point.position
                if (box) end = Qt.point(Math.max(0, Math.min(image.width, p.x)), Math.max(0, Math.min(image.height, p.y)))
                else frame.ink.extend(p.x / image.width, p.y / image.height, point.pressure)
            }
        }
        Rectangle {
            visible: brush.active && brush.box && brush.enabled && frame.ink.selecting
            x: Math.min(brush.start.x, brush.end.x); y: Math.min(brush.start.y, brush.end.y)
            width: Math.abs(brush.end.x - brush.start.x); height: Math.abs(brush.end.y - brush.start.y)
            color: "#33409aff"; border.color: "#409aff"; border.width: 2
        }
        Rectangle {
            visible: frame.ready && frame.laser && frame.dotX >= 0 && frame.dotY >= 0
            x: frame.dotX * image.width - width / 2
            y: frame.dotY * image.height - height / 2
            z: 2
            width: Math.max(10, image.width * 0.014)
            height: width
            radius: width/2
            color: "#ff3035"
            border.color: "white"
            border.width: 1.5
        }
    }
}
