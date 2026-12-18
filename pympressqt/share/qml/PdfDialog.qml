import QtQuick.Dialogs

// Load the native dialog plugin on first use. Keep separate selections for open and save.
FileDialog {
    required property var session
    required property bool saveAs
    objectName: saveAs ? "savePdfDialog" : "openPdfDialog"
    title: saveAs ? qsTr("Save PDF as") : qsTr("Open presentation")
    fileMode: saveAs ? FileDialog.SaveFile : FileDialog.OpenFile
    defaultSuffix: saveAs ? "pdf" : ""
    nameFilters: ["PDF (*.pdf)"]
    onAccepted: {
        if (saveAs) session.saveTo(selectedFile)
        else session.open(selectedFile)
    }
    onRejected: if (saveAs) session.cancelLeave()
}
