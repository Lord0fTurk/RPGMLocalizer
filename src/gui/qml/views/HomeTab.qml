import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Controls.Material 2.15
import QtQuick.Layouts 1.15
import "../components"
import "../js/I18n.js" as I18n

Item {
    id: root
    property var themeObj: null
    property var t: themeObj

    Dialog {
        id: reviewDialog
        objectName: "translationReviewDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: parent ? Math.min(parent.width - 32, 760) : 760
        height: parent ? Math.min(parent.height - 32, 620) : 620
        title: localeManager.strings.home.quality_review_title

        property var selectedRows: []
        readonly property var visibleRows: {
            const query = reviewSearch.text.trim().toLowerCase()
            return appBackend.qualityIssues.map((issue, row) => ({issue: issue, row: row}))
                .filter(entry => [entry.issue.file, entry.issue.key, entry.issue.original, entry.issue.candidate,
                    reviewDialog.reasonText(entry.issue)].some(value => value.toLowerCase().includes(query)))
        }

        function reasonText(issue) {
            if (issue.kind === "unchanged")
                return localeManager.strings.home.quality_unchanged
            if (issue.kind === "save")
                return localeManager.strings.home.quality_save_failed + " · " + issue.reason
            if (issue.kind === "missing")
                return localeManager.strings.home.quality_missing_result
            return issue.reason
        }

        onOpened: {
            selectedRows = []
            reviewSearch.clear()
            reviewSearch.forceActiveFocus()
        }
        Connections {
            target: appBackend
            function onQualityIssuesChanged() { reviewDialog.selectedRows = [] }
        }

        contentItem: ColumnLayout {
            spacing: Theme.spaceSM
            TextField {
                id: reviewSearch
                Layout.fillWidth: true
                placeholderText: localeManager.strings.home.quality_search
            }
            ListView {
                id: reviewList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: reviewDialog.visibleRows
                ScrollBar.vertical: ScrollBar {}
                delegate: RowLayout {
                    id: reviewRow
                    required property var modelData
                    readonly property var issue: modelData.issue
                    width: reviewList.width - Theme.spaceMD
                    spacing: Theme.spaceSM
                    CheckBox {
                        objectName: "translationReviewSelect"
                        Layout.alignment: Qt.AlignTop
                        Accessible.name: reviewRow.issue.key
                        checked: reviewDialog.selectedRows.includes(reviewRow.modelData.row)
                        onToggled: {
                            const row = reviewRow.modelData.row
                            reviewDialog.selectedRows = checked
                                ? reviewDialog.selectedRows.concat([row])
                                : reviewDialog.selectedRows.filter(value => value !== row)
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spaceXS
                        ReviewText {
                            text: reviewRow.issue.file.split(String.fromCharCode(92)).join("/").split("/").slice(-3).join("/")
                                + " · " + reviewRow.issue.key
                            color: Theme.textSecondary
                            font.pixelSize: Theme.fontSizeXS
                        }
                        ReviewText { text: reviewRow.issue.original }
                        ReviewText {
                            text: reviewRow.issue.candidate
                            visible: text.length > 0 && text !== reviewRow.issue.original
                            color: Theme.textSecondary
                        }
                        ReviewText {
                            text: reviewDialog.reasonText(reviewRow.issue)
                            color: Theme.statusWarning
                        }
                        Hairline {}
                    }
                }
            }
            ReviewText {
                visible: reviewList.count === 0
                text: localeManager.strings.home.quality_no_matches
                color: Theme.textSecondary
            }
            Button {
                objectName: "translationReviewRetry"
                Layout.alignment: Qt.AlignRight
                text: localeManager.strings.home.quality_retry_selected
                enabled: !appBackend.isRunning && reviewDialog.selectedRows.length > 0
                onClicked: {
                    appBackend.retrySelectedQualityIssues(reviewDialog.selectedRows.map(row => String(row)))
                    reviewDialog.close()
                }
            }
        }
    }

    Dialog {
        id: patchDiagnostics
        objectName: "patchDiagnosticsDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: parent ? Math.min(parent.width - 32, 640) : 640
        height: parent ? Math.min(parent.height - 32, 360) : 360
        title: localeManager.strings.home.patch_diagnostics
        onOpened: appBackend.refreshPatchDiagnostics()
        contentItem: ColumnLayout {
            ReviewText {
                text: appBackend.patchRuntimeLoaded
                    ? localeManager.strings.home.patch_runtime_loaded
                    : localeManager.strings.home.patch_runtime_pending
                color: appBackend.patchRuntimeLoaded ? Theme.statusSuccess : Theme.textSecondary
            }
            ReviewText {
                visible: appBackend.patchUnmatchedLocales.length > 0
                text: localeManager.strings.home.patch_unmatched_locales
                color: Theme.statusWarning
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                TextArea {
                    readOnly: true
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.Wrap
                    text: appBackend.patchUnmatchedLocales.join(String.fromCharCode(10))
                }
            }
            Button {
                Layout.alignment: Qt.AlignRight
                text: localeManager.strings.home.patch_refresh_diagnostics
                onClicked: appBackend.refreshPatchDiagnostics()
            }
        }
    }

    component ReviewText: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: Theme.textPrimary
    }

    function formatRemaining(seconds) {
        if (seconds < 0) return "—"
        var hours = Math.floor(seconds / 3600)
        var minutes = Math.floor((seconds % 3600) / 60)
        var secs = seconds % 60
        if (hours > 0) return hours + "h " + minutes + "m"
        if (minutes > 0) return minutes + "m " + secs + "s"
        return secs + "s"
    }

    // =========================================================
    // REUSABLE COMPONENTS
    // =========================================================
    component SectionLabel: Text {
        font.pixelSize: Theme.fontSizeXS
        font.bold: true
        font.letterSpacing: 1.0
        color: Theme.textMuted
    }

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

    component AccentButton: Rectangle {
        id: accentBtn
        property string label: "Button"
        property bool enabled_: true
        property bool danger: false   // solid red, used for the Stop action
        signal clicked()
        implicitHeight: 38
        radius: Theme.radiusControl
        opacity: enabled_ ? 1.0 : 0.4
        // Flat fill: the accent is reserved for the one primary action (no gradients).
        color: accentBtn.danger
               ? (abMouse.containsMouse ? Theme.destructiveHover : Theme.destructive)
               : (abMouse.containsMouse ? Theme.accentHover : Theme.accent)
        Behavior on opacity { NumberAnimation { duration: Theme.animFast } }
        Behavior on color { ColorAnimation { duration: Theme.animFast } }
        Text {
            anchors.centerIn: parent; text: accentBtn.label
            color: accentBtn.danger ? Theme.white : Theme.textOnAccent
            font.pixelSize: Theme.fontSizeMD; font.bold: true
        }
        MouseArea {
            id: abMouse; anchors.fill: parent; hoverEnabled: true
            cursorShape: enabled_ ? Qt.PointingHandCursor : Qt.ArrowCursor
            enabled: accentBtn.enabled_
            onClicked: accentBtn.clicked()
        }
    }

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

    component ToggleRow: RowLayout {
        id: toggleRowComp
        property string label: ""
        property string desc: ""
        property bool checked: false
        signal toggled(bool val)
        spacing: Theme.spaceMD; Layout.fillWidth: true
        ColumnLayout {
            Layout.fillWidth: true; spacing: 1
            Text { text: toggleRowComp.label; font.pixelSize: Theme.fontSizeMD; font.weight: Font.Medium; color: Theme.textPrimary }
            Text { text: toggleRowComp.desc; font.pixelSize: Theme.fontSizeSM; color: Theme.textSecondary; visible: text.length > 0; wrapMode: Text.WordWrap; Layout.fillWidth: true }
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

    // =========================================================
    // LAYOUT BUILDING BLOCKS (shared design language with RenLocalizer)
    // =========================================================

    // A row of the form: its label sits on a rail at the left.
    component FieldRow: RowLayout {
        id: fieldRow
        property string label: ""
        default property alias content: fieldBody.data
        Layout.fillWidth: true
        spacing: 0
        Label {
            text: fieldRow.label
            color: Theme.txt2; font.pixelSize: 13
            Layout.preferredWidth: root.wide ? 112 : 96
            Layout.alignment: Qt.AlignTop
            topPadding: 5
            elide: Text.ElideRight
        }
        ColumnLayout { id: fieldBody; Layout.fillWidth: true; spacing: 10 }
    }

    component Hairline: Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.cardBorder }

    // A quiet button: outline, no fill until hovered.
    component QuietButton: Button {
        id: quiet
        property string glyph: ""
        implicitHeight: 34
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        leftPadding: 12; rightPadding: 12; topPadding: 0; bottomPadding: 0
        opacity: enabled ? 1.0 : 0.45
        background: Rectangle {
            radius: Theme.radiusControl
            color: quiet.down ? Theme.cardHover : (quiet.hovered ? Theme.surfaceSubtle : "transparent")
            border.color: quiet.visualFocus ? Theme.accent : Theme.borderControl
            border.width: 1
        }
        contentItem: IconLabel {
            glyph: quiet.glyph
            text: quiet.text
            color: Theme.txt; iconColor: Theme.txt2
            font.pixelSize: 13
        }
    }

    // Small text choices under a language ("Recent"-style shortcuts).
    component QuickPick: Label {
        property bool current: false
        signal picked()
        font.pixelSize: 12
        color: current ? Theme.txt : (pickHover.hovered ? Theme.txt : Theme.txtDim)
        font.weight: current ? Font.DemiBold : Font.Normal
        HoverHandler { id: pickHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: parent.picked() }
    }

    // The language as the one loud element: a large name that opens a searchable list.
    component LangPicker: ColumnLayout {
        id: picker
        property var names: []
        property var codes: []
        property string current: ""
        property var quick: []          // [[code, label], ...]
        signal picked(string code)
        readonly property int currentIndex: Math.max(0, codes.indexOf(current))
        Layout.fillWidth: true
        Layout.preferredWidth: 100
        Layout.minimumWidth: 0
        spacing: 6

        Button {
            id: trigger
            objectName: "langTrigger"
            Layout.fillWidth: true
            implicitHeight: 40
            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
            leftPadding: 0; rightPadding: 0; topPadding: 0; bottomPadding: 0
            enabled: !appBackend.isRunning
            Accessible.name: picker.names[picker.currentIndex] || ""
            onClicked: pickPopup.open()
            background: Rectangle {
                radius: Theme.radiusControl
                color: "transparent"
                border.color: trigger.visualFocus ? Theme.accent : "transparent"
                border.width: 1
            }
            contentItem: RowLayout {
                spacing: 8
                Label {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignLeft
                    text: picker.names[picker.currentIndex] || ""
                    font.pixelSize: 24; font.weight: Font.DemiBold
                    color: trigger.enabled ? Theme.txt : Theme.txt2
                    elide: Text.ElideRight
                }
                Text {
                    text: "\u25BE"
                    font.pixelSize: 12
                    color: trigger.hovered ? Theme.txt : Theme.txtDim
                    Layout.alignment: Qt.AlignVCenter
                }
            }

            Popup {
                id: pickPopup
                y: trigger.height + 6
                width: 300
                height: Math.min(380, searchBox.implicitHeight + listView.contentHeight + 24)
                padding: 8
                closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
                property var filtered: []
                function refilter() {
                    var q = searchField.text.trim().toLowerCase()
                    var out = []
                    for (var i = 0; i < picker.names.length; i++) {
                        if (q === "" || picker.names[i].toLowerCase().indexOf(q) >= 0 || picker.codes[i].toLowerCase().indexOf(q) >= 0)
                            out.push({ name: picker.names[i], code: picker.codes[i] })
                    }
                    filtered = out
                }
                onAboutToShow: { searchField.text = ""; refilter() }
                onOpened: searchField.forceActiveFocus()
                background: Rectangle { color: Theme.card; radius: Theme.radiusCard; border.color: Theme.borderControl; border.width: 1 }
                contentItem: ColumnLayout {
                    spacing: 6
                    Rectangle {
                        id: searchBox
                        Layout.fillWidth: true
                        implicitHeight: 34; radius: Theme.radiusControl
                        color: Theme.input
                        border.color: searchField.activeFocus ? Theme.accent : Theme.borderControl
                        border.width: 1
                        TextField {
                            id: searchField
                            anchors.fill: parent
                            leftPadding: 10; rightPadding: 10; topPadding: 0; bottomPadding: 0
                            verticalAlignment: TextInput.AlignVCenter
                            font.pixelSize: 13; color: Theme.txt
                            selectByMouse: true
                            background: Item {}
                            onTextChanged: pickPopup.refilter()
                            Label {
                                anchors.left: parent.left; anchors.leftMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                                visible: searchField.text.length === 0
                                text: localeManager.strings.home.lang_search_placeholder
                                color: Theme.txtDim; font.pixelSize: 13
                            }
                        }
                    }
                    ListView {
                        id: listView
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        model: pickPopup.filtered
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                        delegate: ItemDelegate {
                            id: langRow
                            width: ListView.view.width
                            implicitHeight: 32
                            topInset: 0; bottomInset: 0
                            highlighted: modelData.code === picker.current
                            onClicked: { pickPopup.close(); picker.picked(modelData.code) }
                            background: Rectangle {
                                radius: Theme.radiusControl
                                color: langRow.highlighted ? Theme.cardHover : (langRow.hovered ? Theme.overlayHover : "transparent")
                            }
                            contentItem: RowLayout {
                                spacing: 8
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.name
                                    font.pixelSize: 13; font.weight: langRow.highlighted ? Font.DemiBold : Font.Normal
                                    color: Theme.txt; elide: Text.ElideRight
                                }
                                Label { text: modelData.code; font.pixelSize: 11; color: Theme.txtDim }
                            }
                        }
                    }
                }
            }
        }

        Row {
            spacing: 14
            Layout.leftMargin: 2
            Repeater {
                model: picker.quick
                QuickPick {
                    text: modelData[1]
                    current: picker.current === modelData[0]
                    onPicked: if (!appBackend.isRunning) picker.picked(modelData[0])
                }
            }
        }
    }

    // Names and codes of the translation languages and the engines, shared by the rows below.
    QtObject {
        id: langCard
                    // Full language list: display name → language code
                    property var langNames: [
                        "Auto Detect","Afrikaans","Albanian","Amharic","Arabic","Armenian","Assamese",
                        "Aymara","Azerbaijani","Bambara","Basque","Belarusian","Bengali","Bhojpuri",
                        "Bosnian","Bulgarian","Catalan","Cebuano","Chinese (Simplified)","Chinese (Traditional)",
                        "Corsican","Croatian","Czech","Danish","Dhivehi","Dogri","Dutch","English",
                        "Esperanto","Estonian","Ewe","Filipino","Finnish","French","Frisian","Galician",
                        "Georgian","German","Greek","Guarani","Gujarati","Haitian Creole","Hausa",
                        "Hawaiian","Hebrew","Hindi","Hmong","Hungarian","Icelandic","Igbo","Ilocano",
                        "Indonesian","Irish","Italian","Japanese","Javanese","Kannada","Kazakh","Khmer",
                        "Kinyarwanda","Konkani","Korean","Krio","Kurdish","Kurdish (Sorani)","Kyrgyz",
                        "Lao","Latin","Latvian","Lingala","Lithuanian","Luganda","Luxembourgish",
                        "Macedonian","Maithili","Malagasy","Malay","Malayalam","Maltese","Maori",
                        "Marathi","Meiteilon (Manipuri)","Mizo","Mongolian","Myanmar (Burmese)","Nepali",
                        "Norwegian","Nyanja (Chichewa)","Odia (Oriya)","Oromo","Pashto","Persian",
                        "Polish","Portuguese","Portuguese (Brazil)","Punjabi","Quechua","Romanian",
                        "Russian","Samoan","Sanskrit","Scots Gaelic","Serbian","Sesotho","Shona",
                        "Sindhi","Sinhala","Slovak","Slovenian","Somali","Spanish","Sundanese","Swahili",
                        "Swedish","Tajik","Tamil","Tatar","Telugu","Thai","Tigrinya","Tsonga","Turkish",
                        "Turkmen","Twi (Akan)","Ukrainian","Urdu","Uyghur","Uzbek","Vietnamese","Welsh",
                        "Xhosa","Yiddish","Yoruba","Zulu"
                    ]
                    property var langCodes: [
                        "auto","af","sq","am","ar","hy","as","ay","az","bm","eu","be","bn","bho",
                        "bs","bg","ca","ceb","zh-CN","zh-TW","co","hr","cs","da","dv","doi","nl","en",
                        "eo","et","ee","tl","fi","fr","fy","gl","ka","de","el","gn","gu","ht","ha",
                        "haw","he","hi","hmn","hu","is","ig","ilo","id","ga","it","ja","jv","kn","kk",
                        "km","rw","gom","ko","kri","ku","ckb","ky","lo","la","lv","ln","lt","lg","lb",
                        "mk","mai","mg","ms","ml","mt","mi","mr","mni","lus","mn","my","ne","no","ny",
                        "or","om","ps","fa","pl","pt","pt-BR","pa","qu","ro","ru","sm","sa","gd","sr",
                        "st","sn","sd","si","sk","sl","so","es","su","sw","sv","tg","ta","tt","te",
                        "th","ti","ts","tr","tk","ak","uk","ur","ug","uz","vi","cy","xh","yi","yo","zu"
                    ]
                    property var targetLangNames: langNames.slice(1)
                    property var targetLangCodes: langCodes.slice(1)

                    // Engine info: id, display name, icon, description
                    property var engineDefs: [
                        { id: "google",         name: "Google Translate",   icon: Icons.globe, desc: localeManager.strings.home.engine_desc_google },
                        { id: "lingva",         name: "Lingva",             icon: Icons.refreshCw, desc: localeManager.strings.home.engine_desc_lingva },
                        { id: "deepl",          name: "DeepL",              icon: Icons.target, desc: localeManager.strings.home.engine_desc_deepl },
                        { id: "openai",         name: "OpenAI / ChatGPT",   icon: Icons.bot, desc: localeManager.strings.home.engine_desc_openai },
                        { id: "deepseek",       name: "DeepSeek",           icon: Icons.brain, desc: localeManager.strings.home.engine_desc_deepseek },
                        { id: "openrouter",     name: "OpenRouter",         icon: Icons.link, desc: localeManager.strings.home.engine_desc_openrouter },
                        { id: "nvidia",         name: "NVIDIA Riva",        icon: Icons.languages, desc: localeManager.strings.home.engine_desc_nvidia },
                        { id: "gemini",         name: "Google Gemini",      icon: Icons.sparkles, desc: localeManager.strings.home.engine_desc_gemini },
                        { id: "local_llm",      name: "Local LLM (Ollama)", icon: Icons.monitor, desc: localeManager.strings.home.engine_desc_local_llm },
                        { id: "hy_mt2",         name: "Hy-MT2 (Local)",     icon: Icons.languages, desc: localeManager.strings.home.engine_desc_local_llm },
                        { id: "libretranslate", name: "LibreTranslate",     icon: Icons.link, desc: localeManager.strings.home.engine_desc_libretranslate },
                    ]
                    property var engineIds: engineDefs.map(function(e) { return e.id })
                    property var engineNames: engineDefs.map(function(e) { return e.name })

                    function codeToIndex(codes, code) {
                        for (var i = 0; i < codes.length; i++)
                            if (codes[i] === code) return i
                        return 0
                    }
                    function engineIdToIndex(id) {
                        for (var i = 0; i < engineIds.length; i++)
                            if (engineIds[i] === id) return i
                        return 0
                    }
    }

    property bool dropActive: false
    readonly property bool wide: root.width >= 880
    readonly property bool hasProject: appBackend.projectPath.length > 0
    readonly property string projectName: hasProject ? appBackend.projectPath.split(/[/\\]/).pop() : ""
    function targetLangName() {
        var i = langCard.targetLangCodes.indexOf(settingsBackend.targetLang)
        return i >= 0 ? langCard.targetLangNames[i] : settingsBackend.targetLang
    }

    // The primary action and the live status, as a right-hand panel or (narrow windows) a bottom dock.
    component RunPanel: Rectangle {
        id: runPanel
        property bool docked: false
        color: Theme.surfaceSubtle
        implicitWidth: docked ? 0 : 300
        implicitHeight: docked ? runGrid.implicitHeight + 28 : 0

        Rectangle {
            color: Theme.cardBorder
            width: runPanel.docked ? parent.width : 1
            height: runPanel.docked ? 1 : parent.height
            x: 0; y: 0
        }

        GridLayout {
            id: runGrid
            x: runPanel.docked ? 28 : 24
            y: runPanel.docked ? 14 : 28
            width: parent.width - 2 * x
            columns: runPanel.docked ? 2 : 1
            columnSpacing: 24
            rowSpacing: 18

            ColumnLayout {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                spacing: 4
                Label {
                    Layout.fillWidth: true
                    text: appBackend.isStopping ? localeManager.strings.home.stopping_status
                          : (appBackend.isRunning ? appBackend.stageText
                             : (root.hasProject ? localeManager.strings.home.ready_title : localeManager.strings.home.select_game_hint))
                    font.pixelSize: 16; font.weight: Font.DemiBold
                    color: appBackend.isStopping ? Theme.warning : Theme.txt
                    elide: Text.ElideRight
                }
                Label {
                    Layout.fillWidth: true
                    visible: !appBackend.isRunning && root.hasProject
                    text: langCard.engineNames[engineCombo.currentIndex] + "  \u2192  " + root.targetLangName()
                    color: Theme.txt2; font.pixelSize: 12; elide: Text.ElideRight
                }
                ShimmerProgressBar {
                    Layout.topMargin: 10
                    themeObj: root.t
                    visible: appBackend.isRunning || appBackend.progressTotal > 0
                    isIndeterminate: appBackend.isRunning && appBackend.progressTotal === 0
                    showLoadingLight: appBackend.isRunning && (appBackend.stageText.toLowerCase() === "validating" || appBackend.stageText.toLowerCase() === "parsing")
                    value: appBackend.progressTotal > 0 ? (appBackend.progressCurrent / appBackend.progressTotal) : 0.0
                    statusText: appBackend.isStopping
                        ? localeManager.strings.home.stopping_status
                        : appBackend.isRunning && appBackend.progressTotal === 0
                        ? (appBackend.stageText.toLowerCase() === "saving"
                            ? localeManager.strings.home.saving_files
                            : (localeManager.strings.home.preparing_translation || "Preparing translation..."))
                        : (appBackend.isRunning && appBackend.stageText.toLowerCase() === "parsing"
                            ? (localeManager.strings.home.parsing_files || "Parsing files") + "... " + appBackend.progressCurrent + "/" + appBackend.progressTotal
                            : appBackend.progressText)
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: appBackend.isRunning && appBackend.progressTotal > 0 && appBackend.stageText.toLowerCase() === "translating"
                    Text {
                        text: (localeManager.strings.home.progress_speed || "Speed") + ": " + appBackend.translationSpeed.toFixed(1) + " " + (localeManager.strings.home.progress_items_per_second || "texts/s")
                        font.pixelSize: 11; color: Theme.textSecondary
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: (localeManager.strings.home.progress_remaining || "Time remaining") + ": " + root.formatRemaining(appBackend.remainingSeconds)
                        font.pixelSize: 11; color: Theme.textSecondary
                    }
                }
            }

            AccentButton {
                Layout.fillWidth: !runPanel.docked
                Layout.preferredWidth: runPanel.docked ? 220 : -1
                Layout.preferredHeight: 46
                Layout.alignment: Qt.AlignTop
                danger: appBackend.isRunning
                label: appBackend.isStopping
                       ? localeManager.strings.home.stopping_button
                       : (appBackend.isRunning ? localeManager.strings.home.stop_translation_button : localeManager.strings.home.start_translation_button)
                // While stopping the button is disabled so a second click cannot be mistaken for a hang.
                enabled_: appBackend.isRunning ? !appBackend.isStopping : appBackend.projectPath.length > 0
                onClicked: appBackend.isRunning ? appBackend.stopPipeline() : appBackend.startPipeline()
            }

            Label {
                Layout.fillWidth: true
                Layout.columnSpan: runPanel.docked ? 2 : 1
                visible: !runPanel.docked
                text: (settingsBackend.mvMzPatchMode && appBackend.isMvMzProject)
                      ? (localeManager.strings.home.patch_run_note || localeManager.strings.home.run_note)
                      : localeManager.strings.home.run_note
                color: Theme.txtDim; font.pixelSize: 12; wrapMode: Text.WordWrap
            }
        }
    }

    // =========================================================
    // HOME TAB
    // =========================================================
    // Drop a game folder or .exe anywhere on the page.
    DropArea {
        anchors.fill: parent
        onEntered: root.dropActive = true
        onExited: root.dropActive = false
        onDropped: (drop) => {
            root.dropActive = false
            if (drop.hasUrls) appBackend.setProjectPath(drop.urls[0].toString())
        }
    }

    GridLayout {
        anchors.fill: parent
        columns: root.wide ? 2 : 1
        rowSpacing: 0
        columnSpacing: 0

        ScrollView {
            id: setupScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                id: setupCol
                x: root.wide ? 44 : 28
                width: Math.min(setupScroll.availableWidth - 2 * x, 780)
                spacing: root.wide ? 24 : 18

                Item { implicitHeight: root.wide ? 14 : 6 }

                Label {
                    visible: !root.hasProject
                    Layout.fillWidth: true
                    text: localeManager.strings.home.empty_title
                    font.pixelSize: 24; font.weight: Font.DemiBold; color: Theme.txt
                    wrapMode: Text.WordWrap
                }

                // ── Game ─────────────────────────────────────────────
                FieldRow {
                    id: gameRow
                    label: localeManager.strings.home.row_game

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        visible: root.hasProject
                        Label {
                            text: root.projectName
                            font.pixelSize: 20; font.weight: Font.DemiBold; color: Theme.txt
                            elide: Text.ElideMiddle
                            Layout.maximumWidth: 420
                        }
                        Rectangle {
                            visible: appBackend.detectedEngine.length > 0
                            implicitHeight: 22
                            implicitWidth: engineChipText.implicitWidth + 16
                            radius: Theme.radiusBadge
                            color: Theme.surfaceControl
                            border.color: Theme.borderControl; border.width: 1
                            Label {
                                id: engineChipText
                                anchors.centerIn: parent
                                text: appBackend.detectedEngine
                                font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.txt2
                            }
                        }
                        Item { Layout.fillWidth: true }
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: root.hasProject
                        text: appBackend.projectPath
                        color: Theme.txtDim; font.pixelSize: 12; elide: Text.ElideMiddle
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: !root.hasProject
                        text: localeManager.strings.home.drop_zone_subtitle
                        color: root.dropActive ? Theme.accentHover : Theme.txt2
                        font.pixelSize: 13; wrapMode: Text.WordWrap
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        QuietButton {
                            glyph: Icons.folderOpen
                            enabled: !appBackend.isRunning
                            text: localeManager.strings.home.browse_button
                            onClicked: appBackend.selectProjectDirectory()
                        }
                        QuietButton {
                            visible: root.hasProject
                            glyph: Icons.folder
                            implicitWidth: 34; leftPadding: 0; rightPadding: 0
                            Accessible.name: localeManager.strings.home.project_open_folder
                            ToolTip.visible: hovered; ToolTip.delay: 350
                            ToolTip.text: localeManager.strings.home.project_open_folder
                            onClicked: appBackend.openProjectFolder()
                        }
                        QuietButton {
                            visible: root.hasProject
                            glyph: Icons.clipboardCopy
                            implicitWidth: 34; leftPadding: 0; rightPadding: 0
                            Accessible.name: localeManager.strings.home.project_copy_path
                            ToolTip.visible: hovered; ToolTip.delay: 350
                            ToolTip.text: localeManager.strings.home.project_copy_path
                            onClicked: {
                                appBackend.copyToClipboard(appBackend.projectPath)
                                toast.show("info", localeManager.strings.console.copied_label, appBackend.projectPath)
                            }
                        }
                        QuietButton {
                            visible: root.hasProject
                            enabled: !appBackend.isRunning
                            glyph: Icons.x
                            implicitWidth: 34; leftPadding: 0; rightPadding: 0
                            Accessible.name: localeManager.strings.home.project_clear_button
                            ToolTip.visible: hovered; ToolTip.delay: 350
                            ToolTip.text: localeManager.strings.home.project_clear_button
                            onClicked: appBackend.clearProjectPath()
                        }
                        Item { Layout.fillWidth: true }
                    }
                }

                Hairline {}

                // ── Languages ────────────────────────────────────────
                FieldRow {
                    label: localeManager.strings.home.row_languages

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        LangPicker {
                            names: langCard.langNames
                            codes: langCard.langCodes
                            current: settingsBackend.sourceLang
                            quick: [["auto", "Auto"], ["ja", "JA"], ["en", "EN"], ["zh-CN", "ZH"], ["ko", "KO"]]
                            onPicked: (code) => { settingsBackend.sourceLang = code }
                        }

                        // Swap the two languages
                        Button {
                            id: swapBtn
                            implicitWidth: 36; implicitHeight: 36
                            Layout.alignment: Qt.AlignTop
                            Layout.topMargin: 2
                            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
                            padding: 0
                            enabled: !appBackend.isRunning
                            Accessible.name: localeManager.strings.home.swap_languages
                            ToolTip.visible: hovered; ToolTip.delay: 300
                            ToolTip.text: localeManager.strings.home.swap_languages
                            onClicked: {
                                var src = settingsBackend.sourceLang
                                var tgt = settingsBackend.targetLang
                                if (src !== "auto") {
                                    settingsBackend.sourceLang = tgt
                                    settingsBackend.targetLang = src
                                } else {
                                    settingsBackend.sourceLang = tgt
                                    settingsBackend.targetLang = "en"
                                }
                            }
                            background: Rectangle {
                                radius: width / 2
                                color: swapBtn.hovered ? Theme.surfaceHover : "transparent"
                                border.color: swapBtn.visualFocus ? Theme.accent : Theme.borderControl
                                border.width: 1
                                Behavior on color { ColorAnimation { duration: Theme.animFast } }
                            }
                            contentItem: Item {
                                Text {
                                    anchors.centerIn: parent
                                    text: "⇄"
                                    font.pixelSize: 16
                                    color: swapBtn.hovered ? Theme.txt : Theme.txt2
                                }
                            }
                        }

                        LangPicker {
                            names: langCard.targetLangNames
                            codes: langCard.targetLangCodes
                            current: settingsBackend.targetLang
                            quick: [["tr", "TR"], ["en", "EN"], ["de", "DE"], ["es", "ES"], ["ru", "RU"], ["fr", "FR"]]
                            onPicked: (code) => { settingsBackend.targetLang = code }
                        }
                    }
                }

                Hairline {}

                // ── Engine ───────────────────────────────────────────
                FieldRow {
                    label: localeManager.strings.home.row_engine

                    StyledCombo {
                        id: engineCombo
                        Layout.fillWidth: true
                        Layout.maximumWidth: 420
                        enabled: !appBackend.isRunning
                        model: langCard.engineNames
                        currentIndex: langCard.engineIdToIndex(settingsBackend.engine)
                        onActivated: (index) => { settingsBackend.engine = langCard.engineIds[index] }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Icon {
                            glyph: langCard.engineDefs[engineCombo.currentIndex].icon
                            size: 13; color: Theme.textSecondary
                        }
                        Text {
                            text: langCard.engineDefs[engineCombo.currentIndex].desc
                                  + (langCard.engineDefs[engineCombo.currentIndex].wip ? localeManager.strings.home.engine_wip_suffix : "")
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                    }

                        // Dynamic Engine Configuration Panel (Visible if selected engine requires settings)
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.spaceMD
                            visible: settingsBackend.engine !== "google" && settingsBackend.engine !== "lingva"

                            Rectangle {
                                Layout.fillWidth: true
                                height: 1
                                color: Theme.border1
                            }

                            RowLayout {
                                spacing: 6
                                Text {
                                    text: I18n.format(localeManager.strings.home.engine_config_title, {name: langCard.engineDefs[engineCombo.currentIndex].name})
                                    font.pixelSize: Theme.fontSizeSM
                                    font.bold: true
                                    color: Theme.accentLight
                                }
                            }

                            // DeepL Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "deepl"

                                InputField {
                                    label: localeManager.strings.home.deepl_api_key_label
                                    text: settingsBackend.deeplApiKey
                                    placeholder: "Authentication key (e.g. xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx:fx)"
                                    isPassword: true
                                    onEditingFinished: (newText) => { settingsBackend.deeplApiKey = newText }
                                }
                            }

                            // OpenAI Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "openai"

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.spaceMD
                                    InputField {
                                        label: localeManager.strings.home.api_key_label
                                        text: settingsBackend.openaiApiKey
                                        placeholder: "sk-..."
                                        isPassword: true
                                        onEditingFinished: (newText) => { settingsBackend.openaiApiKey = newText }
                                    }
                                    InputField {
                                        label: localeManager.strings.home.model_name_label
                                        text: settingsBackend.openaiModel
                                        placeholder: "gpt-4o-mini or deepseek-chat"
                                        onEditingFinished: (newText) => { settingsBackend.openaiModel = newText }
                                    }
                                }
                                InputField {
                                    label: localeManager.strings.home.openai_base_url_label
                                    text: settingsBackend.openaiBaseUrl
                                    placeholder: "https://api.openai.com/v1"
                                    onEditingFinished: (newText) => { settingsBackend.openaiBaseUrl = newText }
                                }
                            }

                            // DeepSeek Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "deepseek"

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.spaceMD
                                    InputField {
                                        label: localeManager.strings.home.deepseek_api_key_label
                                        text: settingsBackend.deepseekApiKey
                                        placeholder: "sk-..."
                                        isPassword: true
                                        onEditingFinished: (newText) => { settingsBackend.deepseekApiKey = newText }
                                    }
                                    InputField {
                                        label: localeManager.strings.home.model_name_label
                                        text: settingsBackend.deepseekModel
                                        placeholder: "deepseek-chat"
                                        onEditingFinished: (newText) => { settingsBackend.deepseekModel = newText }
                                    }
                                }
                                InputField {
                                    label: localeManager.strings.home.base_url_label
                                    text: settingsBackend.deepseekBaseUrl
                                    placeholder: "https://api.deepseek.com/v1"
                                    onEditingFinished: (newText) => { settingsBackend.deepseekBaseUrl = newText }
                                }
                            }

                            // OpenRouter Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "openrouter"

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.spaceMD
                                    InputField {
                                        label: localeManager.strings.home.openrouter_api_key_label
                                        text: settingsBackend.openrouterApiKey
                                        placeholder: "sk-or-..."
                                        isPassword: true
                                        onEditingFinished: (newText) => { settingsBackend.openrouterApiKey = newText }
                                    }
                                    InputField {
                                        label: localeManager.strings.home.model_name_label
                                        text: settingsBackend.openrouterModel
                                        placeholder: "deepseek/deepseek-chat"
                                        onEditingFinished: (newText) => { settingsBackend.openrouterModel = newText }
                                    }
                                }
                            }

                            // NVIDIA Riva Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "nvidia"

                                InputField {
                                    label: localeManager.strings.home.nvidia_api_key_label
                                    text: settingsBackend.nvidiaApiKey
                                    placeholder: "nvapi-..."
                                    isPassword: true
                                    onEditingFinished: (newText) => { settingsBackend.nvidiaApiKey = newText }
                                }
                            }

                            // Gemini Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "gemini"

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.spaceMD
                                    InputField {
                                        label: localeManager.strings.home.gemini_api_key_label
                                        text: settingsBackend.geminiApiKey
                                        placeholder: "AIzaSy..."
                                        isPassword: true
                                        onEditingFinished: (newText) => { settingsBackend.geminiApiKey = newText }
                                    }
                                    InputField {
                                        label: localeManager.strings.home.model_name_label
                                        text: settingsBackend.geminiModel
                                        placeholder: "gemini-2.0-flash"
                                        onEditingFinished: (newText) => { settingsBackend.geminiModel = newText }
                                    }
                                }
                            }

                            // Local LLM Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "hy_mt2"
                                Component.onCompleted: settingsBackend.refreshHyMt2Models()

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.spaceMD
                                    InputField {
                                        label: localeManager.strings.home.local_llm_base_url_label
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
                                        model: [localeManager.strings.home.model_name_label].concat(settingsBackend.hyMt2Models)
                                        currentIndex: settingsBackend.hyMt2Models.indexOf(settingsBackend.hyMt2Model) + 1
                                        onActivated: (index) => { settingsBackend.hyMt2Model = index > 0 ? settingsBackend.hyMt2Models[index - 1] : "" }
                                    }
                                    Button { text: "↻"; onClicked: settingsBackend.refreshHyMt2Models() }
                                    Text { text: settingsBackend.hyMt2ModelStatus; color: Theme.textSecondary; font.pixelSize: 11 }
                                }
                                RowLayout {
                                    spacing: 10
                                    Text { text: "Workers (1–8)"; color: Theme.textPrimary }
                                    Slider {
                                        from: 1; to: 8; stepSize: 1
                                        value: settingsBackend.hyMt2Workers
                                        onMoved: settingsBackend.hyMt2Workers = Math.round(value)
                                    }
                                    Text { text: settingsBackend.hyMt2Workers; color: Theme.accentLight }
                                }
                                InputField {
                                    label: localeManager.strings.home.hy_style_label || "Translation style"
                                    text: settingsBackend.hyMt2Style
                                    placeholder: localeManager.strings.home.hy_style_placeholder || "Natural fantasy RPG dialogue"
                                    onEditingFinished: (newText) => { settingsBackend.hyMt2Style = newText }
                                }
                                Text {
                                    text: localeManager.strings.home.hy_glossary_hint || "Manage terms in Data > Glossary"
                                    color: Theme.textSecondary
                                    font.pixelSize: 11
                                }
                            }

                            // Local LLM Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "local_llm"

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.spaceMD
                                    InputField {
                                        label: localeManager.strings.home.local_llm_base_url_label
                                        text: settingsBackend.localLlmUrl
                                        placeholder: "http://localhost:11434/v1"
                                        onEditingFinished: (newText) => { settingsBackend.localLlmUrl = newText }
                                    }
                                    InputField {
                                        label: localeManager.strings.home.model_name_label
                                        text: settingsBackend.localLlmModel
                                        placeholder: "llama3, mistral, qwen2.5..."
                                        onEditingFinished: (newText) => { settingsBackend.localLlmModel = newText }
                                    }
                                }
                            }

                            // LibreTranslate Settings
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                visible: settingsBackend.engine === "libretranslate"

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.spaceMD
                                    InputField {
                                        label: localeManager.strings.home.server_url_label
                                        text: settingsBackend.libretranslateUrl
                                        placeholder: "http://localhost:5000"
                                        onEditingFinished: (newText) => { settingsBackend.libretranslateUrl = newText }
                                    }
                                    InputField {
                                        label: localeManager.strings.home.api_key_optional_label
                                        text: settingsBackend.libretranslateApiKey
                                        placeholder: "Optional key"
                                        isPassword: true
                                        onEditingFinished: (newText) => { settingsBackend.libretranslateApiKey = newText }
                                    }
                                }
                            }
                        }
                }

                Hairline {}

                // ── Options ──────────────────────────────────────────
                FieldRow {
                    label: localeManager.strings.home.row_options
                    ToggleRow {
                        enabled: !appBackend.isRunning
                        label: localeManager.strings.home.patch_mode_label || "MV/MZ Runtime Patch Mode"
                        desc: localeManager.strings.home.patch_mode_desc || ""
                        checked: settingsBackend.mvMzPatchMode
                        onToggled: (val) => { settingsBackend.mvMzPatchMode = val }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spaceMD
                        visible: appBackend.patchInstalled
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                Layout.fillWidth: true
                                text: I18n.format(
                                    localeManager.strings.home.patch_installed_status,
                                    { count: appBackend.patchFileCount, lang: appBackend.patchTargetLang }
                                )
                                font.pixelSize: 12
                                font.weight: Font.DemiBold
                                color: Theme.statusSuccess
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: appBackend.patchStaleCount > 0
                                text: I18n.format(
                                    localeManager.strings.home.patch_stale_warning || "{count} original file(s) changed.",
                                    { count: appBackend.patchStaleCount }
                                )
                                font.pixelSize: 11
                                color: Theme.statusWarning
                                wrapMode: Text.WordWrap
                            }
                        }
                        QuietButton {
                            glyph: Icons.trash2
                            text: localeManager.strings.home.patch_uninstall_button || "Uninstall Patch"
                            enabled: !appBackend.isRunning
                            onClicked: appBackend.uninstallPatch()
                        }
                    }
                    Button {
                        visible: appBackend.patchInstalled
                        text: localeManager.strings.home.patch_diagnostics
                        onClicked: patchDiagnostics.open()
                    }
                    ToggleRow {
                        enabled: !appBackend.isRunning
                        label: localeManager.strings.home.translate_plugins_label
                        desc: localeManager.strings.home.translate_plugins_desc
                        checked: settingsBackend.translatePluginsJs
                        onToggled: (val) => { settingsBackend.translatePluginsJs = val }
                    }
                }

                // ── Review (only when something needs a look) ────────
                Hairline { visible: appBackend.qualityIssues.length > 0 }
                FieldRow {
                    visible: appBackend.qualityIssues.length > 0
                    label: localeManager.strings.home.row_review
                    ColumnLayout {
                        id: qualityColumn
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            text: (localeManager.strings.home.quality_review_title || "Translations to review") + " (" + appBackend.qualityIssues.length + ")"
                            color: Theme.warning
                            font.bold: true
                            font.pixelSize: 13
                        }
                        Repeater {
                            model: appBackend.qualityIssues.slice(0, 5)
                            Text {
                                Layout.fillWidth: true
                                text: modelData.key + " · " + reviewDialog.reasonText(modelData)
                                textFormat: Text.PlainText
                                color: Theme.textSecondary
                                font.pixelSize: 11
                                elide: Text.ElideMiddle
                            }
                        }
                        RowLayout {
                            Button {
                                text: localeManager.strings.home.quality_retry || "Retry issues"
                                enabled: !appBackend.isRunning
                                onClicked: appBackend.retryQualityIssues()
                            }
                            Button {
                                text: localeManager.strings.home.quality_open
                                onClicked: reviewDialog.open()
                            }
                        }
                    }
                }

                Item { implicitHeight: 24 }
            }
        }

        RunPanel {
            docked: !root.wide
            Layout.fillWidth: !root.wide
            Layout.fillHeight: root.wide
            Layout.preferredWidth: root.wide ? 300 : -1
        }
    }
    Rectangle {
        anchors.fill: parent
        z: 10
        visible: root.dropActive
        color: Theme.alpha(Theme.accent, 0.06)
        border.color: Theme.accent; border.width: 2
        radius: Theme.radiusCard
    }
}
