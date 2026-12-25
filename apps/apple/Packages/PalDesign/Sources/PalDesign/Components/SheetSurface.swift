import SwiftUI

public enum SheetSurface: Sendable {
    case grouped
    case canvas
    case soft

    func color(in palette: PalPalette) -> Color {
        switch self {
        case .grouped: Color(palette.sheetBackground)
        case .canvas: Color(palette.canvas)
        case .soft:
            #if os(macOS)
            PalTokens.sheetSoft
            #else
            Color(palette.sheetBackground)
            #endif
        }
    }
}
