import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../components"

Item {
    id: root
    property var themeObj: null
    property var t: themeObj

    Item {
        anchors.centerIn: parent
        width: Math.min(parent.width - 80, 640)
        implicitHeight: mainCol.implicitHeight

        ColumnLayout {
            id: mainCol
            anchors.fill: parent
            spacing: 20

            // === Hero Card ===
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: heroCol.implicitHeight + 48
                radius: 16
                color: Theme.bg3
                border.color: Theme.border1
                border.width: 1

                // Top gradient stripe
                Rectangle {
                    width: parent.width; height: 3; radius: 1.5
                    anchors.top: parent.top; anchors.topMargin: 0
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: Theme.accentDark }
                        GradientStop { position: 0.5; color: Theme.accent }
                        GradientStop { position: 1.0; color: Theme.accentLight }
                    }
                }

                ColumnLayout {
                    id: heroCol
                    anchors { fill: parent; margins: 24; topMargin: 28 }
                    spacing: 14

                    // Icon + Title row
                    RowLayout {
                        spacing: Theme.spaceLG

                        Item {
                            width: 64; height: 64

                            // Ambient glow behind logo
                            Rectangle {
                                anchors.centerIn: parent
                                width: 64; height: 64
                                radius: 16
                                color: Theme.alpha(Theme.accent, 0.08)
                                border.color: Theme.alpha(Theme.accent, 0.25)
                                border.width: 1
                            }

                            Image {
                                anchors.centerIn: parent
                                width: 64; height: 64
                                source: appBackend.appIconUrl
                                fillMode: Image.PreserveAspectFit
                                mipmap: true
                                visible: appBackend.appIconUrl.length > 0
                                asynchronous: true
                                sourceSize.width: 128
                                sourceSize.height: 128
                            }

                            Text {
                                anchors.centerIn: parent
                                text: Icons.zap
                                font.family: Icons.family
                                color: Theme.accent
                                font.pixelSize: 32
                                visible: appBackend.appIconUrl.length === 0
                            }
                        }

                        ColumnLayout {
                            spacing: 5

                            RowLayout {
                                spacing: 4
                                Text {
                                    text: "RPGM"
                                    font.pixelSize: 26
                                    font.bold: true
                                    font.letterSpacing: 0.5
                                    color: Theme.textPrimary
                                }
                                Text {
                                    text: "Localizer"
                                    font.pixelSize: 26
                                    font.bold: true
                                    font.letterSpacing: 0.5
                                    color: Theme.accentLight
                                }
                            }

                            RowLayout {
                                spacing: 8

                                Rectangle {
                                    height: 20
                                    width: aboutVersionText.implicitWidth + 12
                                    radius: 10
                                    color: Theme.alpha(Theme.accent, 0.16)
                                    border.color: Theme.alpha(Theme.accent, 0.35)
                                    border.width: 1

                                    Text {
                                        id: aboutVersionText
                                        anchors.centerIn: parent
                                        text: appBackend.appVersion
                                        font.pixelSize: 11
                                        font.bold: true
                                        color: Theme.accentLight
                                    }
                                }

                                Text {
                                    text: localeManager.strings.about.tagline
                                    font.pixelSize: Theme.fontSizeMD
                                    color: Theme.textMuted
                                }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                    Text {
                        Layout.fillWidth: true
                        text: localeManager.strings.about.description
                        font.pixelSize: Theme.fontSizeMD
                        color: Theme.textSecondary
                        wrapMode: Text.Wrap
                    }

                    // Tag row
                    RowLayout {
                        spacing: Theme.spaceSM
                        Repeater {
                            model: [
                                localeManager.strings.about.tag_python,
                                localeManager.strings.about.tag_pyqt,
                                localeManager.strings.about.tag_segment_safe,
                                localeManager.strings.about.tag_license,
                            ]
                            delegate: Rectangle {
                                implicitHeight: 24; radius: 12
                                implicitWidth: tagLbl.implicitWidth + 16
                                color: Theme.alpha(Theme.accent, 0.10)
                                border.color: Theme.alpha(Theme.accent, 0.25)
                                border.width: 1
                                Text {
                                    id: tagLbl; anchors.centerIn: parent
                                    text: modelData; font.pixelSize: 11
                                    font.bold: true
                                    color: Theme.accentLight
                                }
                            }
                        }
                        Item { Layout.fillWidth: true }
                    }
                }
            }

            // === Support Card ===
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: supportCol.implicitHeight + 36
                radius: 14
                color: Theme.alpha(Theme.accent, 0.05)
                border.color: Theme.alpha(Theme.accent, 0.20)
                border.width: 1

                ColumnLayout {
                    id: supportCol
                    anchors { fill: parent; margins: 20 }
                    spacing: 12

                    RowLayout {
                        spacing: 8
                        Icon { glyph: Icons.heart; size: 16; color: Theme.support }
                        Text { text: localeManager.strings.about.support_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                    }

                    Text {
                        text: localeManager.strings.about.support_desc
                        font.pixelSize: 12; color: Theme.textSecondary
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                    }

                    // Refined Patreon Button
                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        implicitWidth: 260; implicitHeight: 38; radius: Theme.radiusControl
                        color: patrMouse.containsMouse ? Theme.alpha(Theme.support, 0.85) : Theme.support
                        Behavior on color { ColorAnimation { duration: 130 } }

                        RowLayout {
                            anchors.centerIn: parent; spacing: 8
                            Icon { glyph: Icons.heart; size: 14; color: Theme.white }
                            Text { text: localeManager.strings.about.patreon_button; color: Theme.white; font.pixelSize: 13; font.bold: true }
                        }

                        MouseArea {
                            id: patrMouse; anchors.fill: parent
                            hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: appBackend.openUrl("https://patreon.com/Lord0fTurk")
                        }
                    }
                }
            }

            // === Links Row ===
            RowLayout {
                Layout.fillWidth: true; spacing: Theme.spaceMD

                Repeater {
                    model: [
                        { icon: Icons.packageBox, label: localeManager.strings.about.link_github, url: "https://github.com/Lord0fTurk/RPGMLocalizer" },
                        { icon: Icons.bookOpen, label: localeManager.strings.about.link_docs,   url: "https://github.com/Lord0fTurk/RPGMLocalizer/wiki" },
                        { icon: Icons.flag, label: localeManager.strings.about.link_bug,    url: "https://github.com/Lord0fTurk/RPGMLocalizer/issues" },
                    ]
                    delegate: Rectangle {
                        Layout.fillWidth: true; implicitHeight: 44; radius: Theme.radiusMD
                        color: linkMouse.containsMouse ? Theme.bgHover : Theme.bg3
                        border.color: Theme.border2; border.width: 1
                        Behavior on color { ColorAnimation { duration: 130 } }

                        RowLayout {
                            anchors.centerIn: parent; spacing: Theme.spaceSM
                            Icon { glyph: modelData.icon; size: 15; color: Theme.textSecondary }
                            Text { text: modelData.label; font.pixelSize: Theme.fontSizeSM; color: Theme.textSecondary }
                        }
                        MouseArea {
                            id: linkMouse; anchors.fill: parent
                            hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: appBackend.openUrl(modelData.url)
                        }
                    }
                }
            }
        }
    }
}
