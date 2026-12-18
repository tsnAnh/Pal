import Foundation
import PalProtocol

/// One row of the composer's `/` picker: a skill.
public struct SlashItem: Sendable, Hashable, Identifiable {
    public enum Source: Sendable, Hashable {
        case builtIn
        case plugin
    }

    public var command: String
    public var description: String
    public var isBundled: Bool

    public var id: String { command }
    public var name: String { String(command.dropFirst()) }
    public var label: String { "/" + SlashCatalog.skillPrefix + name }
    public var plugin: String? { name.firstIndex(of: ":").map { String(name[..<$0]) } }
    public var source: Source? { plugin != nil ? .plugin : (isBundled ? .builtIn : nil) }

    public init(command: String, description: String, isBundled: Bool = false) {
        self.command = command
        self.description = description
        self.isBundled = isBundled
    }
}

/// The `/query` the cursor is at the end of; `range` covers the `/` and the query in the draft.
public struct SlashTrigger: Sendable, Equatable {
    public var query: String
    public var range: Range<String.Index>
}

/// A draft after a pick, with the cursor as a character offset into it.
public struct SlashEdit: Sendable, Equatable {
    public var draft: String
    public var cursor: Int
}

/// The `/` picker's pure logic, ported from the desktop composer: `apps/shared/src/slash-score.ts`
/// (tiered scoring) and `desktop-slash-commands.ts` `rankSkillCommands` / `slashCompletionGroup`.
public enum SlashCatalog {
    public static let skillPrefix = "skill:"

    // MARK: Trigger

    /// The `/query` token the cursor sits at the end of, or nil when the picker is closed. The `/` opens
    /// it anywhere in the draft, but only at the start or after whitespace: `a/b`, `https://x` and
    /// `/usr/local` are not skill triggers. The query is the text between that `/` and the cursor.
    public static func trigger(in draft: String, cursor: String.Index? = nil) -> SlashTrigger? {
        let end = cursor ?? draft.endIndex
        var start = end
        while start > draft.startIndex {
            let previous = draft.index(before: start)
            let character = draft[previous]
            if character == "/" {
                let atEdge = previous == draft.startIndex || draft[draft.index(before: previous)].isWhitespace
                return atEdge ? SlashTrigger(query: String(draft[start..<end]), range: previous..<end) : nil
            }
            if character.isWhitespace { return nil }
            start = previous
        }
        return nil
    }

    public static func insertion(for item: SlashItem) -> String {
        item.label + " "
    }

    /// Picks `item` for `trigger`: its `/skill:` form replaces only the typed `/query` and the cursor
    /// lands after the separating space. A space already following the query is that separator, so a
    /// second one is not added and the cursor steps past it; either way the token ends in a space and
    /// the picker stays closed.
    public static func pick(_ item: SlashItem, over trigger: SlashTrigger, in draft: String) -> SlashEdit {
        guard draft[trigger.range.upperBound...].first == " " else {
            return replace(trigger, in: draft, with: insertion(for: item))
        }
        var edit = replace(trigger, in: draft, with: item.label)
        edit.cursor += 1
        return edit
    }

    /// Tab: completes the typed `/query` toward `item` by one more part of its name.
    public static func complete(_ item: SlashItem, over trigger: SlashTrigger, in draft: String) -> SlashEdit {
        replace(trigger, in: draft, with: completion(for: item, query: trigger.query))
    }

    private static func replace(_ trigger: SlashTrigger, in draft: String, with text: String) -> SlashEdit {
        var result = draft
        result.replaceSubrange(trigger.range, with: text)
        let head = draft.distance(from: draft.startIndex, to: trigger.range.lowerBound)
        return SlashEdit(draft: result, cursor: head + text.count)
    }

