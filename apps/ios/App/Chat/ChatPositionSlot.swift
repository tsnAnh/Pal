import SwiftUI

@MainActor
@Observable
final class ChatPositionSlot {
    @ObservationIgnored private var stored: ScrollPosition

    init(_ initial: ScrollPosition) {
        stored = initial
    }

    var current: ScrollPosition {
        get {
            access(keyPath: \.current)
            return stored
        }
        set {
            withMutation(keyPath: \.current) { stored = newValue }
        }
    }

    var binding: Binding<ScrollPosition> {
        Binding(get: { self.current }, set: { self.stored = $0 })
    }
}

extension ChatScrollController {
    var position: ScrollPosition {
        get { slot.current }
        set { slot.current = newValue }
    }
}
