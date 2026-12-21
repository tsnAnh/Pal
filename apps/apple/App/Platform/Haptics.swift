#if os(iOS)
import UIKit

enum Haptics {
    @MainActor
    static var isSupported: Bool { UIDevice.current.userInterfaceIdiom == .phone }

    @MainActor
    static func selection() {
        UISelectionFeedbackGenerator().selectionChanged()
    }

    @MainActor
    static func light() {
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
    }
}
#elseif os(macOS)
import AppKit

enum Haptics {
    static let isSupported = false

    @MainActor
    static func selection() {
        NSHapticFeedbackManager.defaultPerformer.perform(.alignment, performanceTime: .default)
    }
}
#endif
