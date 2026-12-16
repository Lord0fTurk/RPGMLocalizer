import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Controls.Material 2.15
import QtQuick.Layouts 1.15
import QtQuick.Window 2.15

import "views"
import "components"

ApplicationWindow {
    id: window
    width: 1180
    height: 800
    minimumWidth: 960
    minimumHeight: 680
    visible: true
    title: "RPGMLocalizer"
    color: Theme.canvas

    Material.theme: Theme.light ? Material.Light : Material.Dark
    Material.accent: Theme.accent

    // Theme and accent live in the settings file; Theme.qml is the single source of design tokens.
    Binding { target: Theme; property: "themeMode";    value: settingsBackend.themeMode }
    Binding { target: Theme; property: "accentPreset"; value: settingsBackend.accentPreset }

    CompletionDialog {
        id: completionDialog
        themeObj: Theme
        z: 10000
    }

    ToastNotification {
        id: toast
        themeObj: Theme
        anchors.bottom: parent.bottom
        anchors.right: parent.right
        anchors.margins: 24
        z: 9999
    }

    Connections {
        target: appBackend
        function onFinished(success, summary) {
            window.show()
            window.raise()
            window.requestActivate()
            if (noticePopup.visible) {
                noticePopup.close()
            }
            completionDialog.openWith(success, summary, appBackend.projectPath)
        }
        function onInfoNotice(notice_type, title, message) {
            toast.show(notice_type, title, message)
            if (notice_type === "error" && !completionDialog.visible) {
                noticeTitle.text = title
                noticeMsg.text = message
                noticePopup.open()
            }
        }
    }

    Popup {
        id: noticePopup
        anchors.centerIn: parent
        width: 420
        height: noticeCol.implicitHeight + 48
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        enter: Transition {
            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: Theme.animFast }
            NumberAnimation { property: "scale";   from: 0.92; to: 1.0; duration: Theme.animFast; easing.type: Easing.OutQuad }
        }
        exit: Transition {
            NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: Theme.animFast }
        }

        background: Rectangle {
            color: Theme.bg3
            border.color: Theme.border2
            border.width: 1
            radius: 14
            // Top accent stripe
            Rectangle {
                width: parent.width
                height: 3
                radius: 1.5
                color: Theme.accent
                anchors.top: parent.top
            }
        }

        ColumnLayout {
            id: noticeCol
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 24 }
            spacing: 12

            Text {
                id: noticeTitle
                font.pixelSize: 16
                font.bold: true
                color: Theme.textPrimary
            }
            Text {
                id: noticeMsg
                font.pixelSize: 13
                color: Theme.textSecondary
                wrapMode: Text.Wrap
                textFormat: Text.RichText
                Layout.fillWidth: true
                onLinkActivated: function(link) {
                    if (typeof appBackend !== "undefined" && appBackend.openUrl) {
                        appBackend.openUrl(link)
                    } else {
                        Qt.openUrlExternally(link)
                    }
                }
            }
            Item { height: 4 }
            // OK Button
            Rectangle {
                Layout.alignment: Qt.AlignRight
                implicitWidth: 80
                implicitHeight: 34
                radius: 8
                color: okBtnMouse.pressed ? Theme.accentDark : (okBtnMouse.containsMouse ? Qt.lighter(Theme.accent, 1.1) : Theme.accent)
                Behavior on color { ColorAnimation { duration: Theme.animFast } }
                Text {
                    anchors.centerIn: parent
                    text: localeManager.strings.common.ok
                    color: Theme.textOnAccent
                    font.pixelSize: 13
                    font.bold: true
                }
                MouseArea {
                    id: okBtnMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: noticePopup.close()
                }
            }
        }
    }

    // =========================================================
    // MAIN LAYOUT
    // =========================================================
    RowLayout {
        anchors.fill: parent
        spacing: 0

        Sidebar {
            currentIndex: stackLayout.currentIndex
            onNavigate: function(index) { stackLayout.currentIndex = index }
        }

        // =====================================================
        // CONTENT AREA
        // =====================================================
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bg2

            StackLayout {
                id: stackLayout
                anchors.fill: parent
                currentIndex: 0

                // Soft page transition: fade and a short upward slide on every tab change.
                transform: Translate { id: pageSlide; y: 0 }
                ParallelAnimation {
                    id: pageEnter
                    NumberAnimation { target: stackLayout; property: "opacity"; from: 0.0; to: 1.0; duration: Theme.animMedium; easing.type: Easing.OutCubic }
                    NumberAnimation { target: pageSlide; property: "y"; from: 10; to: 0; duration: Theme.animMedium; easing.type: Easing.OutCubic }
                }

                // Lazily instantiate the less-frequently-visited tabs on first
                // visit (Loader.active latches true and never resets to false,
                // so state entered by the user is preserved on tab switches).
                // Home (default tab) and Console (must keep listening for
                // log_message signals from app startup, or early log lines
                // would be silently lost) are kept eager.
                property bool editorVisited: false
                property bool settingsVisited: false
                property bool dataVisited: false
                property bool aboutVisited: false

                onCurrentIndexChanged: {
                    pageEnter.restart()
                    if (currentIndex === 1) editorVisited = true
                    else if (currentIndex === 2) settingsVisited = true
                    else if (currentIndex === 3) dataVisited = true
                    else if (currentIndex === 5) aboutVisited = true
                }

                HomeTab { themeObj: Theme }

                Loader {
                    active: stackLayout.editorVisited
                    asynchronous: true
                    sourceComponent: Component { EditorTab { themeObj: Theme } }
                }

                Loader {
                    active: stackLayout.settingsVisited
                    asynchronous: true
                    sourceComponent: Component { SettingsTab { themeObj: Theme } }
                }
                Loader {
                    active: stackLayout.dataVisited
                    asynchronous: true
                    sourceComponent: Component { DataTab { themeObj: Theme } }
                }

                ConsoleTab { themeObj: Theme }

                Loader {
                    active: stackLayout.aboutVisited
                    asynchronous: true
                    sourceComponent: Component { AboutTab { themeObj: Theme } }
                }
            }
        }
    }
}
