import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Controls.Material 2.15
import QtQuick.Layouts 1.15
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

    // ---- Input Field ----
    component InputField: ColumnLayout {
        id: inputComp
        property string label: ""
        property string text: ""
        property string placeholder: ""
        property bool isPassword: false
        signal editingFinished(string newText)
        spacing: Theme.spaceXS
        Layout.fillWidth: true

        Text {
            text: inputComp.label
            font.pixelSize: 11
            font.bold: true
            color: Theme.textSecondary
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 34
            radius: 8
            color: Theme.bg4
            border.color: txtInput.activeFocus ? Theme.accent : Theme.border2
            border.width: 1

            TextField {
                id: txtInput
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                text: inputComp.text
                echoMode: inputComp.isPassword ? TextInput.Password : TextInput.Normal
                leftPadding: 2; rightPadding: 2
                color: Theme.textPrimary
                font.pixelSize: Theme.fontSizeSM
                background: Item {}
                onEditingFinished: inputComp.editingFinished(text)
                // Own placeholder: Material's floating one overlaps the value.
                Label {
                    anchors.left: parent.left; anchors.leftMargin: 2
                    anchors.verticalCenter: parent.verticalCenter
                    visible: txtInput.text.length === 0
                    text: inputComp.placeholder
                    color: Theme.textMuted; font.pixelSize: Theme.fontSizeSM
                    elide: Text.ElideRight
                    width: parent.width - 4
                }
            }
        }
    }

    // ---- Styled Slider Row ----
    component StyledSlider: RowLayout {
        id: sliderRow
        property string label: ""
        property real from: 0; property real to: 100; property real step: 1
        property real value: 0
        property string unit: ""
        signal moved(real val)
        spacing: 16; Layout.fillWidth: true

        Text {
            text: sliderRow.label
            font.pixelSize: Theme.fontSizeMD; font.bold: true; color: Theme.textPrimary
            Layout.preferredWidth: 230
        }
        Slider {
            Layout.preferredWidth: 260
            from: sliderRow.from; to: sliderRow.to; stepSize: sliderRow.step
            value: sliderRow.value
            Material.theme: Material.Dark; Material.accent: Theme.accent
            onMoved: sliderRow.moved(value)
        }
        Rectangle {
            implicitWidth: 68; implicitHeight: 28; radius: 6
            color: Theme.bg4
            border.color: Theme.border2; border.width: 1
            Text {
                anchors.centerIn: parent
                text: Math.round(sliderRow.value) + (sliderRow.unit ? (" " + sliderRow.unit) : "")
                font.pixelSize: 12; font.bold: true
                color: Theme.accentLight
            }
        }
        Item { Layout.fillWidth: true }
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
            Text { Layout.fillWidth: true; text: toggleRowComp.label; font.pixelSize: Theme.fontSizeMD; color: Theme.textPrimary }
            Text { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: toggleRowComp.desc; font.pixelSize: 11; color: Theme.textSecondary; opacity: 0.85; visible: text.length > 0 }
        }

        Rectangle {
            width: 42; height: 24; radius: 12
            color: toggleRowComp.checked ? Theme.accent : Theme.bg4
            border.color: toggleRowComp.checked ? "transparent" : Theme.border2
            border.width: 1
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

    // ---- Styled ComboBox (mirrors HomeTab.qml's StyledCombo) ----
    component StyledCombo: ComboBox {
        id: styledCombo
        Material.theme: Material.Dark
        implicitHeight: 36
        background: Rectangle {
            color: styledCombo.popup.visible ? Theme.bg4 : (styledCombo.hovered ? Theme.bgHover : Theme.bg4)
            border.color: styledCombo.popup.visible ? Theme.accent : Theme.border2
            border.width: 1; radius: 8
            Behavior on color { ColorAnimation { duration: Theme.animFast } }
            Behavior on border.color { ColorAnimation { duration: Theme.animFast } }
        }
        contentItem: Text {
            leftPadding: 12; rightPadding: styledCombo.indicator.width + 8
            text: styledCombo.displayText; color: Theme.textPrimary
            font.pixelSize: Theme.fontSizeMD; verticalAlignment: Text.AlignVCenter
        }
        indicator: Text {
            x: styledCombo.width - width - 10; y: (styledCombo.height - height) / 2
            text: "▾"; color: Theme.textSecondary; font.pixelSize: 11
            rotation: styledCombo.popup.visible ? 180 : 0
            Behavior on rotation { NumberAnimation { duration: 150 } }
        }
        popup: Popup {
            y: styledCombo.height + 4; width: styledCombo.width
            implicitHeight: contentItem.implicitHeight; padding: 4
            background: Rectangle {
                color: Theme.bg3; border.color: Theme.border2
                border.width: 1; radius: Theme.radiusMD
            }
            contentItem: ListView {
                clip: true; implicitHeight: Math.min(contentHeight, 280)
                model: styledCombo.delegateModel
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            }
        }
        delegate: ItemDelegate {
            width: styledCombo.width - 8
            highlighted: styledCombo.highlightedIndex === index
            contentItem: Text {
                text: modelData; font.pixelSize: Theme.fontSizeMD; leftPadding: 8
                color: highlighted ? Theme.textPrimary : Theme.textSecondary
                verticalAlignment: Text.AlignVCenter
            }
            background: Rectangle {
                color: highlighted ? Theme.accentGlow : "transparent"; radius: Theme.radiusSM
            }
        }
    }

    readonly property var uiLangList: localeManager.availableLanguages()
    readonly property var uiLangCodes: root.uiLangList.map(function(l) { return l.code })
    readonly property var uiLangNames: root.uiLangList.map(function(l) { return l.name })
    function uiLangCodeToIndex(code) {
        for (var i = 0; i < root.uiLangCodes.length; i++)
            if (root.uiLangCodes[i] === code) return i
        return 0
    }

    // =========================================================
    ScrollView {
        id: scrollView
        anchors.fill: parent
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scrollView.availableWidth
            spacing: 0

            // Header
            Rectangle {
                Layout.fillWidth: true; implicitHeight: 68
                color: Theme.bg2
                Rectangle { width: parent.width; height: 1; anchors.bottom: parent.bottom; color: Theme.border1 }
                RowLayout {
                    anchors { fill: parent; leftMargin: 28 }
                    Text { text: localeManager.strings.settings.title; font.pixelSize: 20; font.bold: true; color: Theme.textPrimary }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true; Layout.margins: 28; spacing: Theme.spaceLG

                // ===== CARD: Interface Language =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: langCardCol.implicitHeight + 36
                    ColumnLayout {
                        id: langCardCol
                        anchors { fill: parent; margins: 20 }
                        spacing: 14
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.accent }
                            Text { text: localeManager.strings.settings.ui_language_card_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 16
                            Text {
                                text: localeManager.strings.settings.ui_language_desc
                                font.pixelSize: Theme.fontSizeSM; color: Theme.textSecondary
                                wrapMode: Text.WordWrap; Layout.fillWidth: true
                            }
                            StyledCombo {
                                id: uiLangCombo
                                Layout.preferredWidth: 260
                                model: root.uiLangNames
                                currentIndex: root.uiLangCodeToIndex(localeManager.currentLanguage)
                                onActivated: (index) => { localeManager.setLanguage(root.uiLangCodes[index]) }
                            }
                        }
                    }
                }

                // ===== CARD: Appearance (theme + accent color) =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: appearanceCol.implicitHeight + 40
                    ColumnLayout {
                        id: appearanceCol
                        anchors { fill: parent; margins: 20 }
                        spacing: 14
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.accent }
                            Text { text: localeManager.strings.settings.appearance_card_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.borderCard }
                        Text {
                            text: localeManager.strings.settings.appearance_desc
                            font.pixelSize: Theme.fontSizeSM; color: Theme.textSecondary
                            wrapMode: Text.WordWrap; Layout.fillWidth: true
                        }

                        // Theme: dark / light
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 16
                            Text {
                                text: localeManager.strings.settings.theme_label
                                font.pixelSize: Theme.fontSizeMD; color: Theme.textPrimary
                                Layout.preferredWidth: 140
                            }
                            Repeater {
                                model: [
                                    { id: "obsidian", label: localeManager.strings.settings.theme_dark },
                                    { id: "daylight", label: localeManager.strings.settings.theme_light }
                                ]
                                delegate: Button {
                                    id: themeBtn
                                    readonly property bool selected: settingsBackend.themeMode === modelData.id
                                    implicitWidth: Math.max(96, themeLabel.implicitWidth + 32)
                                    implicitHeight: 34
                                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
                                    padding: 0
                                    Accessible.name: modelData.label
                                    onClicked: settingsBackend.themeMode = modelData.id
                                    background: Rectangle {
                                        radius: Theme.radiusControl
                                        color: themeBtn.selected ? Theme.accentSubtle : (themeBtn.hovered ? Theme.surfaceHover : Theme.surfaceControl)
                                        border.color: themeBtn.selected ? Theme.accentBorder : (themeBtn.visualFocus ? Theme.borderFocus : Theme.borderControl)
                                        border.width: 1
                                        Behavior on color { ColorAnimation { duration: Theme.animFast } }
                                    }
                                    contentItem: Text {
                                        id: themeLabel
                                        text: modelData.label
                                        textFormat: Text.PlainText
                                        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: Theme.fontSizeMD
                                        font.weight: themeBtn.selected ? Font.DemiBold : Font.Normal
                                        color: themeBtn.selected ? Theme.accentHover : Theme.textPrimary
                                    }
                                }
                            }
                            Item { Layout.fillWidth: true }
                        }

                        // Accent color: four presets
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 16
                            Text {
                                text: localeManager.strings.settings.accent_label
                                font.pixelSize: Theme.fontSizeMD; color: Theme.textPrimary
                                Layout.preferredWidth: 140
                            }
                            Repeater {
                                model: [
                                    { id: "cyan_teal", color: Theme.presetCyan,    label: localeManager.strings.settings.accent_cyan_teal },
                                    { id: "emerald",   color: Theme.presetEmerald, label: localeManager.strings.settings.accent_emerald },
                                    { id: "indigo",    color: Theme.presetIndigo,  label: localeManager.strings.settings.accent_indigo },
                                    { id: "amber",     color: Theme.presetAmber,   label: localeManager.strings.settings.accent_amber }
                                ]
                                delegate: Button {
                                    id: accentBtn
                                    readonly property bool selected: settingsBackend.accentPreset === modelData.id
                                    implicitWidth: 34; implicitHeight: 34
                                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
                                    padding: 0
                                    Accessible.name: modelData.label
                                    ToolTip.visible: hovered
                                    ToolTip.text: modelData.label
                                    onClicked: settingsBackend.accentPreset = modelData.id
                                    // The swatch lives inside the ring so both always share one centre.
                                    background: Rectangle {
                                        radius: width / 2
                                        color: "transparent"
                                        border.color: accentBtn.selected ? Theme.textPrimary : (accentBtn.visualFocus ? Theme.borderFocus : "transparent")
                                        border.width: 2
                                        Rectangle {
                                            anchors.centerIn: parent
                                            width: 20; height: 20; radius: 10
                                            color: modelData.color
                                            scale: accentBtn.hovered ? 1.12 : 1.0
                                            Behavior on scale { NumberAnimation { duration: Theme.animFast } }
                                        }
                                    }
                                    contentItem: Item {}
                                }
                            }
                            Item { Layout.fillWidth: true }
                        }
                    }
                }

                // ===== CARD: Engine & Performance =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: engCardCol.implicitHeight + 40
                    ColumnLayout {
                        id: engCardCol
                        anchors { fill: parent; margins: 20 }
                        spacing: Theme.spaceLG
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.accent }
                            Text { text: localeManager.strings.settings.card_engine_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }
                        StyledSlider {
                            label: localeManager.strings.settings.batch_size_label; from: 1; to: 100; step: 1
                            value: settingsBackend.batchSize
                            onMoved: (val) => { settingsBackend.batchSize = Math.round(val) }
                        }
                        StyledSlider {
                            label: localeManager.strings.settings.concurrent_requests_label; from: 1; to: 20; step: 1
                            value: settingsBackend.concurrentRequests
                            onMoved: (val) => { settingsBackend.concurrentRequests = Math.round(val) }
                        }
                        ToggleRow {
                            Layout.fillWidth: true
                            label: localeManager.strings.settings.multi_endpoint_label
                            desc: localeManager.strings.settings.multi_endpoint_desc
                            checked: settingsBackend.useMultiEndpoint
                            onToggled: (val) => { settingsBackend.useMultiEndpoint = val }
                        }
                        ToggleRow {
                            Layout.fillWidth: true
                            label: localeManager.strings.settings.lingva_fallback_label
                            desc: localeManager.strings.settings.lingva_fallback_desc
                            checked: settingsBackend.enableLingvaFallback
                            onToggled: (val) => { settingsBackend.enableLingvaFallback = val }
                        }
                    }
                }

                // ===== CARD: AI & Provider Credentials =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: aiCardCol.implicitHeight + 40
                    ColumnLayout {
                        id: aiCardCol
                        anchors { fill: parent; margins: 20 }
                        spacing: Theme.spaceLG
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.accentLight }
                            Text { text: localeManager.strings.settings.card_ai_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                        // OpenAI / DeepSeek
                        Text { text: localeManager.strings.settings.section_openai; font.pixelSize: Theme.fontSizeSM; font.bold: true; color: Theme.accentLight }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.spaceMD
                            InputField {
                                label: localeManager.strings.settings.api_key_label
                                text: settingsBackend.openaiApiKey
                                placeholder: "sk-..."
                                isPassword: true
                                onEditingFinished: (newText) => { settingsBackend.openaiApiKey = newText }
                            }
                            InputField {
                                label: localeManager.strings.settings.model_name_label
                                text: settingsBackend.openaiModel
                                placeholder: "gpt-4o-mini"
                                onEditingFinished: (newText) => { settingsBackend.openaiModel = newText }
                            }
                        }
                        InputField {
                            label: localeManager.strings.settings.openai_base_url_label
                            text: settingsBackend.openaiBaseUrl
                            placeholder: "https://api.openai.com/v1"
                            onEditingFinished: (newText) => { settingsBackend.openaiBaseUrl = newText }
                        }

                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                        // Google Gemini
                        Text { text: localeManager.strings.settings.section_gemini; font.pixelSize: Theme.fontSizeSM; font.bold: true; color: Theme.accentLight }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.spaceMD
                            InputField {
                                label: localeManager.strings.settings.api_key_label
                                text: settingsBackend.geminiApiKey
                                placeholder: "AIzaSy..."
                                isPassword: true
                                onEditingFinished: (newText) => { settingsBackend.geminiApiKey = newText }
                            }
                            InputField {
                                label: localeManager.strings.settings.model_name_label
                                text: settingsBackend.geminiModel
                                placeholder: "gemini-2.0-flash"
                                onEditingFinished: (newText) => { settingsBackend.geminiModel = newText }
                            }
                        }

                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                        // Local LLM
                        Text { text: "Hy-MT2 (Local)"; font.pixelSize: Theme.fontSizeSM; font.bold: true; color: Theme.accentLight }
                        Component.onCompleted: settingsBackend.refreshHyMt2Models()
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.spaceMD
                            InputField {
                                label: localeManager.strings.settings.base_url_label
                                text: settingsBackend.hyMt2Url
                                placeholder: "http://127.0.0.1:1234/v1"
                                onEditingFinished: (newText) => { settingsBackend.hyMt2Url = newText }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10
                            StyledCombo {
                                Layout.fillWidth: true
                                model: [localeManager.strings.settings.model_name_label].concat(settingsBackend.hyMt2Models)
                                currentIndex: settingsBackend.hyMt2Models.indexOf(settingsBackend.hyMt2Model) + 1
                                onActivated: (index) => { settingsBackend.hyMt2Model = index > 0 ? settingsBackend.hyMt2Models[index - 1] : "" }
                            }
                            Button { text: "↻"; onClicked: settingsBackend.refreshHyMt2Models() }
                            Text { text: settingsBackend.hyMt2ModelStatus; color: Theme.textSecondary; font.pixelSize: 11 }
                        }
                        StyledSlider {
                            label: "Hy-MT2 workers"; from: 1; to: 8; step: 1
                            value: settingsBackend.hyMt2Workers
                            onMoved: (val) => { settingsBackend.hyMt2Workers = Math.round(val) }
                        }
                        InputField {
                            label: "Çeviri üslubu / Translation style"
                            text: settingsBackend.hyMt2Style
                            placeholder: "Örn: doğal, tutarlı ve fantastik RPG dili"
                            onEditingFinished: (newText) => { settingsBackend.hyMt2Style = newText }
                        }

                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                        // Local LLM
                        Text { text: localeManager.strings.settings.section_local_llm; font.pixelSize: Theme.fontSizeSM; font.bold: true; color: Theme.accentLight }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.spaceMD
                            InputField {
                                label: localeManager.strings.settings.base_url_label
                                text: settingsBackend.localLlmUrl
                                placeholder: "http://localhost:11434/v1"
                                onEditingFinished: (newText) => { settingsBackend.localLlmUrl = newText }
                            }
                            InputField {
                                label: localeManager.strings.settings.model_name_label
                                text: settingsBackend.localLlmModel
                                placeholder: "llama3"
                                onEditingFinished: (newText) => { settingsBackend.localLlmModel = newText }
                            }
                        }

                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }

                        // DeepL & LibreTranslate
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.spaceLG
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: Theme.spaceSM
                                Text { text: localeManager.strings.settings.section_deepl; font.pixelSize: Theme.fontSizeSM; font.bold: true; color: Theme.accentLight }
                                InputField {
                                    label: localeManager.strings.settings.api_key_label
                                    text: settingsBackend.deeplApiKey
                                    placeholder: "xxxxxxxx-xxxx-..."
                                    isPassword: true
                                    onEditingFinished: (newText) => { settingsBackend.deeplApiKey = newText }
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: Theme.spaceSM
                                Text { text: localeManager.strings.settings.section_libretranslate; font.pixelSize: Theme.fontSizeSM; font.bold: true; color: Theme.accentLight }
                                InputField {
                                    label: localeManager.strings.settings.server_url_label
                                    text: settingsBackend.libretranslateUrl
                                    placeholder: "http://localhost:5000"
                                    onEditingFinished: (newText) => { settingsBackend.libretranslateUrl = newText }
                                }
                            }
                        }
                    }
                }

                // ===== CARD: Format & Protection =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: fmtCardCol.implicitHeight + 40
                    ColumnLayout {
                        id: fmtCardCol
                        anchors { fill: parent; margins: 20 }
                        spacing: Theme.spaceLG
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.success }
                            Text { text: localeManager.strings.settings.card_format_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }
                        ToggleRow {
                            Layout.fillWidth: true
                            label: localeManager.strings.settings.auto_wordwrap_label
                            desc: localeManager.strings.settings.auto_wordwrap_desc
                            checked: settingsBackend.autoWordwrap
                            onToggled: (val) => { settingsBackend.autoWordwrap = val }
                        }
                        StyledSlider {
                            label: localeManager.strings.settings.standard_dialogue_limit_label; from: 25; to: 80; step: 1
                            value: settingsBackend.wordwrapLimitStandard
                            onMoved: (val) => { settingsBackend.wordwrapLimitStandard = Math.round(val) }
                        }
                        ToggleRow {
                            Layout.fillWidth: true
                            label: localeManager.strings.settings.translate_notes_label
                            desc: localeManager.strings.settings.translate_notes_desc
                            checked: settingsBackend.translateNotes
                            onToggled: (val) => { settingsBackend.translateNotes = val }
                        }
                        ToggleRow {
                            Layout.fillWidth: true
                            label: localeManager.strings.settings.plugin_js_ui_label
                            desc: localeManager.strings.settings.plugin_js_ui_desc
                            checked: settingsBackend.pluginJsUiExtraction
                            onToggled: (val) => { settingsBackend.pluginJsUiExtraction = val }
                        }
                    }
                }

                // ===== CARD: Safety & Cache =====
                AppCard {
                    Layout.fillWidth: true
                    implicitHeight: safeCardCol.implicitHeight + 40
                    ColumnLayout {
                        id: safeCardCol
                        anchors { fill: parent; margins: 20 }
                        spacing: Theme.spaceLG
                        RowLayout {
                            spacing: Theme.spaceSM
                            Rectangle { width: 4; height: 16; radius: 2; color: Theme.warning }
                            Text { text: localeManager.strings.settings.card_safety_title; font.pixelSize: 14; font.bold: true; color: Theme.textPrimary }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border1 }
                        ToggleRow {
                            Layout.fillWidth: true
                            label: localeManager.strings.settings.backup_label
                            desc: localeManager.strings.settings.backup_desc
                            checked: settingsBackend.backupEnabled
                            onToggled: (val) => { settingsBackend.backupEnabled = val }
                        }
                        ToggleRow {
                            Layout.fillWidth: true
                            label: localeManager.strings.settings.cache_label
                            desc: localeManager.strings.settings.cache_desc
                            checked: settingsBackend.useCache
                            onToggled: (val) => { settingsBackend.useCache = val }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            Item { Layout.fillWidth: true }
                            Rectangle {
                                implicitWidth: 160; implicitHeight: 34; radius: 8
                                color: clearMouse.pressed ? Theme.alpha(Theme.statusDanger, 0.25) : (clearMouse.containsMouse ? Theme.alpha(Theme.statusDanger, 0.15) : Theme.alpha(Theme.statusDanger, 0.08))
                                border.color: Theme.alpha(Theme.statusDanger, 0.4); border.width: 1
                                Behavior on color { ColorAnimation { duration: 130 } }
                                Text { anchors.centerIn: parent; text: localeManager.strings.settings.clear_cache_button; font.pixelSize: Theme.fontSizeSM; color: Theme.danger }
                                MouseArea {
                                    id: clearMouse; anchors.fill: parent; hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor; onClicked: appBackend.clearCache()
                                }
                            }
                        }
                    }
                }

                Item { height: 20 }
            }
        }
    }
}
