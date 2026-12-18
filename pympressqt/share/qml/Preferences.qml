pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

Prompt {
    id: settings
    objectName: "preferences"
    required property var session
    required property var displays
    title: qsTr("Settings")
    width: 646
    height: Math.min(parent.height - 24, 502)
    property int tab: 0
    property var draft: ({})
    property var panes: ({})
    property var legacy: ({})
    property bool imported: false
    onTabChanged: if (tab === 3) legacy = session.legacyLayouts()
    readonly property var imports: [
        { key: "plain", label: qsTr("GTK · Slides") },
        { key: "notes", label: qsTr("GTK · Slides with notes") },
        { key: "count", label: qsTr("GTK · Preview count only") }
    ].filter(item => !!legacy[item.key])
    property var assignments: ({})
    property string shortcutError: ""
    property int screenKey: 0
    property bool screenEdited: false
    readonly property var screens: [
        { key: 0, label: qsTr("Automatic") },
        { key: -1, label: qsTr("Keep window position") }
    ].concat(displays.screens)
    actionText: qsTr("Apply")
    extraText: tab === 2 ? qsTr("Reset shortcuts") : tab === 3 ? qsTr("Reset layout") : ""
    canAccept: !shortcutError
    onExtra: {
        if (tab === 3) {
            panes = Object.assign({}, draft.defaultPanes)
            layout.currentIndex = 0
            imported = false
            return
        }
        assignments = Object.assign({}, draft.defaults)
        shortcutError = ""
    }
    function showSettings() {
        draft = session.preferences()
        panes = Object.assign({}, draft.panes)
        imported = false
        language.currentIndex = draft.languages.indexOf(draft.language)
        layout.currentIndex = Number(draft.sidebar)
        size.value = draft.noteSize
        paper.checked = draft.paper
        screenKey = displays.choice
        screenEdited = false
        ink.currentIndex = draft.inkModes.indexOf(draft.inkMode)
        exitInk.checked = draft.exitInk
        cache.currentIndex = draft.cacheSizes.indexOf(draft.cacheMiB)
        assignments = Object.assign({}, draft.keys)
        shortcutError = ""
        tab = 0
        open()
    }
    onAccepted: {
        const valid = session.applyPreferences({
            language: draft.languages[language.currentIndex], sidebar: layout.currentIndex === 1, panes: panes,
            noteSize: size.value, paper: paper.checked, inkMode: draft.inkModes[ink.currentIndex],
            exitInk: exitInk.checked, cacheMiB: draft.cacheSizes[cache.currentIndex], keys: assignments
        })
        if (valid && screenEdited) displays.choice = screenKey
    }

    component Caption: Label {
        width: 306; height: Fluent.toolSize
        verticalAlignment: Text.AlignVCenter
        color: Fluent.ink
    }
    component Toggle: Switch {
        id: toggle
        padding: 0; height: Fluent.toolSize
        indicator: Rectangle {
            implicitWidth: 40; implicitHeight: 20
            y: (toggle.height - height) / 2; radius: 10
            color: toggle.checked ? Fluent.accent : Fluent.bar
            border.color: toggle.visualFocus ? Fluent.ink : toggle.checked ? Fluent.accent : Fluent.secondary
            Rectangle {
                x: 4 + (parent.width - 8 - width) * toggle.visualPosition
                anchors.verticalCenter: parent.verticalCenter
                width: 12; height: 12; radius: 6
                color: toggle.checked ? Fluent.accentInk : Fluent.ink
            }
        }
    }
    contentItem: Column {
        id: body
        spacing: 14
        Row {
            spacing: 4
            Repeater {
                model: [{ tab: 0, label: qsTr("Appearance") }, { tab: 3, label: qsTr("Layout") },
                        { tab: 1, label: qsTr("Presentation") }, { tab: 2, label: qsTr("Shortcuts") }]
                Tool {
                    required property var modelData
                    objectName: "settingsTab" + modelData.tab
                    selected: settings.tab === modelData.tab
                    text: modelData.label; hint: text
                    Accessible.checkable: true; Accessible.checked: selected
                    onClicked: settings.tab = modelData.tab
                }
            }
        }
        Rectangle { width: parent.width; height: 1; color: Fluent.line }
        Label {
            visible: !!settings.shortcutError && settings.tab !== 2
            width: parent.width; textFormat: Text.PlainText; elide: Text.ElideRight; color: Fluent.warning
            text: qsTr("Shortcuts: %1").arg(settings.shortcutError)
        }
        Column {
            visible: settings.tab === 0; spacing: 18
            Row {
                Caption { id: languageLabel; text: qsTr("Language") }
                Choice {
                    id: language
                    objectName: "languageChoice"; Accessible.name: languageLabel.text
                    // Language names stay in their own language, regardless of the UI language.
                    model: [qsTr("System default"), "English", Qt.locale("zh_CN").nativeLanguageName]
                }
            }
            Row {
                Caption { id: sizeLabel; text: qsTr("Speaker notes size") }
                Slider {
                    id: size
                    objectName: "notesSize"; Accessible.name: sizeLabel.text
                    from: 14; to: 44; stepSize: 1; snapMode: Slider.SnapAlways
                    width: 244; height: Fluent.toolSize; horizontalPadding: 10
                    background: Rectangle {
                        x: size.leftPadding; y: (size.height - height) / 2
                        width: size.availableWidth; height: 4; radius: 2; color: Fluent.stroke
                        Rectangle { width: parent.width * size.visualPosition; height: 4; radius: 2; color: Fluent.accent }
                    }
                    handle: Rectangle {
                        x: size.leftPadding + size.visualPosition * (size.availableWidth - width)
                        y: (size.height - height) / 2; width: 20; height: 20; radius: 10
                        color: Fluent.bar; border.color: size.visualFocus ? Fluent.ink : Fluent.stroke
                        Rectangle { anchors.centerIn: parent; width: 12; height: 12; radius: 6; color: Fluent.accent }
                    }
                }
                Label {
                    width: 48; height: Fluent.toolSize; horizontalAlignment: Text.AlignRight
                    verticalAlignment: Text.AlignVCenter; text: size.value; font.family: Fluent.numerals
                }
            }
            Row {
                Caption { id: paperLabel; text: qsTr("Light notes in side-by-side view") }
                Toggle { id: paper; objectName: "paperChoice"; Accessible.name: paperLabel.text }
            }
        }
        Column {
            visible: settings.tab === 3; spacing: settings.shortcutError ? 4 : 10
            Row {
                Caption { id: layoutLabel; text: qsTr("Presenter layout") }
                Choice {
                    id: layout
                    objectName: "layoutChoice"; Accessible.name: layoutLabel.text
                    model: [qsTr("Side by side"), qsTr("Sidebar")]
                }
            }
            Row {
                Caption { id: positionLabel; text: qsTr("Speaker notes position") }
                Choice {
                    id: position
                    objectName: "positionChoice"; Accessible.name: positionLabel.text
                    readonly property string key: layout.currentIndex === 1 ? "sidebar-notes" : "parallel-notes"
                    model: [
                        { key: "bottom", label: layout.currentIndex === 1 ? qsTr("Below previews") : qsTr("Below slides") },
                        { key: "top", label: layout.currentIndex === 1 ? qsTr("Above previews") : qsTr("Above slides") },
                        { key: "left", label: qsTr("Left of stacked slides") }, { key: "right", label: qsTr("Right of stacked slides") }
                    ].slice(0, layout.currentIndex === 1 ? 4 : 2)
                    textRole: "label"
                    currentIndex: model.findIndex(item => item.key === settings.panes[key])
                    onActivated: index => settings.panes = Object.assign({}, settings.panes, { [key]: model[index].key })
                }
            }
            Row {
                Caption { id: countLabel; text: qsTr("Upcoming slides") }
                Choice {
                    objectName: "previewChoice"; Accessible.name: countLabel.text
                    model: settings.draft.previewCounts ?? []
                    currentIndex: model.indexOf(settings.panes.previews)
                    onActivated: index => settings.panes = Object.assign({}, settings.panes, { previews: model[index] })
                }
            }
            Row {
                visible: settings.imports.length > 0
                Caption { id: importLabel; text: qsTr("Import from GTK") }
                Choice {
                    objectName: "importChoice"; Accessible.name: importLabel.text
                    model: [{ label: qsTr("Choose a layout…") }].concat(settings.imports)
                    textRole: "label"
                    onActivated: index => {
                        if (index === 0) return
                        const entry = settings.legacy[model[index].key]
                        settings.panes = Object.assign({}, settings.panes, entry.panes)
                        if (entry.sidebar !== undefined) layout.currentIndex = Number(entry.sidebar)
                        settings.imported = true
                        currentIndex = 0
                    }
                }
            }
            Label {
                width: body.width; wrapMode: Text.Wrap; color: Fluent.secondary
                text: settings.imported ? qsTr("Choose Apply to use the imported layout.")
                                        : qsTr("Drag the dividers in the presenter window to resize panes.")
            }
            Label {
                objectName: "layoutWarning"; visible: !!settings.legacy.unsupported
                width: body.width; wrapMode: Text.Wrap; color: Fluent.secondary
                text: qsTr("Some GTK layouts cannot be imported. The original file is unchanged.")
            }
        }
        Column {
            visible: settings.tab === 1; spacing: settings.shortcutError ? 6 : 12
            Row {
                Caption { id: screenLabel; text: qsTr("Audience display for this session") }
                Choice {
                    objectName: "screenChoice"; Accessible.name: screenLabel.text
                    model: settings.screens; textRole: "label"
                    currentIndex: settings.screens.findIndex(s => s.key === settings.screenKey)
                    displayText: currentIndex < 0 ? qsTr("Display disconnected") : currentText
                    onActivated: index => {
                        settings.screenKey = settings.screens[index].key
                        settings.screenEdited = true
                    }
                }
            }
            Row {
                Caption { id: inkLabel; text: qsTr("Keep ink") }
                Choice {
                    id: ink
                    objectName: "inkChoice"; Accessible.name: inkLabel.text
                    model: [qsTr("Per slide"), qsTr("Per PDF label"), qsTr("Until the next slide"), qsTr("Across all slides")]
                }
            }
            Row {
                Caption { id: exitLabel; text: qsTr("Exit drawing when changing slides") }
                Toggle { id: exitInk; objectName: "exitInkChoice"; Accessible.name: exitLabel.text }
            }
            Row {
                Caption { id: cacheLabel; text: qsTr("PDF render cache") }
                Choice {
                    id: cache
                    objectName: "cacheChoice"; Accessible.name: cacheLabel.text
                    model: (settings.draft.cacheSizes ?? []).map(n => qsTr("%1 MiB").arg(n))
                }
            }
            Label {
                width: body.width; wrapMode: Text.Wrap; color: Fluent.secondary
                text: qsTr("Display changes apply the next time you show the audience window. Ink retention changes when you reopen the PDF. Cache size changes after restart.")
            }
        }
        Column {
            visible: settings.tab === 2; width: body.width; spacing: 8
            Label {
                objectName: "shortcutMessage"; width: parent.width; textFormat: Text.PlainText; elide: Text.ElideRight
                color: settings.shortcutError ? Fluent.warning : Fluent.secondary
                text: settings.shortcutError || qsTr("Separate shortcuts with spaces, e.g. Right PgDown. Leave blank to disable.")
            }
            ListView {
                id: shortcuts
                objectName: "shortcutList"; width: body.width; height: body.height - parent.y - y
                model: settings.tab === 2 ? settings.draft.actions : []
                clip: true; boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar {}
                delegate: Row {
                    id: entry
                    required property string modelData
                    required property int index
                    height: 44
                    Caption {
                        id: actionName
                        text: settings.actionNames[entry.modelData] ?? settings.penLabel(entry.modelData)
                    }
                    TextField {
                        id: shortcut
                        objectName: "key-" + entry.modelData; Accessible.name: actionName.text
                        width: 276; height: Fluent.toolSize; leftPadding: 10
                        text: settings.assignments[entry.modelData]; color: Fluent.ink
                        selectByMouse: true; maximumLength: 256
                        onActiveFocusChanged: if (activeFocus) shortcuts.positionViewAtIndex(entry.index, ListView.Contain)
                        onTextEdited: {
                            settings.assignments[entry.modelData] = text
                            settings.shortcutError = settings.session.shortcutError(settings.assignments)
                        }
                        background: Rectangle {
                            radius: Fluent.radius; color: Fluent.bar
                            border.color: shortcut.activeFocus ? Fluent.accent : Fluent.line
                        }
                    }
                }
            }
        }
    }
    function penLabel(action: string): string {
        const number = Number(action.slice(-1))
        return number < 5 ? qsTr("Highlighter %1").arg(number) : qsTr("Pen %1").arg(number)
    }
    readonly property var actionNames: ({
        "next-page": qsTr("Next slide"), "prev-page": qsTr("Previous slide"),
        "first-page": qsTr("First slide"), "last-page": qsTr("Last slide"),
        "hist-back": qsTr("Back in history"), "hist-forward": qsTr("Forward in history"),
        "goto-page": qsTr("Go to slide"), "content-fullscreen": qsTr("Audience full screen"),
        "presenter-fullscreen": qsTr("Presenter full screen"), "deck-overview": qsTr("Slide overview"),
        "blank-screen": qsTr("Blank audience display"), "pick-file": qsTr("Open PDF"),
        "close-file": qsTr("Close PDF"), "reload-file": qsTr("Reload PDF"),
        "save-file": qsTr("Save PDF comments"), "save-file-as": qsTr("Save PDF as"),
        "pointer-mode::toggle": qsTr("Laser pointer"), "pause-timer": qsTr("Pause or resume timer"),
        "reset-timer": qsTr("Reset timer"), "edit-talk-time": qsTr("Talk duration"),
        "timing-report": qsTr("Timing report"), "autoplay": qsTr("Autoplay"),
        "highlight": qsTr("Drawing mode"), "zoom": qsTr("Zoom in"), "unzoom": qsTr("Fit slide"),
        "highlight-clear": qsTr("Clear ink"), "highlight-use-pen::eraser": qsTr("Eraser"),
        "undo-comment": qsTr("Undo ink or comment"), "redo-comment": qsTr("Redo ink or comment"),
        "toggle-layout": qsTr("Switch layout"), "media-toggle": qsTr("Play or pause media"),
        "preferences": qsTr("Settings")
    })
}
