pragma Singleton
import QtQuick

QtObject {
    readonly property SystemPalette system: SystemPalette {}
    readonly property color canvas: "#191919"
    readonly property color bar: "#232323"
    readonly property color surface: "#2c2c2c"
    readonly property color line: "#24ffffff"
    readonly property color stroke: "#42ffffff"
    readonly property color ink: "#f5f5f5"
    readonly property color secondary: "#c7c7c7"
    readonly property color warning: "#ffbf75"
    readonly property color muted: "#ababab"
    readonly property color paper: "#f5f5f5"
    readonly property color paperInk: "#202020"
    readonly property color paperSecondary: "#606060"
    // Keep the system hue legible on a fixed dark stage, even with a light OS theme.
    readonly property color accent: Qt.hsla(Math.max(0, system.accent.hslHue),
                                            system.accent.hslSaturation, 0.74, 1)
    readonly property color accentInk: "#121212"
    readonly property color hover: "#10ffffff"
    readonly property color pressed: "#0affffff"
    readonly property color lightHover: "#0e000000"
    readonly property color lightPressed: "#08000000"
    readonly property int radius: 4
    readonly property int dialogRadius: 8
    readonly property int toolSize: 36
    readonly property int spacing: 4
    readonly property int bodySize: 14
    readonly property var families: Qt.fontFamilies()
    readonly property string body: Qt.uiLanguage.startsWith("zh") && families.includes("Microsoft YaHei UI")
                                   ? "Microsoft YaHei UI" : numerals
    readonly property string numerals: families.includes("Segoe UI Variable")
                                       ? "Segoe UI Variable" : families.includes("Segoe UI") ? "Segoe UI" : Application.font.family
    readonly property string nativeIcons: families.includes("Segoe Fluent Icons") ? "Segoe Fluent Icons"
                                          : families.includes("Segoe MDL2 Assets") ? "Segoe MDL2 Assets" : ""
    readonly property FontLoader fallbackIcons: FontLoader {
        source: nativeIcons ? "" : "FluentIcons.ttf"
    }
    readonly property string icons: nativeIcons || fallbackIcons.name
}
