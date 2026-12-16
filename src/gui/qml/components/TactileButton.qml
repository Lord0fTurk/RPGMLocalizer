import QtQuick 2.15
import QtQuick.Controls 2.15

Rectangle {
    id: root
    property var themeObj: null
    property string label: "Button"
    property string variant: "accent" // "accent", "ghost", "danger"
    property bool enabled_: true
    property string glyph: ""

    signal clicked()

    implicitHeight: 38
    implicitWidth: btnText.implicitWidth + 32
    radius: 9
    scale: btnMouse.pressed ? 0.97 : 1.0
    opacity: root.enabled_ ? 1.0 : 0.45

    Behavior on scale {
        NumberAnimation { duration: 90; easing.type: Easing.OutQuad }
    }

    Behavior on color { ColorAnimation { duration: Theme.animFast } }

    Behavior on opacity {
        NumberAnimation { duration: 150 }
    }

    color: {
        if (root.variant === "accent") return btnMouse.containsMouse ? Theme.accentHover : Theme.accent
        if (root.variant === "danger") return btnMouse.pressed ? Theme.statusDanger : Theme.statusDanger
        // ghost variant
        if (btnMouse.pressed) return Theme.bg4
        if (btnMouse.containsMouse) return Theme.bgHover
        return "transparent"
    }

    border.width: root.variant === "ghost" ? 1 : 0
    border.color: Theme.border2

    // Hover glow highlight
    Rectangle {
        anchors.fill: parent
        radius: parent.radius
        color: (btnMouse.pressed && root.variant !== "accent") ? Theme.overlayPress : "transparent"
        Behavior on color { ColorAnimation { duration: 120 } }
    }

    IconLabel {
        id: btnText
        anchors.centerIn: parent
        glyph: root.glyph
        text: root.label
        font.pixelSize: 13
        font.bold: true
        color: root.variant === "ghost" ? Theme.textSecondary : (root.variant === "danger" ? Theme.white : Theme.textOnAccent)
    }

    MouseArea {
        id: btnMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: root.enabled_ ? Qt.PointingHandCursor : Qt.ArrowCursor
        enabled: root.enabled_
        onClicked: root.clicked()
    }
}
