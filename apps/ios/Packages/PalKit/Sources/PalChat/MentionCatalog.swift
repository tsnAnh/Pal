import Foundation

public struct MentionCandidate: Sendable, Hashable, Identifiable {
    public var id: String
    public var displayName: String
    public var handle: String

    public init(id: String, displayName: String, handle: String) {
        self.id = id
        self.displayName = displayName
        self.handle = handle
    }
}

public struct MentionTrigger: Sendable, Equatable {
    public var query: String
    public var range: Range<String.Index>

    public init(query: String, range: Range<String.Index>) {
        self.query = query
        self.range = range
    }
}

public struct ComposerMention: Sendable, Hashable, Codable {
    public var botID: String
    public var name: String
    public var offset: Int
    public var length: Int { name.count }

    public init(botID: String, name: String, offset: Int) {
        self.botID = botID
        self.name = name
        self.offset = offset
    }

    private enum CodingKeys: String, CodingKey {
        case botID, name, offset
    }
}

public struct MentionEdit: Sendable, Equatable {
    public var draft: String
    public var cursor: Int
    public var mentions: [ComposerMention]

    public init(draft: String, cursor: Int, mentions: [ComposerMention]) {
        self.draft = draft
        self.cursor = cursor
        self.mentions = mentions
    }
}

public enum MentionCatalog {
    public static func trigger(
        in draft: String,
        cursor: String.Index? = nil,
        mentions: [ComposerMention] = []
    ) -> MentionTrigger? {
        let end = cursor ?? draft.endIndex
        var index = end
        while index > draft.startIndex {
            let before = draft.index(before: index)
            let character = draft[before]
            if character.isWhitespace { return nil }
            if character == "@" {
                guard opensAt(before, in: draft, mentions: mentions) else { return nil }
                let query = String(draft[draft.index(after: before)..<end])
                if query.contains(":") || query.contains("/") { return nil }
                return MentionTrigger(query: query, range: before..<end)
            }
            index = before
        }
        return nil
    }

    private static func opensAt(_ at: String.Index, in draft: String, mentions: [ComposerMention]) -> Bool {
        if at == draft.startIndex { return true }
        if draft[draft.index(before: at)].isWhitespace { return true }
        let offset = draft.distance(from: draft.startIndex, to: at)
        return mentions.contains { $0.offset + $0.length == offset }
    }

    public static func candidates(_ all: [MentionCandidate], excluding: Set<String>, query: String) -> [MentionCandidate] {
        let pool = all.filter { !excluding.contains($0.id) }
        let needle = fold(query)
        guard !needle.isEmpty else { return pool }
        var ranked: [RankedCandidate] = []
        for (position, candidate) in pool.enumerated() {
            if let rank = rank(candidate, needle: needle) {
                ranked.append(RankedCandidate(rank: rank, position: position, candidate: candidate))
            }
        }
        ranked.sort { ($0.rank, $0.position) < ($1.rank, $1.position) }
        return ranked.map(\.candidate)
    }

    private static func rank(_ candidate: MentionCandidate, needle: String) -> Int? {
        let name = fold(candidate.displayName)
        if name.hasPrefix(needle) { return 0 }
        let words = name.split { !$0.isLetter && !$0.isNumber }
        if words.contains(where: { $0.hasPrefix(needle) }) { return 1 }
        if name.contains(needle) { return 2 }
        if fold(candidate.handle).contains(needle) { return 3 }
        return nil
    }

    private static func fold(_ text: String) -> String {
        text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
    }

    public static func pick(
        _ candidate: MentionCandidate,
        over trigger: MentionTrigger,
        in draft: String,
        mentions: [ComposerMention]
    ) -> MentionEdit {
        let lower = draft.distance(from: draft.startIndex, to: trigger.range.lowerBound)
        var upperIndex = trigger.range.upperBound
        if upperIndex < draft.endIndex, draft[upperIndex] == " " {
            upperIndex = draft.index(after: upperIndex)
        }
        let upper = draft.distance(from: draft.startIndex, to: upperIndex)
        let name = candidate.displayName
        let inserted = name + " "
        let delta = inserted.count - (upper - lower)
        var kept: [ComposerMention] = []
        for mention in mentions {
            let end = mention.offset + mention.length
            if end <= lower {
                kept.append(mention)
            } else if mention.offset >= upper {
                var shifted = mention
                shifted.offset += delta
                kept.append(shifted)
            }
        }
        kept.append(ComposerMention(botID: candidate.id, name: name, offset: lower))
        kept.sort { $0.offset < $1.offset }
        let text = String(draft[..<trigger.range.lowerBound]) + inserted + String(draft[upperIndex...])
        return MentionEdit(draft: text, cursor: lower + inserted.count, mentions: kept)
    }

    public static func reconcile(old: String, new: String, mentions: [ComposerMention]) -> MentionEdit {
        let before = Array(old)
        let after = Array(new)
        var prefix = 0
        while prefix < before.count, prefix < after.count, before[prefix] == after[prefix] { prefix += 1 }
        var suffix = 0
        while suffix < before.count - prefix, suffix < after.count - prefix,
              before[before.count - 1 - suffix] == after[after.count - 1 - suffix] { suffix += 1 }
        let oldEnd = before.count - suffix
        let deleted = oldEnd - prefix
        let inserted = (after.count - suffix) - prefix
        guard deleted > 0 || inserted > 0 else {
            return MentionEdit(draft: new, cursor: after.count, mentions: mentions)
        }

        var dropped = Set<Int>()
        var survivors: [ComposerMention] = []
        for mention in mentions {
            let start = mention.offset
            let end = start + mention.length
            let reach = inserted == 0 && end < before.count && before[end] == " " ? end + 1 : end
            if deleted > 0, prefix < reach, oldEnd > start {
                if start < prefix { dropped.formUnion(start..<prefix) }
                if end > oldEnd {
                    dropped.formUnion((max(oldEnd, start) - deleted + inserted)..<(end - deleted + inserted))
                }
                continue
            }
            var next = mention
            if deleted == 0, prefix > start, prefix < end { continue }
            if oldEnd <= start { next.offset = start - deleted + inserted }
            survivors.append(next)
        }

        guard !dropped.isEmpty else {
            return MentionEdit(draft: new, cursor: prefix + inserted, mentions: survivors)
        }
        func shrunk(_ position: Int) -> Int { position - dropped.filter { $0 < position }.count }
        let text = String(after.enumerated().filter { !dropped.contains($0.offset) }.map(\.element))
        let adjusted = survivors.map { mention -> ComposerMention in
            var moved = mention
            moved.offset = shrunk(mention.offset)
            return moved
        }
        return MentionEdit(draft: text, cursor: shrunk(prefix + inserted), mentions: adjusted)
    }

    public static func ids(in draft: String, mentions: [ComposerMention]) -> [String] {
        let characters = Array(draft)
        var seen = Set<String>()
        var result: [String] = []
        for mention in mentions.sorted(by: { $0.offset < $1.offset }) {
            let end = mention.offset + mention.length
            guard mention.offset >= 0, end <= characters.count,
                  Array(characters[mention.offset..<end]) == Array(mention.name),
                  seen.insert(mention.botID).inserted
            else { continue }
            result.append(mention.botID)
        }
        return result
    }
}

private struct RankedCandidate {
    let rank: Int
    let position: Int
    let candidate: MentionCandidate
}
