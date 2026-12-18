pragma ComponentBehavior: Bound
import QtQuick

// The three live panes stay siblings. Only their geometry changes, never their owners.
Item {
    id: stage
    required property var session
    required property bool small
    required property int gap
    required property real currentRatio
    required property real nextRatio
    required property bool focusedNotes
    readonly property var panes: session.panes
    readonly property bool sidebar: session.sidebar
    readonly property string position: panes[sidebar ? "sidebar-notes" : "parallel-notes"]
    readonly property bool stacked: focusedNotes || position === "left" || position === "right"
    readonly property bool above: !focusedNotes && position === "top"
    readonly property int bar: small ? 40 : 52
    readonly property int rowGap: small ? 12 : 24
    readonly property int availableWidth: width - gap
    readonly property int availableHeight: height - rowGap
    readonly property string widthKey: focusedNotes ? "focus-width" : stacked ? "stack-width" : sidebar ? "split" : "parallel-width"
    readonly property string heightKey: focusedNotes ? "focus-height" : stacked ? "stack-height" : sidebar ? "sidebar-height" : "parallel-height"

    // Keep the pen toolbar and the comment controls usable even at minimum window size.
    // Screen-specific clamps do not overwrite the saved proportions on window resize.
    function fitWidth(value: real): int { return Math.round(Math.max(340, Math.min(value, availableWidth - 190))) }
    function fitHeight(value: real): int { return Math.round(Math.max(bar + 92, Math.min(value, availableHeight - 130))) }
    readonly property int mainWidth: fitWidth(availableWidth * panes[widthKey])
    readonly property int otherWidth: availableWidth - mainWidth
    readonly property int mainX: focusedNotes ? mainWidth + gap : position === "left" ? otherWidth + gap : 0
    readonly property int otherX: focusedNotes || position === "left" ? 0 : mainWidth + gap
    readonly property int naturalHeight: {
        const reserve = small ? 130 : 205
        const slide = sidebar ? otherWidth / Math.max(0.7, nextRatio) * (panes.previews > 1 ? 2 : 1)
                              : mainWidth / Math.max(1.3, Math.min(currentRatio, nextRatio))
        return Math.min(slide + bar, availableHeight - reserve)
    }
    readonly property int firstHeight: fitHeight(panes[heightKey] ? panes[heightKey] * availableHeight : naturalHeight)
    readonly property int secondHeight: availableHeight - firstHeight
    readonly property int slideY: above ? secondHeight + rowGap : 0
    readonly property int currentHeight: sidebar && !stacked ? Math.min(height, mainWidth / currentRatio + bar) : firstHeight
    readonly property rect currentBox: focusedNotes ? Qt.rect(mainX, 0, otherWidth, firstHeight)
                                 : Qt.rect(mainX, sidebar && !stacked ? (height - currentHeight) / 2 : slideY,
                                           mainWidth, currentHeight)
    readonly property rect previewBox: focusedNotes ? Qt.rect(mainX, firstHeight + rowGap, otherWidth, secondHeight)
                                 : stacked ? Qt.rect(mainX, firstHeight + rowGap, mainWidth, secondHeight)
                                           : Qt.rect(otherX, slideY, otherWidth, firstHeight)
    readonly property rect notesBox: focusedNotes ? Qt.rect(0, 0, mainWidth, height)
                               : stacked ? Qt.rect(otherX, 0, otherWidth, height)
                                         : Qt.rect(sidebar ? otherX : 0, above ? 0 : firstHeight + rowGap,
                                                   sidebar ? otherWidth : width, secondHeight)

    component Handle: MouseArea {
        id: handle
        required property bool columns
        required property bool reversed
        required property bool line
        hoverEnabled: true
        cursorShape: columns ? Qt.SplitHCursor : Qt.SplitVCursor
        property real start: 0
        property real initial: 0
        function coordinate(mx: real, my: real): real {
            const point = mapToItem(stage, mx, my)
            return columns ? point.x : point.y
        }
        onPressed: mouse => {
            start = coordinate(mouse.x, mouse.y)
            initial = columns ? stage.mainWidth : stage.firstHeight
        }
        onPositionChanged: mouse => {
            if (!pressed) return
            const pixels = initial + (reversed ? -1 : 1) * (coordinate(mouse.x, mouse.y) - start)
            if (columns) stage.session.resizePane(stage.widthKey, stage.fitWidth(pixels) / stage.availableWidth)
            else stage.session.resizePane(stage.heightKey, stage.fitHeight(pixels) / stage.availableHeight)
        }
        Rectangle {
            anchors.centerIn: parent
            width: handle.columns ? 2 : handle.width
            height: handle.columns ? handle.height : 2
            color: handle.pressed ? Fluent.accent : handle.containsMouse ? Fluent.secondary : "transparent"
        }
        Rectangle {
            anchors.centerIn: parent
            visible: !handle.pressed && !handle.containsMouse
            width: handle.columns ? 1 : handle.line ? handle.width : 26
            height: handle.columns ? handle.line ? handle.height : 26 : 1
            color: handle.line ? Fluent.line : Fluent.stroke
        }
    }
    Handle {
        objectName: "grip"
        columns: true; reversed: !stage.focusedNotes && stage.position === "left"; line: stage.sidebar || stage.focusedNotes
        x: (reversed ? stage.otherWidth : stage.mainWidth) + (stage.gap - width) / 2
        y: stage.focusedNotes || stage.sidebar ? 0 : stage.slideY
        width: 12; height: stage.focusedNotes || stage.sidebar ? stage.height : stage.firstHeight
    }
    Handle {
        objectName: "rowGrip"
        columns: false; reversed: stage.above; line: stage.stacked
        x: stage.sidebar || stage.focusedNotes ? stage.previewBox.x : 0
        y: (reversed ? stage.secondHeight : stage.firstHeight) + (stage.rowGap - height) / 2
        width: stage.sidebar || stage.focusedNotes ? stage.previewBox.width : stage.width; height: 12
    }
}
