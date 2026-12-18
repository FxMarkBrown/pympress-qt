pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

Popup {
    id: overview
    objectName: "overview"
    required property var renderer
    required property int page
    signal selected(int slide)
    readonly property var entries: visible ? renderer.bookmarks : []
    property bool showBookmarks: false
    onClosed: showBookmarks = false
    function choose(slide: int) {
        if (slide < 0 || slide >= renderer.pageCount) return
        selected(slide)
        close()
    }
    focus: true; modal: true
    background: Rectangle { color: Fluent.canvas }
    onOpened: {
        tiles.currentIndex = overview.page
        tiles.positionViewAtIndex(overview.page, GridView.Contain)
        tiles.forceActiveFocus()
    }
    contentItem: Item {
        Row {
            spacing: 16
            Label {
                text: qsTr("Slide overview"); font.pixelSize: 20; font.weight: Font.DemiBold
                height: Fluent.toolSize; verticalAlignment: Text.AlignVCenter
            }
            Label {
                text: qsTr("Slides  %1").arg(overview.renderer.pageCount); color: Fluent.secondary
                anchors.verticalCenter: parent.verticalCenter
            }
            Tool {
                objectName: "bookmarksButton"
                visible: overview.entries.length > 0
                symbol: "\ue8a4"; text: qsTr("Bookmarks"); hint: qsTr("Show PDF bookmarks")
                selected: overview.showBookmarks
                onClicked: {
                    overview.showBookmarks = !overview.showBookmarks
                    if (overview.showBookmarks) {
                        const index = overview.entries.findIndex(entry => entry.slide === tiles.currentIndex)
                        outline.currentIndex = Math.max(0, index)
                        outline.forceActiveFocus()
                    } else tiles.forceActiveFocus()
                }
            }
        }
        Tool {
            anchors.right: parent.right; symbol: "\ue711"; hint: qsTr("Back   Esc"); onClicked: overview.close()
        }
        ListView {
            id: outline
            objectName: "outline"
            visible: overview.showBookmarks
            anchors.left: parent.left; anchors.top: parent.top; anchors.topMargin: 58
            anchors.bottom: parent.bottom; width: Math.min(320, parent.width * 0.33)
            model: overview.entries
            clip: true; boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar {}
            function follow(index: int) {
                if (index < 0 || index >= count) return
                overview.choose(overview.entries[index].slide)
            }
            // Moving the bookmark selection previews its target in the grid only.
            onCurrentIndexChanged: {
                if (!activeFocus || currentIndex < 0 || currentIndex >= overview.entries.length) return
                tiles.currentIndex = overview.entries[currentIndex].slide
                tiles.positionViewAtIndex(tiles.currentIndex, GridView.Contain)
            }
            Keys.onReturnPressed: follow(currentIndex)
            Keys.onEnterPressed: follow(currentIndex)
            Keys.onRightPressed: tiles.forceActiveFocus()
            KeyNavigation.tab: tiles
            delegate: ItemDelegate {
                id: bookmark
                required property int index
                required property var modelData
                width: outline.width - 10; height: 42
                leftPadding: 10 + Math.min(6, modelData.depth) * 14
                highlighted: ListView.isCurrentItem && outline.activeFocus
                background: Rectangle {
                    radius: Fluent.radius
                    color: bookmark.highlighted ? Fluent.hover : bookmark.hovered ? Fluent.pressed : "transparent"
                }
                contentItem: Label {
                    textFormat: Text.PlainText; elide: Text.ElideRight
                    text: bookmark.modelData.title
                    verticalAlignment: Text.AlignVCenter
                    color: bookmark.highlighted ? Fluent.accent : Fluent.ink
                    rightPadding: 38
                    Label {
                        text: bookmark.modelData.slide + 1
                        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                        color: Fluent.secondary
                    }
                }
                onClicked: outline.follow(index)
            }
        }
        GridView {
            id: tiles
            objectName: "tiles"
            anchors.fill: parent; anchors.topMargin: 58; clip: true
            anchors.leftMargin: overview.showBookmarks ? outline.width + 12 : 0
            cellWidth: Math.floor(width / Math.max(2,Math.floor(width / 300)))
            cellHeight: Math.round((cellWidth - 24) * 9/16) + 56
            model: overview.visible ? overview.renderer.pageCount : 0
            KeyNavigation.backtab: overview.showBookmarks ? outline : null
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar {}
            Keys.onReturnPressed: overview.choose(currentIndex)
            Keys.onEnterPressed: overview.choose(currentIndex)
            delegate: Item {
                id: tile
                required property int index
                width: tiles.cellWidth; height: tiles.cellHeight
                Rectangle {
                    x: 6; y: 4; width: parent.width - 12; height: parent.height - 38
                    color: "transparent"; radius: Fluent.radius; border.width: 2
                    border.color: tile.GridView.isCurrentItem ? Fluent.accent
                                  : hover.hovered ? Fluent.secondary : "transparent"
                    // Show the grid and accept navigation without waiting for every
                    // thumbnail. The two live views and their previews take priority.
                    Loader {
                        anchors.fill: parent; anchors.margins: 5
                        objectName: "thumbnail" + tile.index
                        active: overview.opened
                        asynchronous: true
                        sourceComponent: PageView {
                            renderer: overview.renderer; page: tile.index; priority: 6
                        }
                    }
                }
                Label {
                    anchors.bottom: parent.bottom; anchors.bottomMargin: 10; anchors.horizontalCenter: parent.horizontalCenter
                    text: tile.index === overview.page ? qsTr("%1    Current").arg(tile.index + 1) : String(tile.index + 1)
                    color: tile.index === overview.page ? Fluent.accent : Fluent.secondary
                }
                HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: overview.choose(tile.index) }
            }
        }
    }
}
