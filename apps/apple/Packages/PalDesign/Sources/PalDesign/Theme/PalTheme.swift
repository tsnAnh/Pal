import Foundation
import SwiftUI

public struct PalTheme: Equatable, Sendable {
    public var mode: AppearanceMode
    public var palette: PalPalette

    public init(mode: AppearanceMode, palette: PalPalette) {
        self.mode = mode
        self.palette = palette
    }

    public static let `default` = PalTheme(mode: .dark, palette: .measuredDark)
}

extension EnvironmentValues {
    @Entry public var hermesTheme: PalTheme = .default
}

public extension Color {
    init(_ color: RGB) {
        self = color.color
    }
}

private struct PalThemeRoot: ViewModifier {
    let mode: AppearanceMode

    @Environment(\.colorScheme) private var systemScheme

    private var theme: PalTheme {
        PalTheme(mode: mode, palette: mode.palette(systemScheme: systemScheme))
    }

    func body(content: Content) -> some View {
        content
            .environment(\.hermesTheme, theme)
            #if os(iOS)
            .palScreenBackground(Color(theme.palette.canvas))
            #endif
            .preferredColorScheme(mode.preferredColorScheme)
            .buttonBorderShape(.capsule)
    }
}

extension View {
    /// The screen surface extends behind the keyboard while its foreground keeps the keyboard safe area.
    @ViewBuilder
    public func palScreenBackground(_ color: Color) -> some View {
        #if os(iOS)
        background { color.ignoresSafeArea([.container, .keyboard]).allowsHitTesting(false) }
        #else
        background(color)
        #endif
    }

    public func hermesTheme(mode: AppearanceMode) -> some View {
        modifier(PalThemeRoot(mode: mode))
    }
}
