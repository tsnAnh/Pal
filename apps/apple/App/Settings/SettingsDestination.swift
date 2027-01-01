import Foundation
import PalBotProfile
import PalSettings

enum SettingsPlatform: CaseIterable, Hashable {
    case phone
    case mac

    static var current: SettingsPlatform {
        #if os(macOS)
        .mac
        #else
        .phone
        #endif
    }
}

enum SettingsGroup: String, CaseIterable, Identifiable {
    case you
    case bots
    case server
    case device
    case help

    var id: Self { self }

    @MainActor
    var title: String {
        switch self {
        case .you: String(localized: "You")
        case .bots: String(localized: "Bots")
        case .server: String(localized: "Your server")
        case .device:
            switch DeviceInfo.formFactor {
            case .phone: String(localized: "This iPhone")
            case .pad: String(localized: "This iPad")
            case .mac: String(localized: "This Mac")
            case .other: String(localized: "This device")
            }
        case .help: String(localized: "Help")
        }
    }

    var captionIdentifier: String { "settings-\(rawValue)-caption" }
}

struct SettingsAvailability: Equatable {
    var notificationsOn: Bool
    var codemodeSupported: Bool
    var connectorAccessSupported: Bool
}

enum SettingsPresentation {
    case page
    case inline
}

struct SettingsPlatformException {
    let platforms: Set<SettingsPlatform>
    let reason: String
}

enum SettingsDestination: String, CaseIterable, Identifiable, Hashable {
    case general
    case account
    case changePassword
    case apps
    case appAccess
    case usage
    case botModels
    case modelProviders
    case speechMemory
    case importMemory
    case timeZone
    case codemode
    case botComputer
    case storage
    case vault
    case hostUpdate
    case hermesService
    case publicAccess
    case hostKit
    case claudeLogin
    case githubToken
    case devices
    case notifications
    case botNotifications
    case appearance
    case shortcuts
    case updates
    case feedback
    case diagnostics
    case dataSharing

    var id: Self { self }

    var title: String {
        switch self {
        case .general: String(localized: "General")
        case .account: String(localized: "Account")
        case .changePassword: ChangePasswordCopy.title
        case .apps: String(localized: "Apps")
        case .appAccess: String(localized: "App permissions", table: "PermissionAccess")
        case .usage: String(localized: "Usage")
        case .botModels: String(localized: "Bot models")
        case .modelProviders: String(localized: "Model providers")
        case .speechMemory: String(localized: "Voice and memory")
        case .importMemory: String(localized: "Import Memory")
        case .timeZone: String(localized: "Time Zone")
        case .codemode: CodemodeCopy.title
        case .botComputer: String(localized: "Bot Computer")
        case .storage: StorageCopy.title
        case .vault: String(localized: "Vault")
        case .hostUpdate: String(localized: "Update")
        case .hermesService: String(localized: "Server")
        case .publicAccess: PublicAccessCopy.title
        case .hostKit: HostKitCopy.title
        case .claudeLogin: ClaudeLoginCopy.title
        case .githubToken: GitHubTokenCopy.title
        case .devices: String(localized: "Manage your devices")
        case .notifications: String(localized: "Notifications")
        case .botNotifications: String(localized: "Notifications by Bot")
        case .appearance: String(localized: "Appearance")
        case .shortcuts: String(localized: "Shortcuts")
        case .updates: String(localized: "Updates")
        case .feedback: String(localized: "Send Feedback")
        case .diagnostics: DiagnosticsCopy.title
        case .dataSharing: String(localized: "Data sharing")
        }
    }

    var sidebarTitle: String {
        switch self {
        case .modelProviders: String(localized: "Providers")
        case .claudeLogin: String(localized: "Claude")
        case .githubToken: String(localized: "GitHub")
        case .botComputer: String(localized: "Computer")
        default: title
        }
    }

    var symbol: String {
        switch self {
        case .general: "circle.lefthalf.filled"
        case .account: "person"
        case .changePassword: "lock.rotation"
        case .apps: "square.grid.2x2"
        case .appAccess: "checkmark.shield"
        case .usage: "chart.bar"
        case .botModels: "cpu"
        case .modelProviders: "cube"
        case .speechMemory: "waveform"
        case .importMemory: "square.and.arrow.down"
        case .timeZone: "globe.americas"
        case .codemode: "curlybraces"
        case .botComputer: "desktopcomputer"
        case .storage: "internaldrive"
        case .vault: "lock"
        case .hostUpdate: "arrow.triangle.2.circlepath"
        case .hermesService: "server.rack"
        case .publicAccess: "globe"
        case .hostKit: "shippingbox"
        case .claudeLogin: "key"
        case .githubToken: "chevron.left.forwardslash.chevron.right"
        case .devices: "iphone"
        case .notifications: "bell"
        case .botNotifications: "bell.badge"
        case .appearance: "paintpalette"
        case .shortcuts: "keyboard"
        case .updates: "arrow.down.circle"
        case .feedback: "envelope"
        case .diagnostics: "stethoscope"
        case .dataSharing: "hand.raised"
        }
    }

