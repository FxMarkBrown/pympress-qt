pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

Item {
    id: timing
    required property var session
    required property int count
    required property real menuY
    readonly property bool busy: menu.busy || estimatePopup.busy || autoplayPopup.busy || reportPopup.busy
    function dismiss() {
        menu.dismiss(); estimatePopup.dismiss(); autoplayPopup.dismiss(); reportPopup.dismiss()
    }
    function openMenu() { menu.open() }
    function editDuration() { estimatePopup.open() }
    function configure() { autoplayPopup.open() }
    function showReport() { reportPopup.open() }
    function two(value: int): string { return (value < 10 ? "0" : "") + value }
    function stamp(value: real): string {
        const whole = Math.floor(value)
        return (whole >= 3600 ? Math.floor(whole / 3600) + ":" : "")
             + two(Math.floor(whole / 60) % 60) + ":" + two(whole % 60)
    }
    component Command: MenuItem {
        id: command
        property string shortcutName: ""
        implicitHeight: 38
        contentItem: Row {
            leftPadding: 8
            Label { text: command.text; width: 150; color: Fluent.ink }
            Label {
                width: 96; horizontalAlignment: Text.AlignRight
                text: command.shortcutName ? timing.session.shortcuts[command.shortcutName][0] ?? "" : ""
                color: Fluent.muted; font.family: Fluent.numerals
            }
            opacity: command.enabled ? 1 : 0.4
        }
        background: Rectangle { radius: Fluent.radius; color: command.highlighted ? Fluent.hover : "transparent" }
    }
    DeferredPopup {
        id: menu
        sourceComponent: Menu {
            objectName: "timerMenu"
            x: (timing.width - width) / 2; y: timing.menuY
            width: 286; padding: 4; modal: true
            background: Rectangle { color: Fluent.surface; radius: Fluent.dialogRadius; border.color: Fluent.stroke }
            Command {
                objectName: "estimateCommand"
                text: qsTr("Talk duration…"); shortcutName: "edit-talk-time"
                onTriggered: timing.editDuration()
            }
            Command {
                objectName: "autoplayCommand"
                text: timing.session.autoplay ? qsTr("Edit autoplay…") : qsTr("Autoplay…"); shortcutName: "autoplay"
                enabled: timing.count > 1
                onTriggered: timing.configure()
            }
            Command {
                objectName: "reportCommand"
                text: qsTr("Timing report"); shortcutName: "timing-report"
                onTriggered: timing.showReport()
            }
        }
    }
    component Field: TextField {
        id: field
        height: 40
        font.family: Fluent.numerals; font.pixelSize: 18
        leftPadding: 12; selectByMouse: true
        color: Fluent.ink
        background: Rectangle {
            color: Fluent.canvas; radius: Fluent.radius; border.color: Fluent.line
            Rectangle {
                anchors.bottom: parent.bottom; anchors.horizontalCenter: parent.horizontalCenter
                width: parent.width - 4; height: field.activeFocus ? 2 : 1
                color: field.activeFocus ? Fluent.accent : Fluent.secondary
            }
        }
    }
    DeferredPopup {
        id: estimatePopup
        sourceComponent: Prompt {
            id: estimate
            objectName: "estimateDialog"
            width: 400; title: qsTr("Talk duration"); actionText: qsTr("Set duration")
            onAboutToShow: {
                const value = timing.session.talkTime
                duration.text = Math.floor(value / 60) + ":" + timing.two(value % 60)
            }
            readonly property int seconds: timing.session.durationSeconds(duration.text)
            canAccept: duration.acceptableInput && seconds >= 0
            onOpened: { duration.forceActiveFocus(); duration.selectAll() }
            onAccepted: if (canAccept) timing.session.talkTime = seconds
            contentItem: Column {
                spacing: 10
                Field {
                    id: duration
                    objectName: "talkDuration"; width: parent.width
                    Accessible.name: qsTr("Talk duration in minutes or minutes and seconds")
                    validator: RegularExpressionValidator { regularExpression: /[0-9]{1,8}(:[0-5]?[0-9])?/ }
                    onAccepted: if (estimate.canAccept) estimate.accept()
                }
                Label { text: qsTr("Enter minutes or mm:ss. Use 0 for no alert."); color: Fluent.secondary }
            }
        }
    }
    DeferredPopup {
        id: autoplayPopup
        sourceComponent: Prompt {
            id: autoplay
            objectName: "autoplayDialog"
            width: 436; title: qsTr("Autoplay"); actionText: qsTr("Start")
            onAboutToShow: {
                const settings = timing.session.autoplaySettings()
                first.text = String(settings.first)
                last.text = String(settings.last)
                interval.text = String(settings.interval)
                loop.checked = settings.loop
            }
            readonly property int delay: Math.round(Number(interval.text) * 1000)
            readonly property bool validRange: first.acceptableInput && last.acceptableInput
                                               && Number(first.text) < Number(last.text) && Number(last.text) <= timing.count
            canAccept: validRange && interval.acceptableInput && delay >= 100 && delay <= 3600000
            onOpened: { interval.forceActiveFocus(); interval.selectAll() }
            onAccepted: if (canAccept) timing.session.startAutoplay(Number(first.text) - 1, Number(last.text) - 1, delay, loop.checked)
            contentItem: Column {
                spacing: 12
                Row {
                    spacing: 14
                    Column {
                        spacing: 6
                        Label { text: qsTr("First slide"); color: Fluent.secondary }
                        Field {
                            id: first
                            objectName: "autoFirst"; width: 120; Accessible.name: qsTr("First slide")
                            validator: IntValidator { bottom: 1; top: timing.count; locale: "C" }
                            onAccepted: if (autoplay.canAccept) autoplay.accept()
                        }
                    }
                    Column {
                        spacing: 6
                        Label { text: qsTr("End slide"); color: Fluent.secondary }
                        Field {
                            id: last
                            objectName: "autoLast"; width: 120; Accessible.name: qsTr("End slide")
                            validator: IntValidator { bottom: 1; top: timing.count; locale: "C" }
                            onAccepted: if (autoplay.canAccept) autoplay.accept()
                        }
                    }
                    Column {
                        spacing: 6
                        Label { text: qsTr("Seconds/slide"); color: Fluent.secondary }
                        Field {
                            id: interval
                            objectName: "autoInterval"; width: 120; text: "3"; Accessible.name: qsTr("Slide duration in seconds")
                            validator: RegularExpressionValidator { regularExpression: /[0-9]{1,4}(\.[0-9]{1,2})?/ }
                            onAccepted: if (autoplay.canAccept) autoplay.accept()
                        }
                    }
                }
                Tick { id: loop; objectName: "autoLoop"; text: qsTr("Loop"); checked: true }
                Label {
                    width: parent.width; wrapMode: Text.Wrap
                    color: autoplay.canAccept ? Fluent.secondary : Fluent.warning
                    text: !autoplay.validRange ? qsTr("Select at least two slides in the range 1–%1.").arg(timing.count)
                        : !autoplay.canAccept ? qsTr("Enter a delay between 0.1 and 3600 seconds.")
                        : loop.checked ? qsTr("Change slides manually or press Esc to stop autoplay.") : qsTr("The timer pauses after the last slide.")
                }
            }
        }
    }
    DeferredPopup {
        id: reportPopup
        sourceComponent: Prompt {
            id: report
            objectName: "timingReport"
            property var snapshot: ({ elapsed: 0, count: 0, visits: 0, rows: [] })
            width: Math.min(660, timing.width - 64)
            title: qsTr("Timing report"); actionText: ""
            onAboutToShow: snapshot = timing.session.timingReport()
            onOpened: { list.positionViewAtBeginning(); list.forceActiveFocus() }
            onClosed: snapshot = ({ elapsed: 0, count: 0, visits: 0, rows: [] })
            contentItem: Column {
                spacing: 12
                Label {
                    objectName: "reportSummary"
                    color: Fluent.secondary
                    text: qsTr("Total  %1").arg(timing.stamp(report.snapshot.elapsed)) + "     ·     " + qsTr("Slides  %1").arg(report.snapshot.count)
                        + (report.snapshot.visits > report.snapshot.count ? "     ·     " + qsTr("Revisits  %1").arg(report.snapshot.visits - report.snapshot.count) : "")
                        + (timing.session.paused ? "" : "     ·     " + qsTr("At time of opening"))
                }
                Row {
                    height: 28
                    Label { width: list.width - 226; text: qsTr("Slide"); color: Fluent.muted }
                    Label { width: 70; text: qsTr("Visits"); color: Fluent.muted; horizontalAlignment: Text.AlignRight }
                    Label { width: 70; text: qsTr("First seen"); color: Fluent.muted; horizontalAlignment: Text.AlignRight }
                    Label { width: 76; text: qsTr("Duration"); color: Fluent.muted; horizontalAlignment: Text.AlignRight }
                }
                ListView {
                    id: list
                    objectName: "reportRows"
                    width: parent.width; height: Math.min(440, Math.floor((timing.height - 260) / 40) * 40, Math.max(120, count * 40))
                    clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: report.snapshot.rows
                    ScrollBar.vertical: ScrollBar { policy: list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
                    Label {
                        visible: !list.count; anchors.centerIn: parent
                        text: qsTr("Start the timer to see how long you spend on each slide."); color: Fluent.muted
                    }
                    delegate: Item {
                        id: line
                        required property var modelData
                        readonly property bool section: modelData.visits === 0
                        readonly property int indent: Math.min(5, modelData.depth) * 14
                        width: list.width - 10; height: 40
                        Rectangle { width: parent.width; height: 1; color: Fluent.line }
                        Label {
                            x: line.indent; height: parent.height; width: 198 - x
                            verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
                            font.weight: line.section ? Font.DemiBold : Font.Normal
                            textFormat: Text.PlainText
                            text: line.section ? line.modelData.title : line.modelData.slide < 0 ? qsTr("Removed slides")
                                : qsTr("Slide %1").arg(line.modelData.slide + 1) + (line.modelData.label === String(line.modelData.slide + 1)
                                   ? "" : "    " + line.modelData.label) + (line.modelData.title ? "    " + line.modelData.title : "")
                            color: Fluent.ink
                        }
                        Rectangle {
                            x: 208; anchors.verticalCenter: parent.verticalCenter
                            width: Math.max(1, (parent.width - 438) * line.modelData.duration / Math.max(0.001, report.snapshot.elapsed))
                            height: 5; radius: 2.5; color: line.section ? Fluent.secondary : Fluent.accent
                        }
                        Row {
                            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                            Label { width: 70; text: line.section ? "" : line.modelData.visits; color: Fluent.muted; horizontalAlignment: Text.AlignRight }
                            Label {
                                width: 70; text: timing.stamp(line.modelData.start); font.family: Fluent.numerals
                                color: Fluent.secondary; horizontalAlignment: Text.AlignRight
                            }
                            Label {
                                width: 76; font.family: Fluent.numerals; font.weight: Font.DemiBold
                                color: Fluent.ink; horizontalAlignment: Text.AlignRight
                                text: line.modelData.duration < 1 ? qsTr("< 1 s") : timing.stamp(line.modelData.duration)
                            }
                        }
                    }
                }
            }
        }
    }
}
