#if os(macOS)
import AppKit
import SwiftUI
import Testing
@testable import PalDesign

@MainActor
@Suite("Soft sheet surface on Mac")
struct SheetSoftSurfaceTests {
    private func rgb(of color: Color, dark: Bool) -> [Int] {
        let appearance = NSAppearance(named: dark ? .darkAqua : .aqua)!
        var result: [Int] = []
        appearance.performAsCurrentDrawingAppearance {
            let resolved = NSColor(color).usingColorSpace(.sRGB)!
            result = [resolved.redComponent, resolved.greenComponent, resolved.blueComponent].map { Int(($0 * 255).rounded()) }
        }
        return result
    }

    private func surface(_ surface: SheetSurface, dark: Bool) -> [Int] {
        let palette = PalTheme(mode: dark ? .dark : .light, palette: dark ? .measuredDark : .derivedLight).palette
        return rgb(of: surface.color(in: palette), dark: dark)
    }

    @Test("the soft sheet is 245 in light and 18 in dark, where the grouped sheet is 252 in light")
    func softSheetSurface() {
        #expect(surface(.soft, dark: false) == [245, 245, 245])
        #expect(surface(.soft, dark: true) == [18, 18, 18])
        #expect(surface(.grouped, dark: false) == [252, 252, 252])
        #expect(surface(.grouped, dark: true) == [18, 18, 18])
    }

    @Test("the card hairline is 236 in light and 45 in dark")
    func cardHairline() {
        #expect(rgb(of: PalTokens.cardHairline, dark: false) == [236, 236, 236])
        #expect(rgb(of: PalTokens.cardHairline, dark: true) == [45, 45, 45])
    }
}
#endif
