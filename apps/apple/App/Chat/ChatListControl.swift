import PalChat
import SwiftUI

@MainActor
@Observable
final class ChatListControl {
    private(set) var showsJumpButton = false
    private(set) var unseen = 0
    private(set) var wantsOlder = false
    @ObservationIgnored weak var coordinator: ChatListCoordinator?
    @ObservationIgnored private var pending: Intent?

    enum Intent: Equatable {
        case jumpToBottom(animated: Bool)
        case sent(animated: Bool)
        case reveal(String)
    }

    var isFollowing: Bool { coordinator?.layout.isFollowing ?? true }

    func jumpToBottom(animated: Bool) {
        send(.jumpToBottom(animated: animated))
    }

    func sent(animated: Bool) {
        send(.sent(animated: animated))
    }

    func reveal(_ id: String) {
        send(.reveal(id))
    }

    func attach(_ coordinator: ChatListCoordinator) {
        self.coordinator = coordinator
        if let pending {
            self.pending = nil
            coordinator.handle(pending)
        }
    }

    func publish(_ layout: ChatListLayout) {
        if showsJumpButton != layout.showsJumpButton { showsJumpButton = layout.showsJumpButton }
        if unseen != layout.unseen { unseen = layout.unseen }
        if wantsOlder != layout.wantsOlder { wantsOlder = layout.wantsOlder }
    }

    private func send(_ intent: Intent) {
        guard let coordinator else {
            pending = intent
            return
        }
        coordinator.handle(intent)
    }
}
