import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Controls.Material 2.15
import QtQuick.Layouts 1.15
import "../js/I18n.js" as I18n
import "../components"

Item {
    id: root
    property var themeObj: null
    property var t: themeObj

    // ---- Reusable Card ----
    component AppCard: Rectangle {
        color: Theme.bg3
        border.color: Theme.border1
        border.width: 1; radius: 12
    }

    // ---- Toggle Row ----
    component ToggleRow: RowLayout {
        id: toggleRowComp
        property string label: ""
        property string desc: ""
        property bool checked: false
        signal toggled(bool val)
        spacing: Theme.spaceMD; Layout.fillWidth: true
        ColumnLayout {
            Layout.fillWidth: true; spacing: 2
            Text { text: toggleRowComp.label; font.pixelSize: Theme.fontSizeMD; color: Theme.textPrimary }
            Text { text: toggleRowComp.desc; font.pixelSize: 11; color: Theme.textSecondary; opacity: 0.85; visible: text.length > 0 }
        }
        Rectangle {
            width: 42; height: 24; radius: 12
            color: toggleRowComp.checked ? Theme.accent : Theme.bg4
            border.color: toggleRowComp.checked ? "transparent" : Theme.border2; border.width: 1
            Behavior on color { ColorAnimation { duration: Theme.animFast } }
            Rectangle {
                width: 18; height: 18; radius: 9; anchors.verticalCenter: parent.verticalCenter
                x: toggleRowComp.checked ? parent.width - width - 3 : 3
                color: toggleRowComp.checked ? Theme.white : Theme.textMuted
                Behavior on x     { NumberAnimation { duration: Theme.animFast; easing.type: Easing.OutQuad } }
                Behavior on color { ColorAnimation   { duration: Theme.animFast } }
            }
            MouseArea {
                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                onClicked: { toggleRowComp.checked = !toggleRowComp.checked; toggleRowComp.toggled(toggleRowComp.checked) }
            }
        }
    }

    // ---- File Picker Row ----
    component FilePicker: RowLayout {
        id: fpRow
        property string placeholder: "Select a file..."
        property string value: ""
        property string buttonLabel: "Browse..."
        signal browse()
        spacing: 10; Layout.fillWidth: true

        Rectangle {
            Layout.fillWidth: true; height: 36; radius: 8
            color: Theme.bg4
            border.color: Theme.border2; border.width: 1
            RowLayout {
                anchors { fill: parent; leftMargin: 12; rightMargin: 8 }
                spacing: 8
                Text {
                    id: fpIcon
                    text: fpRow.value ? Icons.fileJson : Icons.folder
                    font.family: Icons.family
                    color: Theme.textSecondary
                    font.pixelSize: Theme.fontSizeMD; Layout.alignment: Qt.AlignVCenter
                }
                Text {
                    text: fpRow.value ? fpRow.value.split(/[/\\]/).pop() : fpRow.placeholder
                    font.pixelSize: Theme.fontSizeSM
                    color: fpRow.value ? Theme.textPrimary : Theme.textMuted
                    elide: Text.ElideLeft; Layout.fillWidth: true
                }
            }
        }
        Rectangle {
            implicitWidth: browseText.implicitWidth + 24; implicitHeight: 36; radius: 8
            color: browseMouse.pressed ? Theme.bg4 : (browseMouse.containsMouse ? Theme.bgHover : "transparent")
            border.color: Theme.border2; border.width: 1
            Behavior on color { ColorAnimation { duration: 120 } }
            Text { id: browseText; anchors.centerIn: parent; text: fpRow.buttonLabel; font.pixelSize: Theme.fontSizeSM; color: Theme.textSecondary }
            MouseArea {
                id: browseMouse; anchors.fill: parent; hoverEnabled: true
                cursorShape: Qt.PointingHandCursor; onClicked: fpRow.browse()
            }
        }
    }

    // =========================================================
    ScrollView {
        id: scrollView
        anchors.fill: parent; contentWidth: availableWidth; clip: true

        ColumnLayout {
            width: scrollView.availableWidth; spacing: 0

            // Header
            Rectangle {
                Layout.fillWidth: true; implicitHeight: 68
                color: Theme.bg2
                Rectangle { width: parent.width; height: 1; anchors.bottom: parent.bottom; color: Theme.border1 }
                RowLayout {
                    anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
                    ColumnLayout {
                        spacing: 2
                        Text { text: localeManager.strings.data.header_title; font.pixelSize: 20; font.bold: true; color: Theme.textPrimary }
                        Text { text: localeManager.strings.data.header_subtitle; font.pixelSize: Theme.fontSizeSM; color: Theme.textMuted }
                    }
                    Item { Layout.fillWidth: true }
                    // Telemetry Pill Badge
                    Rectangle {
                        implicitHeight: 28
                        implicitWidth: teleTxt.implicitWidth + 24
                        radius: 14
                        color: appBackend.projectPath ? Theme.alpha(Theme.accent, 0.12) : Theme.overlayHover
                        border.color: appBackend.projectPath ? Theme.alpha(Theme.accent, 0.3) : Theme.border1
                        border.width: 1

                        RowLayout {
                            anchors.centerIn: parent
                            spacing: 8
                            Rectangle {
                                width: 7; height: 7; radius: 3.5
                                color: appBackend.projectPath ? Theme.accentLight : Theme.textMuted
                            }
                            Text {
                                id: teleTxt
                                text: appBackend.projectPath ?
                                      (editorBackend.totalProjectCount > 0 ?
                                       I18n.format(localeManager.strings.data.telemetry_loaded, {count: editorBackend.totalProjectCount}) :
                                       (appBackend.detectedEngine.length > 0 ? (appBackend.detectedEngine) : (appBackend.projectPath.split(/[/\\]/).pop() || ""))) :
                                      localeManager.strings.data.telemetry_none
                                font.pixelSize: Theme.fontSizeSM
                                color: appBackend.projectPath ? Theme.textPrimary : Theme.textMuted
                            }
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true; Layout.margins: 28; spacing: Theme.spaceLG

                // ===== CARD: Export Sidecar =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: exportCol.implicitHeight + 40
                    ColumnLayout {
                        id: exportCol; anchors { fill: parent; margins: 20 }
                        spacing: 14
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.accent }
                            Text { text: localeManager.strings.data.export_card_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                            Item { Layout.fillWidth: true }
                            // Format badge
                            Rectangle {
                                implicitHeight: 20; radius: Theme.radiusMD; implicitWidth: fmtTxt.implicitWidth + 14
                                color: Theme.alpha(Theme.accent, 0.12); border.color: Theme.alpha(Theme.accent, 0.3); border.width: 1
                                Text { id: fmtTxt; anchors.centerIn: parent; text: localeManager.strings.data.format_csv_json_po; font.pixelSize: 9; color: Theme.accentLight }
                            }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                        FilePicker {
                            placeholder: localeManager.strings.data.export_path_placeholder
                            value: settingsBackend.exportPath
                            buttonLabel: localeManager.strings.data.save_as_button
                            onBrowse: {
                                var p = appBackend.selectExportFile()
                                if (p) settingsBackend.exportPath = p
                            }
                        }

                        ToggleRow {
                            label: localeManager.strings.data.export_only_label
                            desc: localeManager.strings.data.export_only_desc
                            checked: settingsBackend.exportOnly
                            onToggled: (val) => { settingsBackend.exportOnly = val }
                        }
                        ToggleRow {
                            label: localeManager.strings.data.export_distinct_label
                            desc: localeManager.strings.data.export_distinct_desc
                            checked: settingsBackend.exportDistinct
                            onToggled: (val) => { settingsBackend.exportDistinct = val }
                        }
                    }
                }

                // ===== CARD: Import Sidecar =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: importCol.implicitHeight + 40
                    ColumnLayout {
                        id: importCol; anchors { fill: parent; margins: 20 }
                        spacing: 14
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.success }
                            Text { text: localeManager.strings.data.import_card_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                            Item { Layout.fillWidth: true }
                            Rectangle {
                                implicitHeight: 20; radius: Theme.radiusMD; implicitWidth: impFmtTxt.implicitWidth + 14
                                color: Theme.alpha(Theme.statusSuccess, 0.10); border.color: Theme.alpha(Theme.statusSuccess, 0.25); border.width: 1
                                Text { id: impFmtTxt; anchors.centerIn: parent; text: localeManager.strings.data.format_csv_json_po; font.pixelSize: 9; color: Theme.success }
                            }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                        Text {
                            text: localeManager.strings.data.import_desc
                            font.pixelSize: Theme.fontSizeSM; color: Theme.textMuted
                            wrapMode: Text.Wrap; Layout.fillWidth: true
                        }

                        FilePicker {
                            placeholder: localeManager.strings.data.import_path_placeholder
                            value: settingsBackend.importPath
                            buttonLabel: localeManager.strings.data.browse_button
                            onBrowse: {
                                var p = appBackend.selectImportFile()
                                if (p) settingsBackend.importPath = p
                            }
                        }
                    }
                }

                // ===== CARD: Glossary Manager =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: glossaryCol.implicitHeight + 40
                    ColumnLayout {
                        id: glossaryCol; anchors { fill: parent; margins: 20 }
                        spacing: 14
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.warning }
                            Text { text: localeManager.strings.data.glossary_card_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                            Item { Layout.fillWidth: true }
                            Rectangle {
                                implicitHeight: 20; radius: Theme.radiusMD; implicitWidth: glossFmtTxt.implicitWidth + 14
                                color: Theme.alpha(Theme.statusWarning, 0.08); border.color: Theme.alpha(Theme.statusWarning, 0.25); border.width: 1
                                Text { id: glossFmtTxt; anchors.centerIn: parent; text: localeManager.strings.data.glossary_format_badge; font.pixelSize: 9; color: Theme.warning }
                            }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                        Text {
                            text: localeManager.strings.data.glossary_desc
                            font.pixelSize: Theme.fontSizeSM; color: Theme.textMuted
                            wrapMode: Text.Wrap; Layout.fillWidth: true
                        }

                        ToggleRow {
                            label: localeManager.strings.data.use_glossary_label
                            desc: localeManager.strings.data.use_glossary_desc
                            checked: settingsBackend.useGlossary
                            onToggled: (val) => { settingsBackend.useGlossary = val }
                        }

                        FilePicker {
                            placeholder: localeManager.strings.data.glossary_path_placeholder
                            value: settingsBackend.glossaryPath
                            buttonLabel: localeManager.strings.data.browse_button
                            onBrowse: appBackend.selectGlossaryFile()
                        }
                    }
                }

                Item { height: 20 }
            }
        }
    }
}
