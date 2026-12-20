import PalRoster
import SwiftUI

@MainActor
@Observable
final class RenameBotModel {
    let bot: BotRow
    private let roster: RosterModel

    var name: String {
        didSet { if name != oldValue { failure = nil } }
    }

    private(set) var isSaving = false
    private(set) var failure: BotAdminError?

    init(bot: BotRow, roster: RosterModel) {
        self.bot = bot
        self.roster = roster
        name = bot.displayName
    }

    var nameState: BotNameState {
        BotNameState(
            renaming: name, current: bot.displayName, takenSlugs: takenSlugs,
            refusal: failure == .invalidName ? .invalid : nil
        )
    }

    private var takenSlugs: Set<String> {
        let others = roster.bots.filter { $0.name != bot.name }
        return Set(others.map(\.name)).union(others.map { BotIdentity.slug(from: $0.displayName) })
    }

    var canSave: Bool { nameState.allowsSubmit && !isSaving }

    var failureMessage: LocalizedStringKey? {
        switch failure {
        case .permissionDenied: "This device isn't allowed to change bots."
        case .botNotFound: "That bot no longer exists."
        case .conflict: "Another device changed this bot at the same time. Try again."
        case nil, .invalidName: nil
        default: "Couldn't rename the bot. Try again."
        }
    }

    func save() async -> Bool {
        guard canSave else { return false }
        isSaving = true
        failure = nil
        defer { isSaving = false }
        do {
            try await roster.rename(bot, to: name)
            roster.pushChatIcon(for: bot.name, spec: bot.spec)
            return true
        } catch is CancellationError {
            return false
        } catch {
            failure = BotAdminError.classify(error)
            return false
        }
    }
}
