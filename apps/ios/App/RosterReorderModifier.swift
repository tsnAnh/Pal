import SwiftUI

private struct MovesUpdatedBotsToTop: ViewModifier {
    let roster: RosterModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content
            .onScrollPhaseChange { _, phase in roster.holdReorder(phase != .idle) }
            .onDisappear { roster.holdReorder(false) }
            .animation(reduceMotion ? nil : .snappy(duration: 0.25), value: roster.bots.map(\.name))
    }
}

extension View {
    func movesUpdatedBotsToTop(in roster: RosterModel) -> some View {
        modifier(MovesUpdatedBotsToTop(roster: roster))
    }
}
