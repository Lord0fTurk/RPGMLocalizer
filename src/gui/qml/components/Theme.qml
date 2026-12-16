// Theme.qml — RPGMLocalizer design tokens (shared design language with RenLocalizer).
//
// Two themes: dark ("obsidian") and light ("daylight").
// Four accent presets: cyan_teal (default), emerald, indigo, amber.
// Both are stored in the settings file (`theme_mode`, `accent_preset`) and bound in Main.qml.
//
// Rules the pages follow:
//   * Neutral surfaces. No tint, no glow.
//   * The accent is for the one primary action on a screen, progress and focus.
//   * Structure comes from spacing and hairlines (borderCard), not from heavy boxes.
//   * Never hard-code a colour in a page: use a token, or Theme.alpha(token, a) for a tint.
//
// Old token names (bg0..bg4, border1.., accentLight, textPrimary, ...) are kept as aliases at the
// bottom of this file so every existing page keeps working; prefer the semantic names in new code.
pragma Singleton
import QtQuick

QtObject {
    id: root

    property string themeMode:    "obsidian"  // "obsidian" (dark) | "daylight" (light)
    property string accentPreset: "cyan_teal" // "cyan_teal" | "emerald" | "indigo" | "amber"

    readonly property bool light: themeMode === "daylight"

    // ── Accent ───────────────────────────────────────────────────────────
    // The light theme uses a darker step of each hue: the bright ones do not
    // carry text or a white label on a white surface.
    readonly property color accentSolid: {
        switch (accentPreset) {
            case "emerald": return light ? "#047857" : "#10B981"
            case "indigo":  return light ? "#4F46E5" : "#818CF8"
            case "amber":   return light ? "#B45309" : "#F59E0B"
            default:        return light ? "#0E7490" : "#06B6D4"
        }
    }

    readonly property color accentHoverSolid: {
        switch (accentPreset) {
            case "emerald": return light ? "#065F46" : "#34D399"
            case "indigo":  return light ? "#4338CA" : "#A5B4FC"
            case "amber":   return light ? "#92400E" : "#FBBF24"
            default:        return light ? "#155E75" : "#22D3EE"
        }
    }

    readonly property color textOnAccentSolid: light ? "#FFFFFF" : "#061014"

    // Swatches for the accent picker (always the bright step).
    readonly property color presetCyan:    "#06B6D4"
    readonly property color presetEmerald: "#10B981"
    readonly property color presetIndigo:  "#6366F1"
    readonly property color presetAmber:   "#F59E0B"

    // ── Surfaces ─────────────────────────────────────────────────────────
    readonly property color canvas:         light ? "#F4F5F7" : "#0F1114"  // window
    readonly property color surfaceSidebar: light ? "#ECEEF1" : "#0B0D0F"
    readonly property color surfaceCard:    light ? "#FFFFFF" : "#15181C"  // panels, cards
    readonly property color surfaceControl: light ? "#FFFFFF" : "#1A1E23"  // inputs, buttons
    readonly property color surfaceHover:   light ? "#E9ECF0" : "#22272E"
    readonly property color surfaceSubtle:  light ? "#F7F8FA" : "#13161A"

    // ── Lines ────────────────────────────────────────────────────────────
    readonly property color borderCard:    light ? "#DFE3E8" : "#23272D"   // hairlines, panel edges
    readonly property color borderControl: light ? "#C9CFD6" : "#2E343C"   // inputs
    readonly property color borderFocus:   accentSolid

    // ── Text ─────────────────────────────────────────────────────────────
    readonly property color textPrimary:   light ? "#15181C" : "#E9EBEE"
    readonly property color textSecondary: light ? "#5C6570" : "#8A929C"
    readonly property color textMuted:     light ? "#8D96A1" : "#68717C"
    readonly property color textDisabled:  light ? "#B4BBC4" : "#464D56"

    // ── Accent tints ─────────────────────────────────────────────────────
    readonly property color accentSubtle: Qt.rgba(accentSolid.r, accentSolid.g, accentSolid.b, light ? 0.10 : 0.12)
    readonly property color accentBorder: Qt.rgba(accentSolid.r, accentSolid.g, accentSolid.b, light ? 0.55 : 0.45)
    readonly property color accentContrastText: textOnAccentSolid

    // Neutral overlays for hover/press on any surface (white on dark, black on light).
    readonly property color overlayHover: light ? Qt.rgba(0, 0, 0, 0.04) : Qt.rgba(1, 1, 1, 0.04)
    readonly property color overlayPress: light ? Qt.rgba(0, 0, 0, 0.08) : Qt.rgba(1, 1, 1, 0.08)

    // ── Status ───────────────────────────────────────────────────────────
    readonly property color statusSuccess:       light ? "#047857" : "#10B981"
    readonly property color statusSuccessSubtle: Qt.rgba(0.0627, 0.7255, 0.5059, 0.14)
    readonly property color statusSuccessBorder: Qt.rgba(0.0627, 0.7255, 0.5059, 0.40)
    readonly property color statusWarning:       light ? "#B45309" : "#F59E0B"
    readonly property color statusWarningSubtle: Qt.rgba(0.9608, 0.6196, 0.0431, 0.14)
    readonly property color statusWarningBorder: Qt.rgba(0.9608, 0.6196, 0.0431, 0.40)
    readonly property color statusDanger:        light ? "#BE123C" : "#F43F5E"
    readonly property color statusDangerSubtle:  Qt.rgba(0.9568, 0.2471, 0.3686, 0.14)
    readonly property color statusDangerBorder:  Qt.rgba(0.9568, 0.2471, 0.3686, 0.40)
    readonly property color statusInfo:          light ? "#0369A1" : "#38BDF8"
    readonly property color statusInfoSubtle:    Qt.rgba(0.2196, 0.7412, 0.9725, 0.12)
    readonly property color statusInfoBorder:    Qt.rgba(0.2196, 0.7412, 0.9725, 0.35)

    // Irreversible actions and the Stop button (solid, readable with white text in both themes).
    readonly property color destructive:       "#BE123C"
    readonly property color destructiveHover:  light ? "#9F1239" : "#E11D48"
    readonly property color destructiveBorder: light ? "#E11D48" : "#F43F5E"

    // Support link: a warm pink, an invitation rather than an alarm.
    readonly property color support: light ? "#DB2777" : "#F472B6"

    // Toast backgrounds
    readonly property color toastSuccess: light ? "#D1FAE5" : "#064E3B"
    readonly property color toastError:   light ? "#FFE4E6" : "#4C0519"
    readonly property color toastWarn:    light ? "#FEF3C7" : "#78350F"
    readonly property color toastInfo:    light ? "#E0F2FE" : "#082F49"

    readonly property color purple: "#A855F7"
    readonly property color white:  "#FFFFFF"
    readonly property color black:  "#000000"

    // ── Geometry, type and motion ────────────────────────────────────────
    readonly property int radiusBadge:   4
    readonly property int radiusControl: 6
    readonly property int radiusCard:    10

    readonly property int fontSizeXS:  10
    readonly property int fontSizeSM:  12
    readonly property int fontSizeMD:  13
    readonly property int fontSizeLG:  15
    readonly property int fontSizeXL:  18
    readonly property int fontSizeXXL: 24

    readonly property int spaceXS:  4
    readonly property int spaceSM:  8
    readonly property int spaceMD:  12
    readonly property int spaceLG:  16
    readonly property int spaceXL:  24
    readonly property int spaceXXL: 32

    readonly property int radiusSM: 6
    readonly property int radiusMD: 10
    readonly property int radiusLG: 14
    readonly property int radiusXL: 20

    readonly property int animFast:   130
    readonly property int animMedium: 220
    readonly property int animSlow:   350

    // ── Short names ──────────────────────────────────────────────────────
    readonly property color bg:         canvas
    readonly property color sidebar:    surfaceSidebar
    readonly property color card:       surfaceCard
    readonly property color cardHover:  surfaceHover
    readonly property color cardBorder: borderCard
    readonly property color input:      surfaceControl
    readonly property color accent:     accentSolid
    readonly property color accentHover: accentHoverSolid
    readonly property color textOnAccent: textOnAccentSolid
    readonly property color txt:        textPrimary
    readonly property color txt2:       textSecondary
    readonly property color txtDim:     textMuted

    // ── Legacy aliases (names used by the pages before the theme singleton) ──
    readonly property color bg0:       canvas
    readonly property color bg1:       surfaceSidebar
    readonly property color bg2:       canvas
    readonly property color bg3:       surfaceCard
    readonly property color bg4:       surfaceControl
    readonly property color bgHover:   surfaceHover
    readonly property color bgActive:  surfaceHover
    readonly property color border1:   borderCard
    readonly property color border2:   borderControl
    readonly property color border3:   accentBorder
    readonly property color accentLight: accentHoverSolid
    readonly property color accentDark:  Qt.darker(accentSolid, light ? 1.15 : 1.35)
    readonly property color accentGlow:  accentSubtle
    readonly property color success:   statusSuccess
    readonly property color warning:   statusWarning
    readonly property color danger:    statusDanger
    readonly property color info:      statusInfo

    // A translucent step of a colour: Theme.alpha(Theme.statusDanger, 0.15)
    function alpha(c, a) {
        return Qt.rgba(c.r, c.g, c.b, a)
    }
}
