// Sidebar.qml — left navigation: name and version, the pages, guide and support links, run status.
//
// Quiet on purpose: the selected page is marked by weight and a neutral fill,
// not by the accent colour. The accent is reserved for the primary action.
//
// The sidebar does not own the page index: Main.qml binds `currentIndex` and
// handles `navigate(index)`. Indices match the StackLayout in Main.qml.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: sidebarPane

    property int currentIndex: 0
    signal navigate(int index)

    Layout.preferredWidth: 220
    Layout.fillHeight: true
    color: Theme.sidebar

    Rectangle {
        anchors.right: parent.right
        width: 1; height: parent.height
        color: Theme.cardBorder
    }

    readonly property var pages: [
        { index: 0, glyph: Icons.languages, label: localeManager.strings.main.nav_auto_translate },
        { index: 1, glyph: Icons.squarePen, label: localeManager.strings.main.nav_editor },
        { index: 3, glyph: Icons.database,  label: localeManager.strings.main.nav_data },
        { index: 4, glyph: Icons.terminal,  label: localeManager.strings.main.nav_console },
        { index: 2, glyph: Icons.settings,  label: localeManager.strings.main.nav_settings }
    ]

    component NavRow: Button {
        id: navButton
        property int pageIndex: 0
        property string glyph: ""
        property string labelText: ""
        readonly property bool current: sidebarPane.currentIndex === pageIndex

        Layout.fillWidth: true
        implicitHeight: 36
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        leftPadding: 10; rightPadding: 8; topPadding: 0; bottomPadding: 0
        Accessible.name: labelText
        onClicked: sidebarPane.navigate(pageIndex)

        background: Rectangle {
            radius: Theme.radiusControl
            color: navButton.current ? Theme.cardHover : (navButton.hovered ? Theme.overlayHover : "transparent")
            border.color: navButton.visualFocus ? Theme.accent : "transparent"
            border.width: 1
            Behavior on color { ColorAnimation { duration: Theme.animFast } }
        }
        contentItem: RowLayout {
            spacing: 11
            Icon {
                glyph: navButton.glyph; size: 15
                color: navButton.current ? Theme.txt : Theme.txt2
            }
            Label {
                text: navButton.labelText
                Layout.fillWidth: true; elide: Text.ElideRight
                font.pixelSize: 13
                font.weight: navButton.current ? Font.DemiBold : Font.Normal
                color: navButton.current ? Theme.txt : Theme.txt2
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        anchors.topMargin: 20
        spacing: 2

        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 8
            Layout.bottomMargin: 18
            spacing: 10
            Image {
                Layout.preferredWidth: 40; Layout.preferredHeight: 40
                source: appBackend.appIconUrl
                visible: appBackend.appIconUrl.length > 0
                sourceSize: Qt.size(80, 80)
                fillMode: Image.PreserveAspectFit
                smooth: true; mipmap: true
                asynchronous: true
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 0
                Label {
                    text: "RPGMLocalizer"
                    font.pixelSize: 16; font.weight: Font.DemiBold; color: Theme.txt
                    Layout.fillWidth: true; elide: Text.ElideRight
                }
                Label {
                    text: appBackend.appVersion
                    font.pixelSize: 11; color: Theme.txtDim
                }
            }
        }

        Repeater {
            model: sidebarPane.pages
            NavRow {
                objectName: "nav_" + modelData.index
                pageIndex: modelData.index
                glyph: modelData.glyph
                labelText: modelData.label
            }
        }

        Item { Layout.fillHeight: true; Layout.minimumHeight: 12 }

        // Run status: visible from every page, so a run started on the home page
        // can be followed from the editor or the console.
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 10
            Layout.bottomMargin: 10
            spacing: 9
            visible: appBackend.isRunning
            Rectangle {
                width: 7; height: 7; radius: 3.5
                color: appBackend.isStopping ? Theme.statusWarning : Theme.accent
                SequentialAnimation on opacity {
                    running: appBackend.isRunning
                    loops: Animation.Infinite
                    NumberAnimation { from: 1.0; to: 0.3; duration: 700; easing.type: Easing.InOutQuad }
                    NumberAnimation { from: 0.3; to: 1.0; duration: 700; easing.type: Easing.InOutQuad }
                }
            }
            Label {
                text: appBackend.isStopping ? localeManager.strings.home.stopping_status : localeManager.strings.main.status_working
                color: Theme.txt2; font.pixelSize: 12
                Layout.fillWidth: true; elide: Text.ElideRight
            }
        }

        NavRow {
            objectName: "nav_5"
            pageIndex: 5
            glyph: Icons.info
            labelText: localeManager.strings.main.nav_about
        }

        Button {
            id: btnWikiGuide
            Layout.fillWidth: true
            implicitHeight: 30
            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
            leftPadding: 10; rightPadding: 8; topPadding: 0; bottomPadding: 0
            onClicked: appBackend.openUrl("https://github.com/Lord0fTurk/RPGMLocalizer/wiki")
            background: Rectangle {
                radius: Theme.radiusControl
                color: btnWikiGuide.hovered ? Theme.overlayHover : "transparent"
            }
            contentItem: RowLayout {
                spacing: 10
                Icon { glyph: Icons.bookOpen; size: 14; color: btnWikiGuide.hovered ? Theme.txt : Theme.txtDim }
                Label {
                    text: localeManager.strings.main.nav_wiki
                    color: btnWikiGuide.hovered ? Theme.txt : Theme.txt2; font.pixelSize: 13
                    Layout.fillWidth: true; elide: Text.ElideRight
                }
            }
        }

        // Support: a plain row with the one small motion in the sidebar.
        Button {
            id: btnSupport
            Layout.fillWidth: true
            implicitHeight: 30
            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
            leftPadding: 10; rightPadding: 8; topPadding: 0; bottomPadding: 0
            onClicked: appBackend.openUrl("https://www.patreon.com/cw/LordOfTurk")
            background: Rectangle {
                radius: Theme.radiusControl
                color: btnSupport.hovered ? Theme.alpha(Theme.support, 0.10) : "transparent"
                Behavior on color { ColorAnimation { duration: 150 } }
            }
            contentItem: RowLayout {
                spacing: 10
                Icon {
                    glyph: Icons.heart; size: 14
                    color: Theme.support
                    // The heart beats only while the pointer is over the row, so the sidebar stays still otherwise.
                    property real beat: 1.0
                    scale: btnSupport.hovered ? beat : 1.0
                    SequentialAnimation on beat {
                        loops: Animation.Infinite
                        running: sidebarPane.visible && btnSupport.hovered
                        NumberAnimation { to: 1.22; duration: 260; easing.type: Easing.OutQuad }
                        NumberAnimation { to: 1.0; duration: 260; easing.type: Easing.InQuad }
                    }
                }
                Label {
                    text: localeManager.strings.main.nav_support
                    color: btnSupport.hovered ? Theme.support : Theme.txt2; font.pixelSize: 13
                    Layout.fillWidth: true; elide: Text.ElideRight
                    Behavior on color { ColorAnimation { duration: 150 } }
                }
            }
        }
    }
}