    var group: SettingsGroup {
        switch self {
        case .general, .account, .changePassword: .you
        case .apps, .appAccess, .usage, .botModels, .modelProviders, .speechMemory, .importMemory, .timeZone, .codemode: .bots
        case .botComputer, .storage, .vault, .hostUpdate, .hermesService, .publicAccess, .hostKit, .claudeLogin, .githubToken, .devices: .server
        case .notifications, .botNotifications, .appearance, .shortcuts, .updates: .device
        case .feedback, .diagnostics, .dataSharing: .help
        }
    }

    var subtitle: String? {
        switch self {
        case .apps: String(localized: "Search plugins")
        case .vault: SettingsCopy.vaultSubtitle
        case .publicAccess: PublicAccessCopy.rowSubtitle
        case .hostKit: HostKitCopy.rowSubtitle
        case .claudeLogin: ClaudeLoginCopy.rowSubtitle
        case .githubToken: GitHubTokenCopy.rowSubtitle
        case .botNotifications: String(localized: "Choose which Bots can notify you")
        case .diagnostics: DiagnosticsCopy.rowSubtitle
        default: nil
        }
    }

    var keywords: [String] {
        switch self {
        case .general: [String(localized: "Name"), String(localized: "Photo"), String(localized: "About you")]
        case .account: [String(localized: "Password"), String(localized: "Sign Out"), String(localized: "Photo"), String(localized: "Name")]
        case .changePassword: [String(localized: "Password")]
        case .apps: [String(localized: "Connect apps"), String(localized: "Connectors"), String(localized: "Skills"), String(localized: "Integrations")]
        case .appAccess: [String(localized: "Permissions"), String(localized: "Connectors"), String(localized: "Allow")]
        case .usage: [String(localized: "Billing"), String(localized: "Limits"), String(localized: "Plan")]
        case .botModels: [String(localized: "Model"), String(localized: "Reasoning effort")]
        case .modelProviders: [String(localized: "Providers"), String(localized: "Model"), String(localized: "API key")]
        case .speechMemory: [String(localized: "Voice"), String(localized: "Memory"), String(localized: "Speech")]
        case .importMemory: [String(localized: "Memory"), String(localized: "Import")]
        case .timeZone: [String(localized: "Set Time Zone Automatically"), String(localized: "Clock")]
        case .codemode: [String(localized: "Connected apps")]
        case .botComputer: [String(localized: "Computer"), String(localized: "Disk"), String(localized: "Reset")]
        case .storage: [String(localized: "Disk"), String(localized: "Space"), String(localized: "Clean up"), String(localized: "Limit")]
        case .vault: [String(localized: "Passwords"), String(localized: "Cards"), String(localized: "Logins")]
        case .hostUpdate: [String(localized: "Version"), String(localized: "Upgrade")]
        case .hermesService: [String(localized: "Restart"), String(localized: "Status"), String(localized: "Logs")]
        case .publicAccess: [String(localized: "Tunnel"), String(localized: "Address"), String(localized: "Webhook")]
        case .hostKit: [String(localized: "Version"), String(localized: "Update")]
        case .claudeLogin: [String(localized: "Sign in"), String(localized: "Token")]
        case .githubToken: [String(localized: "Sign in"), String(localized: "Token")]
        case .devices: [String(localized: "Devices"), String(localized: "Sign out")]
        case .notifications: [String(localized: "Push"), String(localized: "Alerts")]
        case .botNotifications: [String(localized: "Notifications"), String(localized: "Alerts")]
        case .appearance: [String(localized: "Theme"), String(localized: "Language"), String(localized: "Dark"), String(localized: "Haptics")]
        case .shortcuts: [String(localized: "Keyboard")]
        case .updates: [String(localized: "Version"), String(localized: "Pal Updates")]
        case .feedback: [String(localized: "Report"), String(localized: "Bug")]
        case .diagnostics: [String(localized: "Problems"), String(localized: "Errors")]
        case .dataSharing: [String(localized: "Privacy"), String(localized: "Analytics"), String(localized: "Usage data")]
        }
    }

