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
    public var usage: Int
    public var isBundled: Bool

    public var id: String { command }
    public var name: String { String(command.dropFirst()) }
    public var label: String { "/" + SlashCatalog.skillPrefix + name }
    public var plugin: String? { name.firstIndex(of: ":").map { String(name[..<$0]) } }
    public var source: Source? { plugin != nil ? .plugin : (isBundled ? .builtIn : nil) }
    /// A bundled skill never run: hidden from the bare `/` list, still found by typing.
    public var isUnusedBundled: Bool { isBundled && usage == 0 }

    public init(command: String, description: String, usage: Int = 0, isBundled: Bool = false) {
        self.command = command
        self.description = description
        self.usage = usage
        self.isBundled = isBundled
    }
}

/// The `/` picker's pure logic, ported from the desktop composer: `apps/shared/src/slash-score.ts`
/// (tiered scoring), `slash-input.ts` (a `/` at position 0 is a command), and
/// `desktop-slash-commands.ts` `rankSkillCommands` / `slashCompletionGroup`.
public enum SlashCatalog {
    public static let skillPrefix = "skill:"

    // MARK: Trigger

    /// The name typed after a leading `/`, or nil when the picker is closed. Open only while `/` is the
    /// first character and no whitespace or second slash follows: past the command name the text is an
    /// argument, and `/usr/local` is a path.
    public static func query(in draft: String) -> String? {
        guard draft.first == "/" else { return nil }
        let rest = draft.dropFirst()
        guard !rest.contains(where: { $0.isWhitespace || $0 == "/" }) else { return nil }
        return String(rest)
    }

    public static func insertion(for item: SlashItem) -> String {
        item.command + " "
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
    /// usage as `rankSkillCommands` does.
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
            let usage = info?["usage"]?.intValue ?? 0
            let bundled = info?["origin"]?.stringValue == "bundled"
            skills.append(SlashItem(
                command: entry.command,
                description: entry.description,
                usage: usage,
                isBundled: bundled
            ))
        }
        skills.sort { $0.usage != $1.usage ? $0.usage > $1.usage : $0.command < $1.command }
        return skills
    }

    private static func commandPair(_ pair: JSONValue) -> (command: String, description: String)? {
        guard let name = pair[0]?.stringValue, !name.isEmpty else { return nil }
        return (name.hasPrefix("/") ? name : "/" + name, pair[1]?.stringValue ?? "")
    }

    // MARK: Filtering

    /// Items to show for `query`. Empty: skills in catalog order, never-used bundled skills dropped.
    /// Otherwise every match, best score first.
    public static func filter(_ items: [SlashItem], query: String) -> [SlashItem] {
        let normalized = searchTerm(query)
        guard !normalized.isEmpty else { return items.filter { !$0.isUnusedBundled } }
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
