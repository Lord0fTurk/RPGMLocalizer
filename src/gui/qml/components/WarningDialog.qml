import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Popup {
    id: root
    property var themeObj: null
    property string title: localeManager.strings.warning_dialog.title_default
    property string message: ""
    property string confirmText: localeManager.strings.common.confirm
    property string cancelText: localeManager.strings.common.cancel

    signal confirmed()
    signal cancelled()

    width: 420
    implicitHeight: dlgCol.implicitHeight + 48
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    anchors.centerIn: parent

    background: Rectangle {
        radius: 14
        color: Theme.bg2
        border.color: Theme.border2
        border.width: 1
    }

    ColumnLayout {
        id: dlgCol
        anchors.fill: parent
        anchors.margins: 24
        spacing: 16

        RowLayout {
            spacing: 12
            Layout.fillWidth: true

            Rectangle {
                width: 32
                height: 32
                radius: 16
                color: Theme.alpha(Theme.statusWarning, 0.15)
                Text {
                    anchors.centerIn: parent
                    text: Icons.triangleAlert
                    font.family: Icons.family
                    font.pixelSize: 16
                    color: Theme.statusWarning
                }
            }

            Text {
                text: root.title
                font.pixelSize: 16
                font.bold: true
                color: Theme.textPrimary
                Layout.fillWidth: true
            }
        }

        Text {
            text: root.message
            font.pixelSize: 13
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        Item { height: 4 }

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Item { Layout.fillWidth: true }

            Rectangle {
                implicitWidth: 88
                implicitHeight: 34
                radius: 8
                color: "transparent"
                border.color: Theme.border2
                border.width: 1

                Text {
                    anchors.centerIn: parent
                    text: root.cancelText
                    color: Theme.textSecondary
                    font.pixelSize: 12
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        root.cancelled()
                        root.close()
                    }
                }
            }

            Rectangle {
                implicitWidth: 96
                implicitHeight: 34
                radius: 8
                color: Theme.accent

                Text {
                    anchors.centerIn: parent
                    text: root.confirmText
                    color: Theme.textOnAccent
                    font.pixelSize: 12
                    font.bold: true
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        root.confirmed()
                        root.close()
                    }
                }
            }
        }
    }
}
