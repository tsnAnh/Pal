import SwiftUI

public struct FindMark: Sendable {
    public let fill: Color
    public let ink: Color?

    public init(accent: BotAccent?, isCurrent: Bool) {
        let light = Self.paint(accent: accent, isCurrent: isCurrent, isDark: false)
        let dark = Self.paint(accent: accent, isCurrent: isCurrent, isDark: true)
        fill = PalSwatch(dark: (dark.fill.hex, dark.fillOpacity), light: (light.fill.hex, light.fillOpacity)).color
        if let lightInk = light.ink, let darkInk = dark.ink {
            ink = PalSwatch(dark: (darkInk.hex, 1), light: (lightInk.hex, 1)).color
        } else {
            ink = nil
        }
    }

    struct Paint: Equatable {
        let fill: RGB
        let fillOpacity: Double
        let ink: RGB?
    }

    static let otherMatchOpacity = 0.22

    static func paint(accent: BotAccent?, isCurrent: Bool, isDark: Bool) -> Paint {
        let accentRGB = BubblePalette.inkHue(accent).map { RGB(hex: BubblePalette.blended(hue: $0, isDark: isDark)) }
        let fill = accentRGB ?? RGB(hex: PalSwatches.inverseFill.ink(isDark: isDark).hex)
        guard isCurrent else { return Paint(fill: fill, fillOpacity: otherMatchOpacity, ink: nil) }
        let ink = accentRGB == nil ? RGB(hex: PalSwatches.inverseText.ink(isDark: isDark).hex) : RGB(hex: 0xFFFFFF)
        return Paint(fill: fill, fillOpacity: 1, ink: ink)
    }
}
