import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Popup {
    id: root
    property var themeObj: null
    property bool isSuccess: true
    property string summaryText: ""
    property string projectPath: ""

    signal openedFolder()

    function openWith(success, summary, projPath) {
        root.isSuccess = success
        root.summaryText = summary || ""
        root.projectPath = projPath || ""
        root.open()
    }

    width: 480
    implicitHeight: contentCol.implicitHeight + 48
    modal: true
    focus: true
    dim: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    anchors.centerIn: parent

    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: Theme.animFast }
        NumberAnimation { property: "scale"; from: 0.92; to: 1.0; duration: Theme.animFast; easing.type: Easing.OutQuad }
    }
    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: Theme.animFast }
        NumberAnimation { property: "scale"; from: 1.0; to: 0.95; duration: Theme.animFast; easing.type: Easing.InQuad }
    }

    background: Rectangle {
        radius: 16
        color: Theme.bg2
        border.color: root.isSuccess ? Theme.success : Theme.danger
        border.width: 1

        // Top decorative accent line
        Rectangle {
            width: parent.width - 32
            height: 3
            radius: 1.5
            color: root.isSuccess ? Theme.success : Theme.danger
            anchors.top: parent.top
            anchors.horizontalCenter: parent.horizontalCenter
        }
    }

    ColumnLayout {
        id: contentCol
        anchors.fill: parent
        anchors.margins: 24
        spacing: 16

        // Header with status badge
        RowLayout {
            spacing: 14
            Layout.fillWidth: true

            Rectangle {
                width: 46
                height: 46
                radius: 23
                color: Theme.alpha(root.isSuccess ? Theme.statusSuccess : Theme.statusDanger, 0.15)
                border.color: Theme.alpha(root.isSuccess ? Theme.statusSuccess : Theme.statusDanger, 0.35)
                border.width: 1

                Text {
                    anchors.centerIn: parent
                    text: root.isSuccess ? Icons.circleCheck : Icons.circleX
                    font.family: Icons.family
                    font.pixelSize: 22
                    font.bold: true
                    color: root.isSuccess ? Theme.statusSuccess : Theme.statusDanger
                }
            }

            ColumnLayout {
                spacing: 3
                Layout.fillWidth: true

                Text {
                    text: root.isSuccess ? localeManager.strings.completion_dialog.success_title : localeManager.strings.completion_dialog.failure_title
                    font.pixelSize: 17
                    font.bold: true
                    color: Theme.textPrimary
                }

                Text {
                    text: root.isSuccess
                          ? localeManager.strings.completion_dialog.success_desc
                          : localeManager.strings.completion_dialog.failure_desc
                    font.pixelSize: 12
                    color: Theme.textSecondary
                }
            }
        }

        // Summary Card
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: summaryCol.implicitHeight + 24
            radius: 10
            color: Theme.bg3
            border.color: Theme.border1
            border.width: 1

            ColumnLayout {
                id: summaryCol
                anchors.fill: parent
                anchors.margins: 12
                spacing: 8

                RowLayout {
                    spacing: 8
                    Layout.fillWidth: true

                    Text {
                        text: root.isSuccess ? Icons.chartColumn : Icons.triangleAlert
                        font.family: Icons.family
                        color: Theme.textSecondary
                        font.pixelSize: 14
                    }

                    Text {
                        text: root.summaryText || (root.isSuccess ? localeManager.strings.completion_dialog.success_summary_fallback : localeManager.strings.completion_dialog.failure_summary_fallback)
                        font.pixelSize: 13
                        font.bold: true
                        color: Theme.textPrimary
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
                }

                RowLayout {
                    visible: root.projectPath.length > 0
                    spacing: 8
                    Layout.fillWidth: true

                    Text {
                        text: Icons.folderOpen
                        font.family: Icons.family
                        color: Theme.textSecondary
                        font.pixelSize: 13
                    }

                    Text {
                        text: root.projectPath ? root.projectPath.split(/[/\\\\]/).pop() : ""
                        font.pixelSize: 12
                        font.family: "Consolas, monospace"
                        color: Theme.accentLight
                        elide: Text.ElideMiddle
                        Layout.fillWidth: true
                    }
                }
            }
        }

        Item { height: 4 }

        // Action Buttons Row
        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            // Open Folder button (if projectPath available)
            Rectangle {
                visible: root.projectPath.length > 0
                implicitWidth: 140
                implicitHeight: 36
                radius: 8
                color: folderBtnMouse.pressed
                       ? Theme.bgActive
                       : (folderBtnMouse.containsMouse ? Theme.bgHover : Theme.bg4)
                border.color: Theme.border2
                border.width: 1

                RowLayout {
                    anchors.centerIn: parent
                    spacing: 6
                    Icon { glyph: Icons.folderOpen; size: 13; color: Theme.textPrimary }
                    Text {
                        text: localeManager.strings.completion_dialog.open_folder_button
                        color: Theme.textPrimary
                        font.pixelSize: 12
                        font.bold: true
                    }
                }

                MouseArea {
                    id: folderBtnMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        root.openedFolder()
                        if (typeof appBackend !== "undefined" && appBackend.openProjectFolder) {
                            appBackend.openProjectFolder()
                        }
                    }
                }
            }

            Item { Layout.fillWidth: true }

            // OK / Close Button
            Rectangle {
                implicitWidth: 100
                implicitHeight: 36
                radius: 8
                color: okBtnMouse.pressed
                       ? Theme.accentDark
                       : (okBtnMouse.containsMouse ? Qt.lighter(Theme.accent, 1.1) : Theme.accent)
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
                    onClicked: root.close()
                }
            }
        }
    }
}
