import Foundation

public enum SearchSectionID: Int, CaseIterable, Sendable, Hashable {
    case bots
    case messages
    case groupChats
    case files
    case routines
    case settings

    public init?(_ scope: SearchScope) {
        switch scope {
        case .all: return nil
        case .bots: self = .bots
        case .messages: self = .messages
        case .groupChats: self = .groupChats
        case .files: self = .files
        case .routines: self = .routines
        }
    }
}

public enum SearchRow<Setting: RawRepresentable & Hashable & Sendable>: Hashable, Sendable, Identifiable where Setting.RawValue == String {
    case item(SearchItem)
    case setting(Setting)

    public var id: String {
        switch self {
        case .item(let item): item.id
        case .setting(let setting): "setting:\(setting.rawValue)"
        }
    }
}

public struct SearchSection<Setting: RawRepresentable & Hashable & Sendable>: Hashable, Sendable, Identifiable where Setting.RawValue == String {
    public var id: SearchSectionID
    public var rows: [SearchRow<Setting>]

    public init(id: SearchSectionID, rows: [SearchRow<Setting>]) {
        self.id = id
        self.rows = rows
    }
}

public enum SearchResults {
    public static func sections<Setting: RawRepresentable & Hashable & Sendable>(
        items: [SearchItem], settings: [Setting], scope: SearchScope, query: String
    ) -> [SearchSection<Setting>] where Setting.RawValue == String {
        let allowed = Set(scope.sources)
        let shown = items.filter { allowed.contains($0.scope) }
        var sections = SearchSectionID.allCases.compactMap { id -> SearchSection<Setting>? in
            let rows = shown.filter { SearchSectionID($0.scope) == id }.map(SearchRow<Setting>.item)
            return rows.isEmpty ? nil : SearchSection(id: id, rows: rows)
        }
        if scope == .all, !settings.isEmpty, !query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            sections.append(SearchSection(id: .settings, rows: settings.map(SearchRow<Setting>.setting)))
        }
        return sections
    }
}

extension SearchItem {
    public var isOpenable: Bool {
        switch self {
        case .file(let hit): hit.assetRef != nil || hit.webURL != nil
        case .bot, .message, .groupChat, .routine: true
        }
    }
}

extension FileHit {
    public var webURL: URL? {
        guard let url = url.flatMap(URL.init(string:)), let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https",
              url.host() != nil
        else { return nil }
        return url
    }
}
