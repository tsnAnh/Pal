import Foundation
import Testing
@testable import PalDesign

@Suite("Find-in-chat match highlight")
struct FindMarkTests {
    private static let names = ["Atlas", "Beta", "Nova", "Pal", "Designer", "Ad Creative", "Scout", "Echo", "Orbit", "Quill", "Rune", "Sage"]
    private static let accents: [BotAccent?] = [nil] + names.compactMap { BotAccent(name: $0, uiMeta: nil) }
    private static let minimumTextContrast = 4.5
    private static let minimumSeparation = 1.15

    private struct Case {
        let surface: FindMark.Surface
        let accent: BotAccent?
        let isDark: Bool

        var bubble: RGB {
            switch surface {
            case .agent:
                return RGB(hex: PalSwatches.agentBubble.ink(isDark: isDark).hex)
            case .user:
                if let hue = BubblePalette.inkHue(accent) { return RGB(hex: BubblePalette.blended(hue: hue, isDark: isDark)) }
                return PalSwatches.userBubble.solid(isDark: isDark, over: RGB(hex: PalSwatches.content.ink(isDark: isDark).hex))
            }
        }

        var bodyText: RGB {
            switch surface {
            case .agent: RGB(hex: PalSwatches.textPrimary.ink(isDark: isDark).hex)
            case .user: RGB(hex: 0xFFFFFF)
            }
        }

        func marked(isCurrent: Bool) -> (fill: RGB, text: RGB) {
            let paint = FindMark.paint(surface: surface, accent: accent, isCurrent: isCurrent, isDark: isDark)
            return (bubble.mixed(with: paint.fill, fraction: paint.fillOpacity), paint.ink ?? bodyText)
        }
    }

    private static let cases: [Case] = [FindMark.Surface.agent, .user].flatMap { surface in
        accents.flatMap { accent in [false, true].map { Case(surface: surface, accent: accent, isDark: $0) } }
    }

    private static func contrast(_ a: RGB, _ b: RGB) -> Double {
        let high = max(a.luminance, b.luminance)
        let low = min(a.luminance, b.luminance)
        return (high + 0.05) / (low + 0.05)
    }

    @Test("every match is readable in both bubble kinds, both modes and every bot accent")
    func matchesAreReadable() {
        #expect(Self.accents.count == Self.names.count + 1)
        for item in Self.cases {
            for isCurrent in [false, true] {
                let mark = item.marked(isCurrent: isCurrent)
                #expect(Self.contrast(mark.text, mark.fill) >= Self.minimumTextContrast)
            }
        }
    }

    @Test("the current match looks different from the other matches and every match stands out from its bubble")
    func currentMatchIsDistinct() {
        for item in Self.cases {
            let current = item.marked(isCurrent: true)
            let other = item.marked(isCurrent: false)
            #expect(Self.contrast(current.fill, other.fill) >= Self.minimumSeparation)
            #expect(Self.contrast(other.fill, item.bubble) >= Self.minimumSeparation)
            #expect(Self.contrast(current.fill, item.bubble) >= Self.minimumSeparation)
        }
    }
}

private extension RGB {
    var luminance: Double {
        func channel(_ value: Double) -> Double { value <= 0.03928 ? value / 12.92 : pow((value + 0.055) / 1.055, 2.4) }
        return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)
    }
}
