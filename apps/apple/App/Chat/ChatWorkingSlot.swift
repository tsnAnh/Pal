import PalDesign
import SwiftUI

struct ChatWorkingSlot<Content: View>: View {
    let isShown: Bool
    private let content: Content

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isBuilt: Bool
    @State private var openness: Double

    init(isShown: Bool, @ViewBuilder content: () -> Content) {
        self.isShown = isShown
        self.content = content()
        _isBuilt = State(initialValue: isShown)
        _openness = State(initialValue: isShown ? 1 : 0)
    }

    private var pop: PalMotion.Pop { PalMotion.Pop(reduceMotion: reduceMotion) }

    private var scale: CGFloat {
        pop == .scaleFade ? PalMotion.popScale + (1 - PalMotion.popScale) * openness : 1
    }

    var body: some View {
        CollapsingSlotLayout(openness: openness) {
            if isBuilt {
                content
                    .opacity(openness)
                    .scaleEffect(scale)
                    .transition(pop.transition)
            }
        }
        .clipped()
        .onChange(of: isShown) { _, shown in
            if shown { open() } else { close() }
        }
    }

    private func open() {
        withAnimation(pop.animation) {
            isBuilt = true
            openness = 1
        }
    }

    private func close() {
        withAnimation(PalMotion.Settle.collapse, completionCriteria: .removed) {
            openness = 0
        } completion: {
            guard openness == 0 else { return }
            var transaction = Transaction()
            transaction.disablesAnimations = true
            withTransaction(transaction) { isBuilt = false }
        }
    }
}

private struct CollapsingSlotLayout: Layout {
    var openness: Double

    var animatableData: Double {
        get { openness }
        set { openness = newValue }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard let content = subviews.first else { return .zero }
        let size = content.sizeThatFits(proposal)
        return CGSize(width: size.width, height: size.height * openness)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, anchor: .topLeading, proposal: ProposedViewSize(width: bounds.width, height: nil))
    }
}