    var isTile: Bool {
        switch self {
        case .apps, .usage, .botModels, .botComputer, .vault, .notifications: true
        default: false
        }
    }

    var presentation: SettingsPresentation {
        switch self {
        case .notifications, .codemode: .inline
        default: .page
        }
    }

    var macPage: SettingsDestination {
        switch self {
        case .changePassword: .account
        case .importMemory: .speechMemory
        case .timeZone, .appearance, .dataSharing: .general
        case .devices: .botComputer
        case .notifications: .botNotifications
        default: self
        }
    }

    var linkIdentifier: String { "settings\(rawValue.prefix(1).uppercased())\(rawValue.dropFirst())Row" }

    var rowIdentifier: String {
        switch self {
        case .notifications: "settingsNotificationsToggle"
        case .codemode: "settingsCodemodeToggle"
        default: linkIdentifier
        }
    }

    var tileIdentifier: String { "settingsTile-\(rawValue)" }
}

extension SettingsDestination {
    static let platformExceptions: [SettingsDestination: SettingsPlatformException] = [
        .general: SettingsPlatformException(
            platforms: [.mac], reason: "The iPhone root list is the General page: tiles first, then the grouped lists."
        ),
        .shortcuts: SettingsPlatformException(platforms: [.mac], reason: "Keyboard shortcuts need a hardware keyboard and a menu bar."),
        .updates: SettingsPlatformException(platforms: [.mac], reason: "The iPhone app updates through the App Store."),
    ]

    static var platformReasons: [SettingsDestination: String] { platformExceptions.mapValues(\.reason) }

    var platforms: Set<SettingsPlatform> { Self.platformExceptions[self]?.platforms ?? Set(SettingsPlatform.allCases) }

    func isAvailable(_ availability: SettingsAvailability) -> Bool {
        switch self {
        case .botNotifications: availability.notificationsOn
        case .codemode: availability.codemodeSupported
        case .appAccess: availability.connectorAccessSupported
        default: true
        }
    }

    func isOffered(on platform: SettingsPlatform, _ availability: SettingsAvailability) -> Bool {
        platforms.contains(platform) && isAvailable(availability)
    }

    var searchTerms: [String] { [title, sidebarTitle, subtitle].compactMap { $0 } + keywords }

    func matches(_ query: String) -> Bool { SettingsSearch.matches(query, terms: searchTerms) }
}

extension SettingsDestination {
    @MainActor
    static func listed(
        in group: SettingsGroup, query: String, platform: SettingsPlatform, availability: SettingsAvailability
    ) -> [SettingsDestination] {
        let searching = !SettingsSearch.needle(query).isEmpty
        let groupMatches = searching && SettingsSearch.matches(query, terms: [group.title])
        return allCases.filter {
            $0.group == group && $0.isOffered(on: platform, availability) && (searching || !$0.isTile)
                && (!searching || groupMatches || $0.matches(query))
        }
    }

    static func tiles(platform: SettingsPlatform, availability: SettingsAvailability) -> [SettingsDestination] {
        allCases.filter { $0.isTile && $0.isOffered(on: platform, availability) }
    }

    private static let macSidebarOrder: [SettingsDestination] = [
        .general, .account, .apps, .appAccess, .modelProviders, .claudeLogin, .botModels, .speechMemory, .usage, .botComputer, .storage, .vault,
        .hermesService, .hostUpdate, .hostKit, .githubToken, .codemode, .publicAccess, .botNotifications, .updates, .shortcuts,
        .diagnostics, .feedback,
    ]

    private static func macRank(_ destination: SettingsDestination) -> Int {
        macSidebarOrder.firstIndex(of: destination) ?? macSidebarOrder.count
    }

    static func macTarget(page: SettingsDestination, query: String, availability: SettingsAvailability) -> SettingsDestination {
        guard !page.matches(query) else { return page }
        return allCases.first { $0.macPage == page && $0.isOffered(on: .mac, availability) && $0.matches(query) } ?? page
    }

    static func macSidebar(query: String, availability: SettingsAvailability) -> [SettingsDestination] {
        let pages = allCases
            .filter { $0.macPage == $0 && $0.isOffered(on: .mac, availability) }
            .sorted { macRank($0) < macRank($1) }
        return pages.filter { page in
            allCases.contains { $0.macPage == page && $0.isOffered(on: .mac, availability) && $0.matches(query) }
        }
    }
}
