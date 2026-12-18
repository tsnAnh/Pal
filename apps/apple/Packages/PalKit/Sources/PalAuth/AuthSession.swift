import Foundation
import PalDiagnostics
import PalREST

public struct RestoredIdentity: Sendable, Equatable {
    public let baseURL: GatewayBaseURL
    public let userID: String?
    public let isLocalEngine: Bool
}

public actor AuthSession: AccessTokenProvider {
    public nonisolated let restoredIdentity: RestoredIdentity?
    private let store: any CredentialStore
    private let transport: any HTTPTransport
    private let diagnostics: Diagnostics
    private let now: @Sendable () -> Date
    private let refreshLeeway: TimeInterval
    private let deviceID: String?
    private var credentials: StoredCredentials?
    private var inflightRefresh: Task<TokenSet, any Error>?
    private var inflightPasswordChange: Task<TokenSet, any Error>?
    private var changingPassword = false

    public init(
        store: any CredentialStore,
        transport: any HTTPTransport,
        diagnostics: Diagnostics = .silent,
        refreshLeeway: TimeInterval = 60,
        deviceID: String? = nil,
        now: @escaping @Sendable () -> Date = { Date() }
    ) throws {
        self.store = store
        self.transport = transport
        self.diagnostics = diagnostics
        self.refreshLeeway = refreshLeeway
        self.deviceID = deviceID
        self.now = now
        let loaded = try store.load()
        self.credentials = loaded
        restoredIdentity = loaded.map { RestoredIdentity(baseURL: $0.baseURL, userID: $0.tokens.userID, isLocalEngine: $0.isLocalEngine) }
    }

    public init(
        signedOutWith transport: any HTTPTransport,
        diagnostics: Diagnostics = .silent,
        refreshLeeway: TimeInterval = 60,
        deviceID: String? = nil,
        now: @escaping @Sendable () -> Date = { Date() }
    ) {
        self.store = InMemoryCredentialStore()
        self.transport = transport
        self.diagnostics = diagnostics
        self.refreshLeeway = refreshLeeway
        self.deviceID = deviceID
        self.now = now
        self.credentials = nil
        restoredIdentity = nil
    }

    public var baseURL: GatewayBaseURL? { credentials?.baseURL }
    public var isSignedIn: Bool { credentials != nil }
    public var userID: String? { credentials?.tokens.userID }
    public var isLocalEngine: Bool { credentials?.isLocalEngine ?? false }

    public func adopt(_ newCredentials: StoredCredentials) throws {
        credentials = newCredentials
        try store.save(newCredentials)
    }

    public func signOut() throws {
        inflightRefresh?.cancel()
        inflightRefresh = nil
        credentials = nil
        try store.clear()
    }

    public func accessToken() async throws -> String {
        guard let current = credentials else { throw SignInError.notSignedIn }
        if let home = current.localHome { return try readLocalToken(home: home).reveal() }
        if current.tokens.isExpired(at: now(), leeway: refreshLeeway) {
            return try await refresh().accessToken
        }
        return current.tokens.accessToken
    }

    public func refreshAccessToken(rejecting rejected: String) async throws -> String {
        guard let current = credentials else { throw SignInError.notSignedIn }
        if let home = current.localHome { return try rereadLocalToken(home: home, rejecting: rejected) }
        if current.tokens.accessToken != rejected { return current.tokens.accessToken }
        return try await refresh().accessToken
    }

    private func readLocalToken(home: String) throws -> LocalToken {
        do {
            return try LocalSessionTokenFile(home: URL(filePath: home, directoryHint: .isDirectory)).read()
        } catch {
            diagnostics.warning("auth", "local engine session token unreadable: \(error)")
            throw SignInError.localTokenUnavailable
        }
    }

    private func rereadLocalToken(home: String, rejecting rejected: String) throws -> String {
        let fresh = try readLocalToken(home: home).reveal()
        if fresh != rejected { return fresh }
        diagnostics.warning("auth", "local engine rejected its session token; signing out")
        credentials = nil
        try? store.clear()
        throw SignInError.sessionExpired
    }

    public func canChangePassword() async -> Bool {
        guard let current = credentials, current.localHome == nil,
              let provider = current.tokens.provider?.trimmingCharacters(in: .whitespacesAndNewlines), !provider.isEmpty
        else { return false }
        let client = RESTClient(baseURL: current.baseURL, transport: transport, diagnostics: diagnostics)
        guard let list = try? await client.get("/api/auth/providers", as: ProviderList.self) else { return false }
        return list.allowsPasswordChange(for: provider)
    }

    public func changePassword(current currentPassword: String, to newPassword: String) async throws {
        guard !changingPassword else { throw PasswordChangeError.inProgress }
        guard let signedIn = credentials else { throw SignInError.notSignedIn }
        guard signedIn.localHome == nil else { throw PasswordChangeError.notSupported }
        changingPassword = true
        defer { changingPassword = false }
        if let inflightRefresh { _ = try? await inflightRefresh.value }
        var bearer = try await accessToken()
        for attempt in 0..<2 {
            guard let snapshot = credentials else { throw SignInError.notSignedIn }
            let api = NativeAuthAPI(baseURL: snapshot.baseURL, transport: transport, diagnostics: diagnostics, now: now, deviceID: deviceID)
            let refreshToken = snapshot.tokens.refreshToken
            let token = bearer
            let task = Task { try await api.changePassword(current: currentPassword, new: newPassword, refreshToken: refreshToken, bearer: token) }
            inflightPasswordChange = task
            do {
                let tokens = try await task.value
                inflightPasswordChange = nil
                try adoptChangedPassword(tokens, replacing: snapshot)
                return
            } catch PasswordChangeError.sessionExpired where attempt == 0 {
                inflightPasswordChange = nil
                diagnostics.info("auth", "password change rejected the access token; refreshing")
                bearer = try await refreshAccessToken(rejecting: token)
            } catch {
                inflightPasswordChange = nil
                throw error
            }
        }
        throw PasswordChangeError.sessionExpired
    }

    private func adoptChangedPassword(_ tokens: TokenSet, replacing snapshot: StoredCredentials) throws {
        guard var latest = credentials, latest.baseURL == snapshot.baseURL, latest.tokens.refreshToken == snapshot.tokens.refreshToken else {
            diagnostics.info("auth", "password changed but credentials changed meanwhile; new tokens discarded")
            throw SignInError.notSignedIn
        }
        var replacement = tokens
        if replacement.provider == nil { replacement.provider = snapshot.tokens.provider }
        if replacement.userID == nil { replacement.userID = snapshot.tokens.userID }
        latest.tokens = replacement
        credentials = latest
        do {
            try store.save(latest)
            diagnostics.info("auth", "password changed; tokens replaced")
        } catch {
            diagnostics.warning("auth", "password changed; new tokens kept in memory only: \(Diagnostics.describe(error))")
        }
    }

    private func joinInflightRotation() async throws -> TokenSet? {
        if let inflightRefresh { return try await inflightRefresh.value }
        guard let pending = inflightPasswordChange else { return nil }
        if let tokens = try? await pending.value { return tokens }
        if let inflightRefresh { return try await inflightRefresh.value }
        return nil
    }

    private func refresh() async throws -> TokenSet {
        if let joined = try await joinInflightRotation() { return joined }
        guard let current = credentials else { throw SignInError.notSignedIn }
        let api = NativeAuthAPI(baseURL: current.baseURL, transport: transport, diagnostics: diagnostics, now: now, deviceID: deviceID)
        let refreshToken = current.tokens.refreshToken
        let provider = current.tokens.provider
        let task = Task { try await api.refresh(refreshToken: refreshToken, provider: provider) }
        inflightRefresh = task
        diagnostics.info("auth", "refreshing access token")
        do {
            let tokens = try await task.value
            if inflightRefresh == task { inflightRefresh = nil }
            guard var latest = credentials else { throw SignInError.notSignedIn }
            guard latest.baseURL == current.baseURL, latest.tokens.refreshToken == refreshToken else {
                diagnostics.info("auth", "refresh result discarded; credentials changed meanwhile")
                return latest.tokens
            }
            latest.tokens = tokens
            credentials = latest
            try store.save(latest)
            diagnostics.info("auth", "access token refreshed")
            return tokens
        } catch {
            if inflightRefresh == task { inflightRefresh = nil }
            if case SignInError.sessionExpired = error, let latest = credentials {
                if latest.baseURL == current.baseURL, latest.tokens.refreshToken == refreshToken {
                    diagnostics.warning("auth", "refresh rejected; signing out")
                    credentials = nil
                    try? store.clear()
                } else {
                    diagnostics.info("auth", "refresh rejection ignored; credentials changed meanwhile")
                    return latest.tokens
                }
            }
            throw error
        }
    }
}
