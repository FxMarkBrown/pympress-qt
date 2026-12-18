pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

Item {
    id: dialogs
    required property var session
    readonly property bool busy: writerPopup.busy || leavePopup.busy || failurePopup.busy || destination.busy
    signal committed()

    function edit() {
        if (!session.beginComment()) return
        const rows = session.comments.map(row => ({
            page: row.page, index: row.index, text: row.text,
            label: (row.notes ? qsTr("Notes  ·  %1") : qsTr("Slide  ·  %1")).arg(row.text.split("\n")[0].slice(0, 42))
        }))
        const body = session.physicalPage(false)
        const notes = session.physicalPage(true)
        rows.push({ page: body, index: -1, text: "", label: qsTr("＋  New slide comment") })
        if (notes >= 0 && notes !== body)
            rows.push({ page: notes, index: -1, text: "", label: qsTr("＋  New notes comment") })
        const writer = writerPopup.get()
        writer.rows = rows
        writer.open()
    }
    Connections {
        target: dialogs.session
        function onUnsaved() { leavePopup.open() }
        function onEditError(message: string, retry: bool) {
            const failure = failurePopup.get()
            failure.message = message
            failure.actionText = retry ? qsTr("Save as…") : ""
            failure.open()
        }
        function onSaveAsRequested() { destination.open() }
    }
    DeferredPopup {
        id: writerPopup
        sourceComponent: Prompt {
            id: writer
            objectName: "commentEditor"
            property var rows: []
            readonly property var row: rows[selection.currentIndex] ?? { page: -1, index: -1, text: "" }
            width: Math.min(490, dialogs.width - 40)
            title: qsTr("PDF comments")
            actionText: row.index < 0 ? qsTr("Add") : qsTr("Apply")
            extraText: row.index >= 0 ? qsTr("Delete") : ""
            canAccept: input.text.trim().length > 0 && input.text.trim() !== row.text
            onAboutToShow: {
                selection.currentIndex = 0
                input.text = rows[0].text
            }
            onOpened: { input.forceActiveFocus(); input.cursorPosition = input.length }
            onAccepted: {
                dialogs.session.changeComment(row.page, row.index, input.text, false)
                dialogs.committed()
            }
            onExtra: {
                dialogs.session.changeComment(row.page, row.index, "", true)
                dialogs.committed()
                close()
            }
            onClosed: dialogs.session.endComment()
            closePolicy: Popup.CloseOnEscape
            contentItem: Column {
                spacing: 12
                Choice {
                    id: selection
                    objectName: "commentSelection"
                    width: parent.width
                    model: writer.rows
                    textRole: "label"
                    enabled: input.text === writer.row.text
                    visible: count > 1
                    Accessible.name: qsTr("Select or add a comment")
                    onActivated: input.text = writer.row.text
                }
                ScrollView {
                    width: parent.width
                    height: Math.min(172, dialogs.height * 0.32)
                    TextArea {
                        id: input
                        objectName: "commentInput"
                        Accessible.name: qsTr("Comment text")
                        textFormat: TextEdit.PlainText
                        font.pixelSize: 17; padding: 12
                        wrapMode: TextEdit.Wrap
                        placeholderText: qsTr("Enter a comment")
                        background: Rectangle {
                            color: Fluent.canvas; radius: Fluent.radius
                            border.color: input.activeFocus ? Fluent.accent : Fluent.line
                        }
                    }
                }
                Label {
                    width: parent.width; wrapMode: Text.Wrap
                    text: qsTr("Other PDF readers can show saved comments.")
                    color: Fluent.secondary
                }
            }
        }
    }
    DeferredPopup {
        id: leavePopup
        sourceComponent: Prompt {
            id: leave
            objectName: "unsaved"
            width: 430
            title: qsTr("Save PDF comments?")
            actionText: dialogs.session.externalChange ? qsTr("Save as…") : qsTr("Save")
            extraText: qsTr("Discard")
            contentItem: Label {
                text: dialogs.session.externalChange ? qsTr("Another application changed this PDF. Save a copy of your version to keep both.")
                                                       : qsTr("Discarding will lose your unsaved comments.")
                wrapMode: Text.Wrap
            }
            onOpened: focusCancel()
            onAccepted: dialogs.session.save(false)
            onExtra: { close(); dialogs.session.discard() }
            onRejected: dialogs.session.cancelLeave()
        }
    }
    Loader {
        id: destination
        readonly property var dialog: item
        readonly property bool busy: dialog?.visible ?? false
        function open() {
            if (!dialog) setSource("PdfDialog.qml", { session: dialogs.session, saveAs: true })
            if (dialog) dialog.open()
            else dialogs.session.cancelLeave()
        }
    }
    DeferredPopup {
        id: failurePopup
        sourceComponent: Prompt {
            id: failure
            objectName: "commentError"
            property string message: ""
            width: 420
            title: qsTr("PDF comments")
            actionText: qsTr("Save as…")
            contentItem: Label { text: failure.message; wrapMode: Text.Wrap }
            onOpened: focusCancel()
            onAccepted: dialogs.session.save(true)
        }
    }
}
