import PalDesign
import PalRoster
import PalSettings
import SwiftUI

typealias SearchResultRow = SearchRow<SettingsDestination>

extension SearchRow where Setting == SettingsDestination {
    var title: String {
        switch self {
        case .item(.bot(let hit)): hit.displayName
        case .item(.message(let hit)): hit.botDisplayName
        case .item(.groupChat(let hit)): hit.name
        case .item(.file(let hit)): hit.title
        case .item(.routine(let hit)): hit.name
        case .setting(let destination): destination.sidebarTitle
        }
    }

    var subtitle: String? {
        switch self {
        case .item(.bot): nil
        case .item(.message(let hit)): hit.snippet
        case .item(.groupChat(let hit)): hit.memberNames.formatted(.list(type: .and, width: .narrow))
        case .item(.file(let hit)): hit.subtitle
        case .item(.routine(let hit)): hit.schedule
        case .setting: nil
        }
    }

    var kindLabel: String {
        switch self {
        case .item(.bot): String(localized: "Bot")
        case .item(.message(let hit)): hit.timestamp.map { RosterTimestamp.label(for: $0) } ?? String(localized: "Message")
        case .item(.groupChat): String(localized: "Group")
        case .item(.file): String(localized: "File")
        case .item(.routine): String(localized: "Routine")
        case .setting: String(localized: "Setting")
        }
    }

    var botName: String? {
        switch self {
        case .item(.bot(let hit)): hit.botName
        case .item(.message(let hit)): hit.botName
        default: nil
        }
    }

    var isOpenable: Bool {
        switch self {
        case .item(let item): item.isOpenable
        case .setting: true
        }
    }

    var symbol: String? {
        switch self {
        case .item(.file(let hit)): hit.symbol
        case .item(.routine): "clock"
        case .setting(let destination): destination.symbol
        default: nil
        }
    }

    var accessibilityIdentifier: String {
        switch self {
        case .item(let item): SearchView.identifier(of: item)
        case .setting(let destination): "setting-\(destination.rawValue)"
        }
    }
}

private extension FileHit {
    var symbol: String {
        switch kind {
        case .link: "link"
        case .media: "photo"
        case .file, .other: "doc"
        }
    }
}

extension SearchScope {
    var title: String {
        switch self {
        case .all: String(localized: "All")
        case .messages: String(localized: "Messages")
        case .bots: String(localized: "Bots")
        case .groupChats: String(localized: "Group Chats")
        case .files: String(localized: "Files")
        case .routines: String(localized: "Routines")
        }
    }
}

extension SearchSectionID {
    var title: LocalizedStringKey {
        switch self {
        case .bots: "Bots"
        case .messages: "Chats"
        case .groupChats: "Group chats"
        case .files: "Files"
        case .routines: "Routines"
        case .settings: "Settings"
        }
    }
}

extension SettingsDestination {
    static func searchResults(for query: String, availability: SettingsAvailability) -> [SettingsDestination] {
        guard !SettingsSearch.needle(query).isEmpty else { return [] }
        return switch SettingsPlatform.current {
        case .mac: macSidebar(query: query, availability: availability)
        case .phone: allCases.filter { $0.isOffered(on: .phone, availability) && $0.matches(query) }
        }
    }
}
