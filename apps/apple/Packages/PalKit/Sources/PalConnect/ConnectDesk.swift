import Foundation

public struct ConnectDeskContext: Sendable, Equatable {
    public var botName: String
    public var bot: ConnectBotInstall
    public var t3Reach: T3Reach?
    public var busy: Set<String>
    public var failures: [String: String]

    public init(
        botName: String, bot: ConnectBotInstall = .notInstalled, t3Reach: T3Reach? = nil, busy: Set<String> = [], failures: [String: String] = [:]
    ) {
        self.botName = botName
        self.bot = bot
        self.t3Reach = t3Reach
        self.busy = busy
        self.failures = failures
    }
}

public struct ConnectDeskEntry: Identifiable, Sendable, Equatable {
    public let app: ConnectApp
    public let row: ConnectListRow

    public var id: String { row.id }
}

public enum ConnectDesk {
    public static func row(for listed: ConnectApp, context: ConnectDeskContext) -> ConnectListRow {
        let app = listed.applying(t3Reach: context.t3Reach)
        let bot = app.isBotApp ? context.bot : nil
        let state = ConnectRowState.resolve(ConnectRowInput(app: app, isBusy: context.busy.contains(app.id), bot: bot))
        let summary = state == .notAllowed
            ? String(localized: "Connected, \(context.botName) doesn’t have permission yet", table: "PermissionAccess")
            : botSummary(bot, botName: context.botName)
        return ConnectListRow(app: app, state: state, problem: context.failures[app.id], botSummary: summary)
    }

    public static func entries(in catalog: ConnectCatalog, context: ConnectDeskContext) -> [ConnectDeskEntry] {
        catalog.apps.map { ConnectDeskEntry(app: $0, row: row(for: $0, context: context)) }
    }

    public static func onDesk(_ entries: [ConnectDeskEntry]) -> [ConnectDeskEntry] {
        entries.filter(\.row.isOnDesk)
    }

    private static func botSummary(_ bot: ConnectBotInstall?, botName: String) -> String? {
        switch bot {
        case .notInstalled: String(localized: "Add \(botName) to Slack")
        case .installed(let summary): summary
        case .needsReinstall, nil: nil
        }
    }
}

public struct ConnectDeskSummary: Sendable, Equatable {
    public static let logoLimit = 3

    public let onDesk: Int
    public let needsSignIn: Int
    public let logos: [ConnectApp]

    public init(entries: [ConnectDeskEntry]) {
        let desk = ConnectDesk.onDesk(entries)
        onDesk = desk.count
        needsSignIn = desk.filter(\.row.needsSignIn).count
        logos = desk.prefix(Self.logoLimit).map(\.app)
    }

    public init(catalog: ConnectCatalog, context: ConnectDeskContext) {
        self.init(entries: ConnectDesk.entries(in: catalog, context: context))
    }
}
