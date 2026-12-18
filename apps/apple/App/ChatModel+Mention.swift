import Foundation
import Observation
import PalChat
import PalProtocol

struct MentionNotice: Identifiable, Equatable {
    enum Kind: Equatable {
        case added
        case offline
        case failed
    }

    let botID: String
    let name: String
    let kind: Kind

    var id: String { botID }
}

@MainActor
@Observable
final class MentionTracker {
    static let noticeDuration = Duration.seconds(8)

    private(set) var notices: [MentionNotice] = []
    @ObservationIgnored private var inChat: Set<String> = []
    @ObservationIgnored private var expiry: Task<Void, Never>?

    func record(_ outcomes: [MentionOutcome], name: (String) -> String?) {
        var fresh: [MentionNotice] = []
        for outcome in outcomes {
            guard let name = name(outcome.botID) else { continue }
            switch outcome.status {
            case .delivered:
                if inChat.insert(outcome.botID).inserted { fresh.append(MentionNotice(botID: outcome.botID, name: name, kind: .added)) }
            case .offline:
                inChat.insert(outcome.botID)
                fresh.append(MentionNotice(botID: outcome.botID, name: name, kind: .offline))
            case .failed:
                fresh.append(MentionNotice(botID: outcome.botID, name: name, kind: .failed))
            }
        }
        guard !fresh.isEmpty else { return }
        notices = fresh
        expiry?.cancel()
        expiry = Task { [weak self] in
            try? await Task.sleep(for: Self.noticeDuration)
            guard !Task.isCancelled else { return }
            self?.notices = []
        }
    }

    func dismiss() {
        expiry?.cancel()
        notices = []
    }
}

extension ChatModel {
    var slashItems: [SlashItem] { links.slashSkills.items(for: openedBot.name) }

    func mentionableBots() -> [MentionBot] {
        roster.bots.filter { !$0.isHidden && $0.name != openedBot.name }.map(MentionBot.init)
    }

    func reportMentions(_ result: DeliveryResult) {
        guard case .admitted(let status) = result, !status.mentionOutcomes.isEmpty else { return }
        mentionTracker.record(status.mentionOutcomes) { roster.bot(named: $0)?.displayName }
    }
}
