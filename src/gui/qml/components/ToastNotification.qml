import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Item {
    id: root
    property var themeObj: null
    property string noticeType: "info" // info, success, warning, error
    property string title: ""
    property string message: ""
    property int durationMs: 3500

    width: 380
    implicitHeight: contentCol.implicitHeight + 24
    opacity: 0.0
    visible: opacity > 0.0

    function show(typeStr, titleStr, messageStr) {
        var isDuplicate = (opacity > 0.1 && title === (titleStr || "") && message === (messageStr || ""))
        noticeType = typeStr || "info"
        title = titleStr || ""
        message = messageStr || ""
        if (!isDuplicate) {
            showAnim.restart()
        }
        autoHideTimer.restart()
    }

    function hide() {
        hideAnim.restart()
    }

    Timer {
        id: autoHideTimer
        interval: root.durationMs
        repeat: false
        onTriggered: root.hide()
    }

    Rectangle {
        id: bgCard
        anchors.fill: parent
        radius: 10
        color: Theme.bg2
        border.width: 1
        border.color: {
            if (root.noticeType === "success") return Theme.statusSuccess
            if (root.noticeType === "warning") return Theme.statusWarning
            if (root.noticeType === "error")   return Theme.statusDanger
            return Theme.accent
        }

        // Accent indicator strip
        Rectangle {
            id: indicatorStrip
            width: 4
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            radius: 2
            color: bgCard.border.color
        }

        ColumnLayout {
            id: contentCol
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            anchors.topMargin: 12
            anchors.bottomMargin: 12
            spacing: 4

            RowLayout {
                Layout.fillWidth: true

                Text {
                    id: txtTitle
                    text: root.title
                    font.pixelSize: 13
                    font.bold: true
                    color: Theme.textPrimary
                    Layout.fillWidth: true
                }

                Text {
                    text: Icons.x
                    font.family: Icons.family
                    font.pixelSize: 11
                    color: Theme.textMuted
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.hide()
                    }
                }
            }

            Text {
                id: txtMsg
                text: root.message
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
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
    }

    transform: Translate {
        id: toastTrans
        y: 0
    }

    ParallelAnimation {
        id: showAnim
        NumberAnimation { target: root; property: "opacity"; from: 0.0; to: 1.0; duration: 200; easing.type: Easing.OutQuad }
        NumberAnimation { target: toastTrans; property: "y"; from: 12; to: 0; duration: 200; easing.type: Easing.OutQuad }
    }

    ParallelAnimation {
        id: hideAnim
        NumberAnimation { target: root; property: "opacity"; from: 1.0; to: 0.0; duration: 200; easing.type: Easing.InQuad }
        NumberAnimation { target: toastTrans; property: "y"; from: 0; to: -8; duration: 200; easing.type: Easing.InQuad }
    }
}
