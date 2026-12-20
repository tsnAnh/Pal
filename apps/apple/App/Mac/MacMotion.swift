#if os(macOS)
import AppKit
import SwiftUI

enum MacMotion {
    enum Surface {
        case panel
        case palette
    }

    static let panelIn: TimeInterval = 0.16
    static let panelOut: TimeInterval = 0.10
    static let panelRise: CGFloat = 8
    static let paneSlide: TimeInterval = 0.25
    static let paletteFade: TimeInterval = 0.08
    static let pageChange: TimeInterval = 0.16

    static var systemReducesMotion: Bool {
        NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
    }

    static func animation(_ surface: Surface, reduceMotion: Bool) -> Animation? {
        switch surface {
        case .panel: reduceMotion ? nil : .easeOut(duration: panelIn)
        case .palette: .easeOut(duration: paletteFade)
        }
    }

    static func transition(_ surface: Surface, reduceMotion: Bool) -> AnyTransition {
        switch surface {
        case .panel where reduceMotion: .identity
        case .panel:
            .asymmetric(
                insertion: .opacity.combined(with: .offset(y: panelRise)).animation(.easeOut(duration: panelIn)),
                removal: .opacity.combined(with: .offset(y: panelRise)).animation(.easeIn(duration: panelOut))
            )
        case .palette: .opacity.animation(.easeOut(duration: paletteFade))
        }
    }

    static func scrim(_ surface: Surface, reduceMotion: Bool) -> AnyTransition {
        switch surface {
        case .panel where reduceMotion: .identity
        case .panel:
            .asymmetric(
                insertion: .opacity.animation(.easeOut(duration: panelIn)),
                removal: .opacity.animation(.easeIn(duration: panelOut))
            )
        case .palette: .opacity.animation(.easeOut(duration: paletteFade))
        }
    }

    static func pane(reduceMotion: Bool) -> Animation? {
        reduceMotion ? nil : .smooth(duration: paneSlide)
    }

    static var systemPane: Animation? {
        pane(reduceMotion: systemReducesMotion)
    }

    static func page(reduceMotion: Bool) -> Animation {
        reduceMotion ? .easeOut(duration: paletteFade) : .easeInOut(duration: pageChange)
    }
}

private struct MacMotionAnimation<Value: Equatable>: ViewModifier {
    let surface: MacMotion.Surface
    let value: Value

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content.animation(MacMotion.animation(surface, reduceMotion: reduceMotion), value: value)
    }
}

private struct MacMotionPage<Value: Equatable>: ViewModifier {
    let value: Value

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content.animation(MacMotion.page(reduceMotion: reduceMotion), value: value)
    }
}

private struct MacMotionTransition: ViewModifier {
    let surface: MacMotion.Surface
    let scrim: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content.transition(
            scrim ? MacMotion.scrim(surface, reduceMotion: reduceMotion) : MacMotion.transition(surface, reduceMotion: reduceMotion)
        )
    }
}

extension View {
    func macMotion<Value: Equatable>(_ surface: MacMotion.Surface, value: Value) -> some View {
        modifier(MacMotionAnimation(surface: surface, value: value))
    }

    func macPageMotion<Value: Equatable>(value: Value) -> some View {
        modifier(MacMotionPage(value: value))
    }

    func macTransition(_ surface: MacMotion.Surface, scrim: Bool = false) -> some View {
        modifier(MacMotionTransition(surface: surface, scrim: scrim))
    }
}
#endif
