import SwiftUI

public struct FindMark: Sendable {
    public enum Surface: Sendable {
        case agent
        case user
    }

    public let fill: Color
    public let ink: Color?

    public init(surface: Surface, accent: BotAccent?, isCurrent: Bool) {
        let light = Self.paint(surface: surface, accent: accent, isCurrent: isCurrent, isDark: false)
        let dark = Self.paint(surface: surface, accent: accent, isCurrent: isCurrent, isDark: true)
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

    static let otherAgentOpacity = 0.22
    static let otherUserOpacity = 0.25

    static func paint(surface: Surface, accent: BotAccent?, isCurrent: Bool, isDark: Bool) -> Paint {
        let accentRGB = BubblePalette.inkHue(accent).map { RGB(hex: BubblePalette.blended(hue: $0, isDark: isDark)) }
        let white = RGB(hex: 0xFFFFFF)
        switch surface {
        case .agent:
            let fill = accentRGB ?? RGB(hex: PalSwatches.inverseFill.ink(isDark: isDark).hex)
            guard isCurrent else { return Paint(fill: fill, fillOpacity: otherAgentOpacity, ink: nil) }
            let ink = accentRGB == nil ? RGB(hex: PalSwatches.inverseText.ink(isDark: isDark).hex) : white
            return Paint(fill: fill, fillOpacity: 1, ink: ink)
        case .user:
            guard isCurrent else {
                guard accentRGB != nil else { return Paint(fill: white, fillOpacity: otherAgentOpacity, ink: nil) }
                return Paint(fill: RGB(hex: 0x000000), fillOpacity: otherUserOpacity, ink: nil)
            }
            return Paint(fill: white, fillOpacity: 1, ink: accentRGB ?? RGB(hex: PalSwatches.inverseFill.light.hex))
        }
    }
}
