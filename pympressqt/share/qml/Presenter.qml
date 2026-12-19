pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

ApplicationWindow {
    id: root
    required property var displays
    required property var renderer
    required property var session

    readonly property bool sidebar: session.sidebar
    readonly property int page: session.page
    readonly property bool autoplay: session.autoplay
    readonly property int upcoming: session.upcoming
    readonly property bool blanked: session.blanked
    readonly property bool laser: session.laser
    readonly property var media: session.media
    property bool allowMediaTriggers: false
    // Never arm previews, a stale audience bitmap or a page awaiting disclosure.
    readonly property int projectedPage: allowMediaTriggers && audience.visible && audience.visibility !== Window.Minimized
                                         && ready && !blanked && current.ready && output.ready
                                         && current.presented === page && output.presented === page ? page : -1
    onProjectedPageChanged: if (projectedPage >= 0) Qt.callLater(playProjectedMedia)
    function playProjectedMedia() {
        if (projectedPage >= 0) media.presented(projectedPage)
    }
    readonly property var ink: session.ink
    readonly property bool marking: ink.active || ink.selecting
    readonly property bool paperNotes: session.paperNotes
    property bool changingMode: false
    property bool draft: false
    readonly property string notesMode: renderer.notesMode
    property bool readingComments: false
    property bool pdfNotesFocus: false
    readonly property string pageComments: ready ? session.comments.map(row => row.text).join("\n\n") : ""
    readonly property bool showComments: readingComments && pageComments.length > 0
    readonly property bool embedded: notesMode !== "NONE" && !draft && !showComments
    readonly property var modes: [
        { key: "NONE", label: qsTr("Full slides") },
        { key: "RIGHT", label: qsTr("Notes on the right") },
        { key: "LEFT", label: qsTr("Notes on the left") },
        { key: "BOTTOM", label: qsTr("Notes at the bottom") },
        { key: "TOP", label: qsTr("Notes at the top") },
        { key: "AFTER", label: qsTr("Notes in second half") },
        { key: "ODD", label: qsTr("Interleaved notes") },
        { key: "MAP", label: qsTr("Pair by notes: labels") }
    ]
    readonly property string modeLabel: modes.find(m => m.key === notesMode).label
    readonly property int noteSize: session.noteSize
    readonly property bool paused: session.paused
    readonly property int seconds: session.seconds
    readonly property int talkTime: session.talkTime
    readonly property bool overtime: talkTime > 0 && seconds >= talkTime
    property string clock: Qt.formatTime(new Date(), "hh:mm")
    readonly property real split: session.panes.split
    readonly property bool ready: !changingMode && renderer.pageCount > 0
    readonly property int count: ready ? renderer.pageCount : 0

    readonly property bool typing: editor.activeFocus || jump.busy
    readonly property bool toolsEnabled: ready && fileCommands
    readonly property bool small: width < 1050 || height < 685
    readonly property int margin: small ? 20 : 32
    readonly property int gap: small ? 20 : 32
    readonly property bool lightPanel: paperNotes && !sidebar
    readonly property string name: decodeURIComponent(root.session.source.toString().split('/').pop())

    width: Math.max(minimumWidth, Math.min(1440, Screen.desktopAvailableWidth * 0.90))
    height: Math.max(minimumHeight, Math.min(900, Screen.desktopAvailableHeight * 0.88))
    minimumWidth: 760
    minimumHeight: 490
    title: (session.dirty ? "* " : "") + (name ? name + "    —    " : "") + "PympressQt"
    color: Fluent.canvas
    visible: false
    font.family: Fluent.body
    font.pixelSize: Fluent.bodySize
    palette.window: Fluent.surface
    palette.text: Fluent.ink
    palette.windowText: Fluent.ink
    palette.buttonText: Fluent.ink
    palette.toolTipBase: Fluent.surface
    palette.toolTipText: Fluent.ink
    palette.mid: Fluent.secondary
    palette.dark: Fluent.stroke
    palette.base: Fluent.bar
    palette.button: Fluent.surface
    palette.highlight: Fluent.accent
    palette.highlightedText: Fluent.accentInk
    onPageChanged: {
        stage.forceActiveFocus()
        notesScroll.contentY = 0
    }
    onReadyChanged: if (!ready && !changingMode) audience.hide()
    Connections {
        target: root.session
        function onExitRequested() { Qt.callLater(() => root.close()) }
        function onEditStepped(slide: int, redo: bool) {
            if (slide === root.page) {
                root.readingComments = true
                root.draft = false
                editFeedback.hide()
            } else {
                editFeedback.show((redo ? qsTr("Redid comment change on slide %1") : qsTr("Undid comment change on slide %1")).arg(slide + 1), 2200)
            }
        }
        function onReplacing(layoutChanged: bool) {
            root.allowMediaTriggers = false
            editFeedback.hide()
            inkTools.dismiss()
            timing.dismiss()
            preferences.dismiss()
            if (layoutChanged) {
                audience.hide()
                root.draft = false
                root.readingComments = false
            }
            disclosure.close()
            webLink.dismiss()
            overview.dismiss()
            jump.dismiss()
            modeMenu.dismiss()
            stage.forceActiveFocus()
            root.changingMode = true
        }
        function onReplaced() {
            root.changingMode = false
            notesScroll.contentY = 0
            if (audience.visible) output.refresh()
        }
    }
    onClosing: close => {
        if (comments.busy || !session.canClose()) { close.accepted = false; return }
        overview.dismiss()
        displays.rememberPresenter()
        media.stop()
        audience.close()
        renderer.close()
    }

    function gotoPage(n: int) { session.gotoPage(n) }
    function followLink(link: var) {
        if (!toolsEnabled || laser || marking) return
        if (link.slide >= 0) gotoPage(link.slide)
        else if (link.url) {
            const confirmation = webLink.get()
            confirmation.address = link.url
            confirmation.open()
        }
    }
    Connections {
        target: root.displays
        function onTopologyChanged() { disclosure.close() }
        function onInterrupted() {
            root.session.stopAutoplay()
            displayNotice.show(qsTr("Display setup changed. Choose a display to resume."), 5000)
        }
    }
    function showOutput() { requestOutput(false) }
    function requestOutput(fullscreen: bool) {
        if (!ready) return
        if (audience.visible) {
            if (fullscreen) displays.toggleFull()
            else audience.hide()
            return
        }
        displayNotice.hide()
        disclosure.targetKey = displays.target
        disclosure.fullscreen = fullscreen
        disclosure.open()
    }
    function selectMode(mode: string) { session.selectMode(mode) }
    function openPdf(file: url) { session.open(file) }
    function closePdf() { session.trigger("close-file") }
    function noteText(): string {
        return session.note ?? ""
    }
    function keyHint(action: string): string {
        const keys = session.shortcuts[action]
        return keys.length ? "   " + keys[0] : ""
    }
    function two(n: int): string { return (n < 10 ? "0" : "") + n }
    function endEditing() {
        if (webLink.busy || disclosure.visible) return
        if (editor.activeFocus || activeFocusItem instanceof Tool) stage.forceActiveFocus()
    }
    function duration(value: int): string {
        return two(Math.floor(value / 3600)) + ":" + two(Math.floor(value / 60) % 60) + ":" + two(value % 60)
    }
    function toggleFull(win: Window) {
        if (win.visibility === Window.FullScreen) win.showNormal()
        else win.showFullScreen()
    }
    Timer { interval: 1000; repeat: true; running: true; onTriggered: root.clock = Qt.formatTime(new Date(), "hh:mm") }
    Loader {
        id: picker
        readonly property var dialog: item
        readonly property bool busy: dialog?.visible ?? false
        function open() {
            if (!dialog) setSource("PdfDialog.qml", { session: root.session, saveAs: false })
            dialog?.open()
        }
    }

    Comments {
        id: comments
        objectName: "commentDialogs"
        anchors.fill: parent
        session: root.session
        onCommitted: { root.draft = false; root.readingComments = true }
    }

    // The audience gets only the selected PDF page, never the notes editor or overview.
    Window {
        id: audience
        onActiveChanged: { if (active) root.endEditing() }
        onVisibleChanged: if (!audience.visible) {
            root.allowMediaTriggers = false
            root.media.suspend()
        }
        onVisibilityChanged: if (audience.visibility === Window.Minimized) root.media.suspend()
        objectName: "audience"
        transientParent: null
        title: "PympressQt"
        width: 960; height: 540
        visible: false
        color: "black"
        Slide {
            id: output
            objectName: "output"
            ink: root.ink; media: root.media
            priority: 0
            // Read at request time: the preview binding may still point to the previous page.
            predict: () => root.session.upcoming
            anchors.fill: parent
            renderer: root.renderer
            page: root.page
            enabledForDisplay: audience.visible && !root.blanked
            visible: enabledForDisplay && showing
            laser: ready && current.laser
            dotX: current.dotX; dotY: current.dotY
        }
        Shortcut {
            sequence: "Escape"
            onActivated: {
                if (root.autoplay) root.session.stopAutoplay()
                else if (audience.visibility === Window.FullScreen) root.displays.toggleFull()
                else audience.hide()
            }
        }
    }

    component Divider: Item {
        implicitWidth: 16
        implicitHeight: Fluent.toolSize
        property bool dark: true
        Rectangle {
            anchors.centerIn: parent
            width: 1; height: 18; color: parent.dark ? Fluent.line : "#24000000"
        }
    }
    component LayoutChoice: Tool {
        id: choice
        required property bool sidebarMode
        readonly property string position: root.session.panes[sidebarMode ? "sidebar-notes" : "parallel-notes"]
        selected: root.sidebar === sidebarMode
        hint: (sidebarMode ? qsTr("Sidebar layout") : qsTr("Side by side")) + (selected ? qsTr(" (current)") : root.keyHint("toggle-layout"))
        Accessible.checkable: true
        Accessible.checked: selected
        onClicked: root.session.sidebar = sidebarMode
        // A miniature of the actual panes is clearer than a generic split icon.
        contentItem: Item {
            Rectangle {
                anchors.centerIn: parent
                width: 18; height: 14; radius: 2
                color: "transparent"; border.color: choice.ink
                opacity: choice.down ? 0.65 : 1
                Rectangle {
                    id: partition
                    x: !choice.sidebarMode ? 8 : choice.position === "left" ? 7 : 11
                    y: !choice.sidebarMode && choice.position === "top" ? 4 : 0
                    width: 1; height: choice.sidebarMode ? parent.height : 10
                    color: choice.ink
                }
                Rectangle {
                    x: choice.sidebarMode && choice.position !== "right" ? partition.x : 0
                    y: choice.sidebarMode ? 6 : choice.position === "top" ? 4 : 9
                    width: choice.position === "right" ? partition.x : parent.width - x; height: 1
                    color: choice.ink
                }
            }
        }
    }
    Rectangle {
        id: header
        TapHandler { onTapped: root.endEditing() }
        width: root.width; height: root.small ? 56 : 72
        color: Fluent.bar
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Fluent.accentInk }
        Row {
            id: leftTools
            objectName: "leftTools"
            anchors.left: parent.left; anchors.leftMargin: root.margin - 8
            anchors.verticalCenter: parent.verticalCenter
            spacing: Fluent.spacing
            Tool { symbol: "\ue838"; hint: qsTr("Open PDF") + root.keyHint("pick-file"); onClicked: picker.open() }
            Tool {
                objectName: "overviewButton"
                symbol: "\uf0e2"; text: root.small ? "" : qsTr("Overview"); hint: qsTr("Slide overview") + root.keyHint("deck-overview")
                enabled: root.ready; onClicked: overview.open()
            }
            Divider { visible: root.width >= 820 }
            LayoutChoice { objectName: "parallelButton"; sidebarMode: false }
            LayoutChoice { objectName: "sidebarButton"; sidebarMode: true }
            Divider {}
            Tool {
                objectName: "inkButton"
                Accessible.checkable: true; Accessible.checked: root.ink.active
                symbol: "\ue70f"; hint: qsTr("Draw on slides") + root.keyHint("highlight"); selected: root.ink.active
                enabled: root.ready; onClicked: root.session.trigger("highlight")
            }
            Tool {
                objectName: "laserButton"
                Accessible.checkable: true; Accessible.checked: root.laser
                symbol: "\ue7c9"; hint: qsTr("Laser pointer") + root.keyHint("pointer-mode::toggle"); selected: root.laser
                enabled: root.ready; onClicked: root.session.trigger("pointer-mode::toggle")
            }
        }
        Row {
            objectName: "timerTools"
            anchors.verticalCenter: parent.verticalCenter
            spacing: Fluent.spacing
            // Center the timer unless the system font or translated labels need more room.
            x: Math.max(leftTools.x + leftTools.width + spacing,
                        Math.min(Math.round((parent.width - width) / 2), rightTools.x - spacing - width))
            Tool {
                anchors.verticalCenter: parent.verticalCenter
                enabled: root.ready
                symbol: root.paused ? "\ue768" : "\ue769"; hint: (root.paused ? qsTr("Start timer") : qsTr("Pause timer")) + root.keyHint("pause-timer")
                onClicked: root.session.trigger("pause-timer")
            }
            Tool {
                objectName: "timerButton"
                anchors.verticalCenter: parent.verticalCenter
                width: clockFace.implicitWidth + 24; height: Math.max(Fluent.toolSize, clockFace.implicitHeight)
                hint: (root.autoplay ? qsTr("Autoplay on") : qsTr("Timer and autoplay")) + (root.talkTime ? "    " + qsTr("Target %1").arg(root.duration(root.talkTime))
                      + "    " + (root.overtime ? qsTr("Over by %1") : qsTr("%1 remaining")).arg(root.duration(Math.abs(root.talkTime - root.seconds))) : "")
                Accessible.name: clockFace.text + "    " + hint
                onClicked: timing.openMenu()
                contentItem: Item {
                    Text {
                        id: clockFace
                        objectName: "elapsedTime"
                        x: 4; anchors.verticalCenter: parent.verticalCenter
                        font.family: Fluent.numerals; font.weight: Font.Light
                        font.pixelSize: root.small ? 32 : 44
                        font.features: ({"tnum": 1})
                        color: root.overtime ? Fluent.warning : root.autoplay ? Fluent.accent : Fluent.ink
                        text: root.duration(root.seconds)
                    }
                    Text {
                        anchors.right: parent.right; anchors.rightMargin: 4
                        anchors.verticalCenter: parent.verticalCenter
                        font.family: Fluent.icons; font.pixelSize: 10
                        color: Fluent.secondary; text: "\ue70d"
                    }
                }
            }
            Tool {
                objectName: "timerReset"
                anchors.verticalCenter: parent.verticalCenter
                symbol: root.autoplay ? "\ue71a" : "\ue72c"
                hint: root.autoplay ? qsTr("Stop autoplay   Esc") : qsTr("Reset timer") + root.keyHint("reset-timer")
                onClicked: root.autoplay ? root.session.stopAutoplay() : root.session.trigger("reset-timer")
            }
        }
        Row {
            id: rightTools
            objectName: "rightTools"
            anchors.right: parent.right; anchors.rightMargin: root.margin - 8
            anchors.verticalCenter: parent.verticalCenter
            spacing: Fluent.spacing
            Text {
                visible: !root.small && root.width >= 1180
                anchors.verticalCenter: parent.verticalCenter
                rightPadding: 16
                text: root.clock; color: Fluent.secondary
                font.family: Fluent.numerals; font.pixelSize: 20
                font.features: ({"tnum": 1})
            }
            Tool {
                objectName: "outputButton"
                symbol: output.failed ? "\ue7ba" : output.holding ? "\ue823" : "\ue7f4"
                readonly property string status: output.failed ? qsTr("Display error")
                                                 : output.holding ? qsTr("Showing %1").arg(output.presented + 1) : ""
                text: root.small ? "" : status || (audience.visible ? qsTr("Hide display") : qsTr("Show display"))
                outlined: true
                enabled: root.ready
                hint: status || (audience.visible ? qsTr("Hide the audience window") : qsTr("Open the audience window"))
                onClicked: root.showOutput()
                ToolTip { id: displayNotice; objectName: "displayNotice" }
            }
            Tool {
                objectName: "blankButton"
                Accessible.checkable: true; Accessible.checked: root.blanked
                symbol: root.blanked ? "\ue7b3" : "\ued1a"; highlighted: root.blanked
                text: root.blanked && root.width >= 1180 ? qsTr("Restore") : ""
                hint: qsTr("Blank or restore the audience display") + root.keyHint("blank-screen"); enabled: root.ready; onClicked: root.session.trigger("blank-screen")
            }
            Divider {}
            Tool {
                objectName: "preferencesButton"
                symbol: "\ue713"; hint: qsTr("Settings") + root.keyHint("preferences")
                onClicked: root.dispatch("preferences")
            }
            Tool {
                symbol: root.visibility === Window.FullScreen ? "\ue73f" : "\ue740"; hint: qsTr("Presenter full screen") + root.keyHint("presenter-fullscreen")
                onClicked: root.toggleFull(root)
            }
        }
    }

    PresenterStage {
        id: stage
        session: root.session; small: root.small; gap: root.gap
        currentRatio: current.ratio; nextRatio: next.ratio
        focusedNotes: root.embedded && root.pdfNotesFocus
        visible: root.ready
        x: root.margin; width: root.width - 2*x
        y: header.height; height: root.height - y - root.margin
        Item {
            id: currentPane
            x: stage.currentBox.x; y: stage.currentBox.y
            width: stage.currentBox.width; height: stage.currentBox.height
            Row {
                visible: !root.marking && root.media.index < 0
                height: stage.bar; anchors.horizontalCenter: parent.horizontalCenter
                Tool {
                    anchors.verticalCenter: parent.verticalCenter
                    symbol: "\ue76b"; hint: qsTr("Previous slide") + root.keyHint("prev-page"); enabled: root.page > 0
                    onClicked: root.session.trigger("prev-page")
                }
                Tool {
                    anchors.verticalCenter: parent.verticalCenter
                    hint: qsTr("Go to slide") + root.keyHint("goto-page")
                    labelSize: root.small ? 14 : 15
                    text: qsTr("Slide %1 of %2").arg(root.page + 1).arg(root.count)
                    onClicked: jump.open()
                }
                Tool {
                    anchors.verticalCenter: parent.verticalCenter
                    symbol: "\ue76c"; hint: qsTr("Next slide") + root.keyHint("next-page"); enabled: root.page + 1 < root.count
                    onClicked: root.session.trigger("next-page")
                }
            }
            Loader {
                active: root.media.index >= 0
                visible: !root.marking
                width: parent.width - Fluent.toolSize - 12
                y: (stage.bar - height) / 2
                sourceComponent: MediaTools {
                    media: root.media; blanked: root.blanked
                    shortcut: root.keyHint("media-toggle")
                }
            }
            ToolTip {
                id: playbackError
                objectName: "playbackError"
                x: 0; y: stage.bar
                Connections {
                    target: root.media
                    function onFailed(message: string) { playbackError.show(message, 3500) }
                    function onClipsChanged() { playbackError.hide() }
                    function onStateChanged() { if (root.media.index >= 0) playbackError.hide() }
                }
            }
            InkTools {
                id: inkTools
                width: parent.width; height: stage.bar
                session: root.session
            }
            Slide {
                id: current
                media: root.media; canPlay: !root.blanked
                ink: root.ink; acceptInk: root.toolsEnabled
                TapHandler { onTapped: root.endEditing() }
                objectName: "current"
                renderer: root.renderer; page: root.page
                enabledForDisplay: root.ready
                interactive: root.toolsEnabled && !root.laser && !root.marking
                onLinkTapped: link => root.followLink(link)
                width: parent.width; y: stage.bar; height: parent.height - y
                laser: root.laser && root.toolsEnabled && tracker.hovered && ready
                dotX: laser ? tracker.point.position.x / surface.width : -1
                dotY: laser ? tracker.point.position.y / surface.height : -1
                HoverHandler { id: tracker; parent: current.surface; enabled: root.laser && root.toolsEnabled; cursorShape: Qt.BlankCursor }
            }
            Text {
                anchors.centerIn: parent; color: Fluent.ink
                text: qsTr("Cannot render slide"); visible: current.failed
            }
        }
        Item {
            id: nextPane
            x: stage.previewBox.x; y: stage.previewBox.y
            width: stage.previewBox.width; height: stage.previewBox.height
            readonly property var pages: root.session.previewPages
            readonly property int columns: pages.length <= 1 || (pages.length === 2 && width < height * next.ratio) ? 1 : 2
            readonly property int rows: Math.max(1, Math.ceil(pages.length / columns))
            readonly property int caption: rows === 1 ? stage.bar : Math.min(32, Math.floor(height / 6))
            readonly property real cellWidth: (width + 12) / columns
            readonly property real cellHeight: height / rows
            component Preview: PageView {
                id: preview
                required property int slot
                objectName: slot === 0 ? "next" : "preview" + slot
                renderer: root.renderer; page: nextPane.pages[slot] ?? -1
                enabledForDisplay: root.ready
                priority: 2 + slot
                x: (slot === 2 && nextPane.pages.length === 3 ? 0.5 : slot % nextPane.columns) * nextPane.cellWidth
                y: Math.floor(slot / nextPane.columns) * nextPane.cellHeight + nextPane.caption
                width: nextPane.cellWidth - 12; height: nextPane.cellHeight - nextPane.caption
                TapHandler { enabled: preview.ready; onTapped: root.gotoPage(preview.page) }
                Text {
                    y: -height; width: parent.width; height: nextPane.caption
                    horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    text: preview.slot > 0 ? String(preview.page + 1)
                          : (root.autoplay && width >= 190 ? (root.paused || root.holdSlides ? qsTr("Paused") : qsTr("Autoplay")) + "    ·    " : "")
                            + (preview.page < 0 ? qsTr("Last slide") : qsTr("Next    %1").arg(preview.page + 1))
                    color: Fluent.secondary; font.pixelSize: nextPane.rows > 1 ? 13 : root.small ? 14 : 15
                }
                Text {
                    anchors.centerIn: parent; color: Fluent.muted; font.pixelSize: parent.width < 240 ? 14 : 20
                    width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
                    visible: preview.page < 0 || preview.failed
                    text: preview.failed ? qsTr("Cannot render slide") : qsTr("End of presentation")
                }
            }
            Preview { id: next; slot: 0 }
            Repeater {
                model: Math.max(0, nextPane.pages.length - 1)
                Preview { required property int index; slot: index + 1 }
            }
        }
        Rectangle {
            id: panel
            objectName: "panel"
            x: stage.notesBox.x; y: stage.notesBox.y
            width: stage.notesBox.width; height: stage.notesBox.height
            color: root.lightPanel ? Fluent.paper : "transparent"
            radius: root.lightPanel ? Fluent.radius : 0
            readonly property color ink: root.lightPanel ? Fluent.paperInk : Fluent.ink
            readonly property int inset: !root.lightPanel ? 0 : (root.small ? 16 : 24)
            Rectangle {
                visible: !root.lightPanel && (!stage.stacked || editor.activeFocus)
                y: stage.above ? parent.height - height : 0
                width: parent.width; height: editor.activeFocus ? 2 : 1
                color: editor.activeFocus ? Fluent.accent : Fluent.line
            }
            Text {
                x: panel.inset
                anchors.verticalCenter: textTools.verticalCenter
                color: root.lightPanel ? Fluent.paperSecondary : Fluent.secondary
                visible: x + width + 8 <= textTools.x
                text: root.showComments ? qsTr("PDF comments") : root.embedded ? root.modeLabel : editor.activeFocus ? qsTr("Editing notes") : root.draft ? qsTr("Draft notes") : qsTr("Speaker notes")
                font.pixelSize: Fluent.bodySize; font.weight: Font.DemiBold
            }
            Row {
                id: textTools
                objectName: "textTools"
                anchors.right: parent.right; anchors.rightMargin: panel.inset - 8
                y: root.small ? 2 : 8; spacing: Fluent.spacing
                Tool {
                    objectName: "saveComments"
                    visible: root.session.dirty || root.session.saving
                    enabled: !root.session.saving
                    symbol: "\ue74e"; dark: !root.lightPanel
                    hint: root.session.saving ? qsTr("Saving…") : qsTr("Save PDF comments") + root.keyHint("save-file")
                    onClicked: root.session.save(false)
                }
                Tool {
                    objectName: "commentsButton"
                    ToolTip { id: editFeedback; objectName: "editFeedback" }
                    enabled: !root.session.saving
                    hint: !root.pageComments ? qsTr("Add PDF comment") : root.showComments ? qsTr("Back to speaker notes") : qsTr("Read PDF comments for this slide")
                    symbol: "\ue90a"; dark: !root.lightPanel; selected: root.showComments
                    Accessible.checkable: true; Accessible.checked: selected
                    onClicked: {
                        stage.forceActiveFocus()
                        if (!root.pageComments) { comments.edit(); return }
                        root.readingComments = !root.showComments
                        root.draft = false
                    }
                }
                Tool {
                    id: modeButton
                    objectName: "modeButton"
                    symbol: "\ue8a5"; dark: !root.lightPanel
                    hint: qsTr("PDF notes layout · %1").arg(root.modeLabel)
                    onClicked: modeMenu.open()
                    DeferredPopup {
                        id: modeMenu
                        sourceComponent: Menu {
                            objectName: "modeMenu"
                            x: parent.width - width; y: -height - 4
                            width: 248; margins: 8
                            modal: true
                            background: Rectangle { color: Fluent.surface; radius: Fluent.radius; border.color: Fluent.line }
                            Repeater {
                                model: root.modes
                                MenuItem {
                                    required property var modelData
                                    objectName: "mode" + modelData.key
                                    text: modelData.label
                                    checkable: true
                                    autoExclusive: true
                                    checked: root.notesMode === modelData.key
                                    onTriggered: root.selectMode(modelData.key)
                                }
                            }
                        }
                    }
                }
                Tool {
                    objectName: "focusPdfNotesButton"
                    visible: root.embedded
                    selected: root.pdfNotesFocus
                    Accessible.checkable: true
                    Accessible.checked: selected
                    symbol: root.pdfNotesFocus ? "\ue73f" : "\ue740"
                    hint: root.pdfNotesFocus ? qsTr("Restore presenter layout") : qsTr("Focus on PDF notes")
                    onClicked: root.pdfNotesFocus = !root.pdfNotesFocus
                }
                Tool {
                    visible: !root.embedded && (!root.sidebar || panel.width >= (root.session.dirty ? 245 : 205))
                    symbol: "\ue8e7"; dark: !root.lightPanel; hint: qsTr("Decrease note size")
                    enabled: root.noteSize > 14; onClicked: root.session.noteSize -= 2
                }
                Tool {
                    visible: !root.embedded && (!root.sidebar || panel.width >= (root.session.dirty ? 245 : 205))
                    symbol: "\ue8e8"; dark: !root.lightPanel; hint: qsTr("Increase note size")
                    enabled: root.noteSize < 44; onClicked: root.session.noteSize += 2
                }
                Tool {
                    objectName: "paperButton"
                    visible: !root.sidebar && !root.embedded; symbol: "\ue7a1"; dark: !root.lightPanel; hint: qsTr("Toggle light notes background")
                    onClicked: root.session.paperNotes = !root.paperNotes
                }
                Divider { visible: !root.embedded && panel.width > 260; dark: !root.lightPanel }
                Tool {
                    objectName: "editButton"
                    hint: root.showComments ? qsTr("Edit or add PDF comments") : root.draft ? qsTr("Back to PDF notes") : editor.activeFocus ? qsTr("Finish editing   Esc") : qsTr("Edit temporary notes for this slide. They are cleared on exit.")
                    symbol: root.draft ? "\ue72b" : editor.activeFocus ? "\ue8fb" : "\ue70f"; dark: !root.lightPanel
                    selected: editor.activeFocus
                    onClicked: {
                        if (root.showComments) { comments.edit(); return }
                        if (root.draft || editor.activeFocus) {
                            stage.forceActiveFocus()
                            root.draft = false
                        } else {
                            root.readingComments = false
                            root.draft = root.notesMode !== "NONE"
                            editor.forceActiveFocus()
                        }
                    }
                }
            }
            Slide {
                id: embeddedNotes
                objectName: "embeddedNotes"
                renderer: root.renderer; page: root.page; notes: true
                enabledForDisplay: root.ready && root.embedded
                interactive: root.toolsEnabled && !root.laser && !root.marking
                onLinkTapped: link => root.followLink(link)
                visible: enabledForDisplay
                x: notesScroll.x; y: notesScroll.y
                width: notesScroll.width; height: notesScroll.height
                Text {
                    anchors.centerIn: parent
                    visible: !embeddedNotes.valid || embeddedNotes.failed
                    color: root.lightPanel ? Fluent.paperSecondary : Fluent.secondary
                    text: embeddedNotes.failed ? qsTr("Cannot display PDF notes") : qsTr("No PDF notes for this slide")
                }
            }
            Flickable {
                id: commentScroll
                visible: root.showComments
                x: notesScroll.x; y: notesScroll.y
                width: notesScroll.width; height: notesScroll.height
                clip: true; boundsBehavior: Flickable.StopAtBounds
                contentWidth: width; contentHeight: commentText.height
                onVisibleChanged: contentY = 0
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                Text {
                    id: commentText
                    objectName: "commentText"
                    width: parent.width - 12
                    color: panel.ink; font: editor.font
                    wrapMode: Text.Wrap; textFormat: Text.PlainText
                    text: root.pageComments
                    onTextChanged: commentScroll.contentY = 0
                }
            }
            Flickable {
                id: notesScroll
                visible: !root.embedded && !root.showComments
                x: panel.inset; y: textTools.y + textTools.height + (root.small ? 0 : 7)
                width: parent.width - x * 2; height: parent.height - y - (root.small ? 6 : 14)
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                contentWidth: width
                contentHeight: Math.max(height, editor.contentHeight)
                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                    palette.mid: root.lightPanel ? Fluent.paperSecondary : Fluent.secondary
                    palette.dark: panel.ink
                }
                TextArea.flickable: TextArea {
                    id: editor
                    objectName: "notes"
                    color: panel.ink; background: null; padding: 0; rightPadding: 12
                    font.family: Fluent.body
                    Accessible.name: qsTr("Speaker notes for this slide")
                    font.pixelSize: Math.max(14, root.noteSize - (root.small ? 4 : 0) - (root.sidebar ? 3 : 0))
                    wrapMode: TextEdit.Wrap
                    placeholderText: qsTr("Click to add notes")
                    placeholderTextColor: root.lightPanel ? Fluent.paperSecondary : Fluent.muted
                    textFormat: TextEdit.PlainText
                    persistentSelection: false
                    text: root.noteText()
                    onTextChanged: {
                        if (activeFocus && text !== root.noteText()) root.session.editNote(text)
                    }
                    Keys.onEscapePressed: stage.forceActiveFocus()
                }
            }
        }
    }
    Column {
        id: emptyState
        objectName: "emptyState"
        anchors.centerIn: parent
        width: Math.min(480, root.width - 2 * root.margin)
        spacing: 16
        visible: !root.ready
        readonly property bool empty: !root.session.source.toString()
        Text {
            objectName: "emptyTitle"
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            textFormat: Text.PlainText; wrapMode: Text.WrapAnywhere
            font.pixelSize: 18; color: Fluent.secondary
            text: emptyState.empty ? qsTr("Open a PDF presentation to begin.")
                  : root.renderer.error || qsTr("Opening presentation…")
        }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 8
            visible: emptyState.empty || !!root.renderer.error
            Tool {
                objectName: "emptyOpen"
                text: qsTr("Open PDF") + root.keyHint("pick-file")
                symbol: "\ue838"; hint: text; highlighted: true
                enabled: root.fileCommands
                onClicked: picker.open()
            }
            Tool {
                objectName: "emptyRetry"
                visible: !emptyState.empty
                text: qsTr("Retry") + root.keyHint("reload-file")
                symbol: "\ue72c"; hint: text; outlined: true
                enabled: root.fileCommands
                onClicked: root.session.trigger("reload-file")
            }
        }
    }
    Rectangle {
        objectName: "reloadNotice"
        visible: root.ready && (root.renderer.error.length > 0 || root.session.externalChange)
        anchors.horizontalCenter: parent.horizontalCenter
        y: header.height + 6
        width: retry.implicitWidth + 12; height: retry.implicitHeight + 4
        radius: Fluent.radius; color: Fluent.surface; border.color: Fluent.line
        Tool {
            id: retry
            anchors.centerIn: parent
            symbol: "\ue72c"
            text: root.session.externalChange ? qsTr("File changed on disk  ·  Reload") : root.renderer.error + "  " + qsTr("Retry")
            hint: qsTr("Reload PDF") + root.keyHint("reload-file")
            enabled: !root.session.saving
            onClicked: root.session.trigger("reload-file")
        }
    }
    Prompt {
        id: disclosure
        objectName: "disclosure"
        width: 470
        title: qsTr("Check the audience display")
        property int targetKey: 0
        property bool fullscreen: false
        canAccept: targetKey !== 0 && root.displays.screens.some(s => s.key === targetKey)
        contentItem: Column {
            spacing: 12
            Label {
                width: parent.width; wrapMode: Text.Wrap; lineHeight: 1.3
                text: qsTr("Current layout: %1. Text comments are hidden. Check that drawings, text on the slides and unpaired pages are safe to share.").arg(root.modeLabel)
            }
            Choice {
                objectName: "disclosureDisplay"; width: parent.width
                Accessible.name: qsTr("Audience display")
                model: root.displays.screens; textRole: "label"
                currentIndex: root.displays.screens.findIndex(s => s.key === disclosure.targetKey)
                displayText: currentIndex < 0 ? qsTr("Choose a display") : currentText
                onActivated: index => disclosure.targetKey = root.displays.screens[index].key
            }
            Tick {
                id: mediaTriggers
                objectName: "mediaTriggers"
                visible: false
                text: qsTr("Allow automatic playback of embedded media")
            }
        }
        actionText: qsTr("Show display")
        onAboutToShow: {
            mediaTriggers.checked = false
            mediaTriggers.visible = root.media.offersAutoplay()
        }
        onOpened: focusCancel()
        onAccepted: if (root.ready && canAccept) {
            root.displays.project(targetKey, fullscreen)
            root.allowMediaTriggers = audience.visible && mediaTriggers.checked
        }
    }
    DeferredPopup {
        id: webLink
        sourceComponent: Prompt {
            id: confirmation
            property string address: ""
            objectName: "webLink"
            width: 440
            title: qsTr("Open link in your browser?")
            actionText: qsTr("Open link")
            onOpened: focusCancel()
            onAccepted: Qt.openUrlExternally(address)
            contentItem: Label {
                text: confirmation.address; textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere; maximumLineCount: 8; elide: Text.ElideRight
            }
        }
    }
    DeferredPopup {
        id: jump
        sourceComponent: Prompt {
            id: form
            objectName: "jump"
            width: 380
            title: qsTr("Go to slide…")
            actionText: qsTr("Go")
            readonly property string query: target.text.trim()
            readonly property int destination: /^[0-9]+$/.test(query)
                                               ? (Number(query) <= root.count ? Number(query) - 1 : -1)
                                               : root.session.lookupLabel(query)
            canAccept: destination >= 0 && destination < root.count
            onOpened: { target.text = String(root.page + 1); target.selectAll(); target.forceActiveFocus() }
            onAccepted: { if (canAccept) root.gotoPage(destination) }
            contentItem: TextField {
                id: target
                objectName: "target"
                Accessible.name: qsTr("Slide number or PDF label. Total slides: %1").arg(root.count)
                placeholderText: qsTr("Slide or PDF label")
                font.family: Fluent.numerals
                font.pixelSize: 18
                rightPadding: total.width + 20
                onAccepted: { if (form.canAccept) form.accept() }
                Label {
                    id: total
                    anchors.right: parent.right; anchors.rightMargin: 12
                    anchors.verticalCenter: parent.verticalCenter
                    font.family: Fluent.body; font.pixelSize: Fluent.bodySize
                    color: Fluent.secondary
                    text: qsTr("Slides  %1").arg(root.count)
                }
                background: Rectangle {
                    implicitHeight: 40
                    color: Fluent.canvas; border.color: Fluent.line; radius: Fluent.radius
                    Rectangle {
                        anchors.bottom: parent.bottom; anchors.horizontalCenter: parent.horizontalCenter
                        width: parent.width - 4; height: target.activeFocus ? 2 : 1
                        color: target.activeFocus ? Fluent.accent : Fluent.secondary
                    }
                }
            }
        }
    }
    DeferredPopup {
        id: overview
        sourceComponent: Overview {
            width: root.width; height: root.height; padding: root.margin
            renderer: root.renderer; page: root.page
            onSelected: slide => root.gotoPage(slide)
        }
    }
    DeferredPopup {
        id: preferences
        // Keep the settings form out of the initial QML compilation graph.
        Component.onCompleted: setSource("Preferences.qml", { session: root.session, displays: root.displays })
    }
    Timing {
        id: timing
        anchors.fill: parent
        menuY: header.height - 4
        session: root.session; count: root.count
    }
    readonly property bool holdSlides: autoplay && (!toolsEnabled || marking || blanked || !current.ready
                                                    || (audience.visible && !output.ready))
    onHoldSlidesChanged: session.holdAutoplay(holdSlides)
    readonly property bool popupBusy: preferences.busy || timing.busy || jump.busy || webLink.busy || modeMenu.busy
                                      || overview.busy || disclosure.visible || picker.busy || comments.busy || inkTools.busy
    readonly property bool fileCommands: !popupBusy && !editor.activeFocus
    property bool editingBeforePopup: false
    onPopupBusyChanged: {
        // A lingering tooltip can make Qt restore the focus it captured while notes were
        // being edited, even after Escape returned focus to the slides.
        if (popupBusy) editingBeforePopup = editor.activeFocus
        else if (!editingBeforePopup && editor.activeFocus) stage.forceActiveFocus()
    }
    function dispatch(action: string) {
        switch (action) {
        case "preferences":
            endEditing()
            requestActivate()
            preferences.get().showSettings()
            break
        case "edit-talk-time": requestActivate(); timing.editDuration(); break
        case "autoplay": requestActivate(); timing.configure(); break
        case "timing-report": requestActivate(); timing.showReport(); break
        case "pick-file": picker.open(); break
        case "deck-overview": requestActivate(); overview.open(); break
        case "goto-page": requestActivate(); jump.open(); break
        case "presenter-fullscreen": toggleFull(root); break
        case "content-fullscreen": requestOutput(true); break
        default: session.trigger(action)
        }
    }
    Instantiator {
        model: root.session.bindings
        delegate: Shortcut {
            required property var modelData
            readonly property string action: modelData.action
            sequence: modelData.key
            context: Qt.ApplicationShortcut
            autoRepeat: action === "next-page" || action === "prev-page"
            enabled: {
                if (!root.fileCommands) return false
                if (modelData.key === "Space" && root.active && root.activeFocusItem instanceof Tool) return false
                if (action === "preferences" || action === "timing-report" || action === "edit-talk-time") return true
                if (action === "autoplay") return root.count > 1
                if (action === "media-toggle") return root.toolsEnabled && current.ready && !root.blanked && root.media.clips.length > 0
                if (action.startsWith("highlight-")) return root.toolsEnabled && root.ink.active
                if (action === "undo-comment" || action === "redo-comment") {
                    const target = root.ink.active ? root.ink : root.session
                    return root.active && (root.ink.active || !root.session.saving)
                           && (action === "undo-comment" ? target.canUndo : target.canRedo)
                }
                if (action === "save-file" || action === "save-file-as")
                    return root.active && root.ready && !root.session.saving
                if (action === "pick-file") return root.active && !root.session.saving
                if (action === "close-file" || action === "reload-file") return root.active && !!root.session.source.toString()
                return root.toolsEnabled
            }
            onActivated: root.dispatch(action)
        }
    }
    Shortcut {
        sequence: "Escape"; enabled: root.toolsEnabled
        onActivated: {
            if (root.ink.selecting) root.ink.selectZoom()
            else if (root.ink.active) root.ink.stop()
            else if (root.ink.view.width < 1) root.ink.restore()
            else if (root.laser) root.session.laser = false
            else if (root.media.index >= 0) root.media.stop()
            else if (root.autoplay) root.session.stopAutoplay()
            else if (root.activeFocusItem instanceof Tool) stage.forceActiveFocus()
            else if (root.visibility === Window.FullScreen) root.showNormal()
        }
    }
}
