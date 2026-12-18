import QtQuick
import QtQuick.Templates as T

// A local popup is instantiated synchronously on first use, then reused. Reading
// busy or closing a document must never create a dialog just to dismiss it.
Loader {
    active: false
    anchors.fill: parent
    readonly property T.Popup popup: item as T.Popup
    readonly property bool busy: popup?.visible ?? false
    function get(): var { active = true; return item }
    function open() { get().open() }
    function dismiss() { popup?.close() }
}
