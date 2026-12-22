import PalChat
import SwiftUI

struct MentionComposerState {
    var records: [ComposerMention] = []
    var selectedID: MentionBot.ID?
    var synced: String?
}

struct MentionMenuContent {
    let trigger: MentionTrigger
    let rows: [MentionBot]
    let empty: MentionEmptyState?
}

extension TextSelection {
    init(after edit: MentionEdit) {
        self.init(insertionPoint: edit.draft.index(edit.draft.startIndex, offsetBy: edit.cursor))
    }
}

extension ChatComposer {
    private var taggedBotIDs: Set<String> { Set(MentionCatalog.ids(in: draft, mentions: mention.records)) }

    var composerBots: ComposerBots {
        guard !mention.records.isEmpty, let bots = mentionBots?() else { return ComposerBots(mentions: mention.records) }
        let tagged = Set(mention.records.map(\.botID))
        let specs = bots.filter { tagged.contains($0.id) }.map { ($0.id, $0.spec) }
        return ComposerBots(mentions: mention.records, specs: Dictionary(specs, uniquingKeysWith: { first, _ in first }))
    }

    private var mentionTrigger: MentionTrigger? {
        guard mentionBots != nil, dismissedDraft != draft else { return nil }
        switch selection?.indices {
        case nil:
            return MentionCatalog.trigger(in: draft, mentions: mention.records)
        case .selection(let range)? where range.isEmpty && range.lowerBound <= draft.endIndex:
            return MentionCatalog.trigger(in: draft, cursor: range.lowerBound, mentions: mention.records)
        default:
            return nil
        }
    }

    var mentionState: MentionMenuContent? {
        guard let trigger = mentionTrigger, let bots = mentionBots?() else { return nil }
        let tagged = taggedBotIDs
        let byID = Dictionary(bots.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        let rows = MentionCatalog.candidates(bots.map(\.candidate), excluding: tagged, query: trigger.query).compactMap { byID[$0.id] }
        let empty: MentionEmptyState? = if !rows.isEmpty {
            nil
        } else if bots.isEmpty {
            .noOthers
        } else if bots.allSatisfy({ tagged.contains($0.id) }) {
            .allTagged
        } else {
            .noMatch
        }
        return MentionMenuContent(trigger: trigger, rows: rows, empty: empty)
    }

    var selectedMention: MentionBot? {
        guard let rows = mentionState?.rows else { return nil }
        return rows.first { $0.id == mention.selectedID } ?? rows.first
    }

    func mentionPresentation(over composer: Anchor<CGRect>) -> MentionMenuPresentation? {
        mentionState.map {
            MentionMenuPresentation(bots: $0.rows, empty: $0.empty, selection: selectedMention?.id, pick: pickMention, composer: composer)
        }
    }

    func handleMentionKey(_ press: ComposerKeyPress) -> Bool {
        guard let state = mentionState, press.modifiers.isDisjoint(with: [.command, .control, .option, .shift]), !isComposingText else { return false }
        switch press.key {
        case .escape:
            dismissedDraft = draft
            return true
        case .up, .down:
            guard !state.rows.isEmpty else { return false }
            let current = state.rows.firstIndex { $0.id == selectedMention?.id } ?? 0
            let next = min(max(current + (press.key == .up ? -1 : 1), 0), state.rows.count - 1)
            mention.selectedID = state.rows[next].id
            return true
        case .tab:
            guard let item = selectedMention else { return false }
            pickMention(item)
            return true
        case .return:
            return false
        }
    }

    func pickMention(_ bot: MentionBot) {
        guard let trigger = mentionState?.trigger else { return }
        let edit = MentionCatalog.pick(bot.candidate, over: trigger, in: draft, mentions: mention.records)
        mention.records = edit.mentions
        mention.synced = edit.draft
        mention.selectedID = nil
        draft = edit.draft
        selection = TextSelection(after: edit)
        dismissedDraft = nil
        focused.wrappedValue = true
    }

    func reconcileMentions(from old: String, to new: String) {
        mention.selectedID = nil
        if new.isEmpty {
            mention = MentionComposerState()
            return
        }
        if new == mention.synced {
            mention.synced = nil
            return
        }
        guard !mention.records.isEmpty else { return }
        let edit = MentionCatalog.reconcile(old: old, new: new, mentions: mention.records)
        mention.records = edit.mentions
        guard edit.draft != new else { return }
        mention.synced = edit.draft
        draft = edit.draft
        selection = TextSelection(after: edit)
    }
}
