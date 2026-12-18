pragma ComponentBehavior: Bound
import QtQuick

Item {
    id: frame
    required property var renderer
    required property int page
    property int priority: 1
    property var predict: null
    property bool enabledForDisplay: true
    property bool notes: false
    signal refresh()
    readonly property size paper: enabledForDisplay && page >= 0 && page < renderer.pageCount
                                  ? renderer.pagePointSize(page, notes) : Qt.size(0, 0)
    readonly property bool valid: paper.width > 0 && paper.height > 0
    readonly property real ratio: paper.height > 0 ? paper.width / paper.height : 16/9
    // In the same live output only, keep the previous page until the target is ready.
    property int presented: -1
    readonly property bool showing: valid && pageImage.item !== null && (pageImage.item as Image).status === Image.Ready
    property bool refreshing: false
    property real presentedRatio: 16/9
    readonly property bool ready: showing && !refreshing && presented === page
    readonly property bool holding: priority === 0 && showing && !ready && presented >= 0
    readonly property real displayRatio: holding ? presentedRatio : ratio
    readonly property bool failed: valid && (renderError || (pageImage.item !== null && (pageImage.item as Image).status === Image.Error))
    property alias surface: image
    property rect viewport: Qt.rect(0, 0, 1, 1)
    readonly property real zoom: 1 / viewport.width
    property bool renderError: false

    Item {
        id: image
        clip: frame.zoom > 1
        anchors.centerIn: parent
        width: Math.min(frame.width, frame.height * frame.displayRatio)
        height: width / frame.displayRatio
        // Both workers can leave unpainted areas transparent.
        Rectangle { anchors.fill: parent; z: -1; color: "white"; visible: frame.showing }
        Loader {
            id: pageImage
            active: frame.valid && width > 0 && height > 0
            width: image.width; height: image.height
            transformOrigin: Item.TopLeft
            scale: frame.zoom
            x: -frame.viewport.x * width * scale
            y: -frame.viewport.y * height * scale
            onActiveChanged: if (!active) { frame.presented = -1; frame.refreshing = false; frame.renderError = false }
            sourceComponent: Image {
                id: bitmap
                readonly property var service: frame.renderer
                property int view: 0
                readonly property int target: frame.page
                readonly property real dpi: Screen.devicePixelRatio
                cache: false
                asynchronous: false
                fillMode: Image.PreserveAspectFit
                function request() {
                    if (!view || !frame.valid) return
                    frame.renderError = false
                    service.request(view, target, Math.round(frame.width * dpi),
                                    Math.round(frame.height * dpi), frame.priority, frame.notes, frame.zoom,
                                    frame.predict ? frame.predict() : -1)
                }
                Component.onCompleted: { view = service.subscribe(); request() }
                Component.onDestruction: { if (view && service) service.release(view) }
                onTargetChanged: {
                    if (!view) return
                    settle.stop()
                    request()
                    // Cache hits are delivered synchronously. Do not unbind a texture
                    // just to replace it with another already available image.
                    if (frame.priority !== 0 && frame.presented !== target) source = ""
                }
                onDpiChanged: if (view) settle.restart()
                Connections {
                    target: frame
                    function onRefresh() {
                        frame.refreshing = true
                        bitmap.request()
                    }
                    function onZoomChanged() {
                        // On restore, reuse the normal raster and retire the enlarged texture.
                        if (bitmap.view && frame.ready) settle.restart()
                    }
                    function onWidthChanged() { if (bitmap.view) settle.restart() }
                    function onHeightChanged() { if (bitmap.view) settle.restart() }
                }
                Timer { id: settle; interval: 120; onTriggered: bitmap.request() }
                Connections {
                    target: bitmap.service
                    function onDelivered(viewId: int, address: string) {
                        if (viewId !== bitmap.view || !frame.valid) return
                        if (!address && frame.ready) return  // Keep the previous resolution on a failed refinement.
                        frame.renderError = !address
                        bitmap.source = address
                        frame.presentedRatio = frame.ratio
                        frame.presented = address ? bitmap.target : -1
                        frame.refreshing = false
                    }
                }
            }
        }
    }
}