    public static func completion(for item: SlashItem, query: String) -> String {
        let parts = item.name.split(separator: ":", omittingEmptySubsequences: false)
        let depth = searchTerm(query).split(separator: ":", omittingEmptySubsequences: false).count
        let next = parts.prefix(depth).joined(separator: ":")
        return "/" + skillPrefix + next + (parts.count > depth ? ":" : "")
    }

    // MARK: Parsing

    /// Reads a `commands.catalog` result. Every categorised registry command, hidden categories
    /// included, is excluded; commands that only appear in the flat `pairs` list are skills, ranked by
    /// name.
    public static func parse(_ result: JSONValue) -> [SlashItem] {
        var seen: Set<String> = []
        for category in result["categories"]?.arrayValue ?? [] {
            for pair in category["pairs"]?.arrayValue ?? [] {
                if let entry = commandPair(pair) { seen.insert(entry.command.lowercased()) }
            }
        }
        let skillInfo = result["skills"]?.objectValue ?? [:]
        var skills: [SlashItem] = []
        for pair in result["pairs"]?.arrayValue ?? [] {
            guard let entry = commandPair(pair), seen.insert(entry.command.lowercased()).inserted else { continue }
            let info = skillInfo[entry.command] ?? skillInfo[entry.command.lowercased()]
            let bundled = info?["origin"]?.stringValue == "bundled"
            skills.append(SlashItem(
                command: entry.command,
                description: entry.description,
                isBundled: bundled
            ))
        }
        skills.sort { $0.command.lowercased() < $1.command.lowercased() }
        return skills
    }

    private static func commandPair(_ pair: JSONValue) -> (command: String, description: String)? {
        guard let name = pair[0]?.stringValue, !name.isEmpty else { return nil }
        return (name.hasPrefix("/") ? name : "/" + name, pair[1]?.stringValue ?? "")
    }

    // MARK: Filtering

    /// Items to show for `query`. Empty: every skill, in name order.
    /// Otherwise every match, best score first.
    public static func filter(_ items: [SlashItem], query: String) -> [SlashItem] {
        let normalized = searchTerm(query)
        guard !normalized.isEmpty else { return items }
        var scored: [(index: Int, item: SlashItem, score: Int)] = []
        for (index, item) in items.enumerated() {
            let itemScore: Int = score(item, normalized)
            if itemScore != .max { scored.append((index, item, itemScore)) }
        }
        scored.sort { lhs, rhs in
            lhs.score != rhs.score ? lhs.score < rhs.score : lhs.index < rhs.index
        }
        return scored.map(\.item)
    }

    static func searchTerm(_ query: String) -> String {
        let text = normalize(query)
        if text.hasPrefix(skillPrefix) { return String(text.dropFirst(skillPrefix.count)) }
        return skillPrefix.hasPrefix(text) ? "" : text
    }

    static func normalize(_ query: String) -> String {
        var text = query.trimmingCharacters(in: .whitespacesAndNewlines)
        while text.hasPrefix("/") { text.removeFirst() }
        return text.lowercased()
    }

    /// Lowercased value followed by its alphanumeric word tokens.
    static func tokens(_ value: String) -> [String] {
        let lowered = value.lowercased()
        let words = lowered.split(whereSeparator: { !($0.isASCII && ($0.isLetter || $0.isNumber)) }).map(String.init)
        return [lowered] + words
    }

    /// Lower wins; `Int.max` is no match. Name tokens score 0...2, description tokens 3...5.
    static func score(_ item: SlashItem, _ query: String) -> Int {
        let name = tokens(item.name)
        return min(score(fields: name, query: query, offset: 0), score(fields: tokens(item.description), query: query, offset: 3))
    }

    private static func score(fields: [String], query: String, offset: Int) -> Int {
        if fields.contains(where: { $0 == query || "/" + $0 == query }) { return offset }
        if fields.contains(where: { $0.hasPrefix(query) || ("/" + $0).hasPrefix(query) }) { return offset + 1 }
        if fields.contains(where: { $0.contains(query) }) { return offset + 2 }
        return .max
    }
}
