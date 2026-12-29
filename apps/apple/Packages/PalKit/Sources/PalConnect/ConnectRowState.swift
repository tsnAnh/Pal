import Foundation

public enum ConnectBotInstall: Sendable, Equatable {
    case notInstalled
    case installed(summary: String)
    case needsReinstall(summary: String)
}

public enum ConnectRowState: Sendable, Equatable {
    case connect
    case setUp
    case connected
    case notAllowed
    case needsAttention(reason: String)
    case waiting(reason: String)
    case unavailable

    public var actionTitle: String? {
        switch self {
        case .connect: String(localized: "Connect")
        case .setUp: String(localized: "Set up")
        case .connected: String(localized: "Connected")
        case .notAllowed: String(localized: "Allow", table: "PermissionAccess")
        case .needsAttention: String(localized: "Reconnect")
        case .waiting, .unavailable: nil
        }
    }

    public static let expiredSignIn = String(localized: "Sign-in expired")
}

public struct ConnectRowInput: Sendable, Equatable {
    public var connection: ConnectAppState
    public var isBusy: Bool
    public var authReason: String?
    public var needsGuidedSetup: Bool
    public var hasSetupFlow: Bool
    public var bot: ConnectBotInstall?
    public var allowed: Bool?

    public init(
        connection: ConnectAppState, isBusy: Bool = false, authReason: String? = nil, needsGuidedSetup: Bool = false,
        hasSetupFlow: Bool = false, bot: ConnectBotInstall? = nil, allowed: Bool? = nil
    ) {
        self.connection = connection
        self.isBusy = isBusy
        self.authReason = authReason
        self.needsGuidedSetup = needsGuidedSetup
        self.hasSetupFlow = hasSetupFlow
        self.bot = bot
        self.allowed = allowed
    }

    public init(app: ConnectApp, isBusy: Bool = false, bot: ConnectBotInstall? = nil) {
        self.init(
            connection: app.state, isBusy: isBusy, authReason: app.authReason,
            needsGuidedSetup: app.oauthClientEntry == nil && app.setupGuideEntry != nil,
            hasSetupFlow: app.oauthClientEntry != nil || app.setupGuideEntry != nil || app.isGoogleAds || bot != nil, bot: bot,
            allowed: app.allowed
        )
    }
}

extension ConnectRowState {
    public static func resolve(_ input: ConnectRowInput) -> ConnectRowState {
        if input.isBusy { return .waiting(reason: String(localized: "Working…")) }
        if let bot = input.bot {
            switch bot {
            case .notInstalled: return .setUp
            case .installed: return .connected
            case .needsReinstall(let summary): return .needsAttention(reason: summary)
            }
        }
        switch input.connection {
        case .connected: return input.allowed == false ? .notAllowed : .connected
        case .needsAuthorization: return .needsAttention(reason: ConnectorCardState.cleaned(input.authReason) ?? expiredSignIn)
        case .needsSetup: return input.hasSetupFlow ? .setUp : .unavailable
        case .disconnected: return input.needsGuidedSetup ? .setUp : .connect
        }
    }
}

public struct ConnectListRow: Identifiable, Sendable, Equatable {
    public var id: String
    public var name: String
    public var category: String
    public var state: ConnectRowState
    public var summary: String
    public var description: String
    public var note: String?
    public var hasProblem: Bool
    public var isOnDesk: Bool

    public init(app: ConnectApp, state: ConnectRowState, problem: String? = nil, botSummary: String? = nil) {
        id = app.id
        name = app.name
        category = app.category
        description = app.cardDescription
        self.state = state
        let issue = ConnectorCardState.cleaned(problem)
        summary = Self.summary(state, app: app, issue: issue, botSummary: botSummary)
        hasProblem = Self.hasProblem(state, issue: issue)
        self.note = Self.note(state, issue: issue, summary: summary)
        isOnDesk = Self.isOnDesk(state, app: app)
    }

    private static func summary(_ state: ConnectRowState, app: ConnectApp, issue: String?, botSummary: String?) -> String {
        let note = ConnectorCardState.cleaned(app.summary)
        switch state {
        case .connect: return issue ?? note ?? String(localized: "Sign in with your account")
        case .setUp: return botSummary ?? String(localized: "One-time setup, about 5 minutes")
        case .connected: return botSummary ?? (app.opensDetails ? app.accountLine ?? "" : String(localized: "Connected"))
        case .notAllowed: return botSummary ?? String(localized: "Connected")
        case .needsAttention(let reason): return (app.opensDetails ? app.accountLine : nil) ?? reason
        case .waiting(let reason): return reason
        case .unavailable: return note ?? String(localized: "Not available yet")
        }
    }

    private static func hasProblem(_ state: ConnectRowState, issue: String?) -> Bool {
        if case .needsAttention = state { return true }
        return issue != nil && (state == .connect || state == .notAllowed)
    }

    private static func note(_ state: ConnectRowState, issue: String?, summary: String) -> String? {
        switch state {
        case .connect: issue
        case .notAllowed: issue ?? summary
        case .unavailable: summary
        default: nil
        }
    }

    private static func isOnDesk(_ state: ConnectRowState, app: ConnectApp) -> Bool {
        switch state {
        case .connected, .needsAttention: true
        case .waiting: (app.state == .connected && app.allowed != false) || app.state == .needsAuthorization
        case .connect, .setUp, .unavailable, .notAllowed: false
        }
    }

    public var needsSignIn: Bool {
        if case .needsAttention = state { true } else { false }
    }

    public var cardLine: String { note ?? description }
}
