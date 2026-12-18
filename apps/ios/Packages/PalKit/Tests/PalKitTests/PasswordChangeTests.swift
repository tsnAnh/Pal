import Foundation
import PalAuth
import PalREST
import Synchronization
import Testing

private struct Reply: Sendable {
    var status: Int
    var body: String
}

private final class ScriptedAuthTransport: HTTPTransport {
    private let replies: Mutex<[String: [Reply]]>
    private let sent = Mutex<[URLRequest]>([])
    private let gate: AsyncStream<Void>?

    init(_ replies: [String: [Reply]], holdingPasswordUntil gate: AsyncStream<Void>? = nil) {
        self.replies = Mutex(replies)
        self.gate = gate
    }

    var requests: [URLRequest] { sent.withLock { $0 } }

    func requests(to path: String) -> [URLRequest] { requests.filter { $0.url?.path == path } }

    func send(_ request: URLRequest) async throws -> HTTPResult {
        sent.withLock { $0.append(request) }
        let path = request.url?.path ?? ""
        if path == "/api/auth/password", let gate {
            for await _ in gate { break }
        }
        let reply = replies.withLock { table -> Reply in
            guard var queue = table[path], !queue.isEmpty else { return Reply(status: 500, body: "{}") }
            let next = queue.removeFirst()
            table[path] = queue.isEmpty ? [next] : queue
            return next
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: reply.status, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
        return HTTPResult(data: Data(reply.body.utf8), response: response)
    }
}

private let deviceID = "device-1234abcd"
private let issuedTokens = #"{"ok":true,"access_token":"new-access","refresh_token":"new-refresh","token_type":"Bearer","#
    + #""expires_at":4102444800,"provider":"basic","user_id":"alice"}"#

private func signedIn(provider: String? = "basic", expiresAt: Date = .distantFuture, localHome: String? = nil) throws -> InMemoryCredentialStore {
    let baseURL = try GatewayBaseURL(validating: "https://pal.example.test")
    let tokens = TokenSet(accessToken: "old-access", refreshToken: "old-refresh", expiresAt: expiresAt, provider: provider, userID: "alice")
    return InMemoryCredentialStore(StoredCredentials(baseURL: baseURL, tokens: tokens, localHome: localHome))
}

private func session(_ store: InMemoryCredentialStore, _ transport: ScriptedAuthTransport) throws -> AuthSession {
    try AuthSession(store: store, transport: transport, deviceID: deviceID)
}

private func jsonBody(_ request: URLRequest) throws -> [String: String] {
    let data = try #require(request.httpBody)
    return try #require(try JSONSerialization.jsonObject(with: data) as? [String: String])
}

@Suite("Password change")
struct PasswordChangeTests {
    @Test func successSendsTheSessionAndReplacesStoredTokens() async throws {
        let store = try signedIn()
        let transport = ScriptedAuthTransport(["/api/auth/password": [Reply(status: 200, body: issuedTokens)]])
        let auth = try session(store, transport)

        try await auth.changePassword(current: "old password!", to: "a much longer one")

        let request = try #require(transport.requests(to: "/api/auth/password").first)
        #expect(request.httpMethod == "POST")
        #expect(request.value(forHTTPHeaderField: "Authorization") == "Bearer old-access")
        #expect(try jsonBody(request) == [
            "current_password": "old password!",
            "new_password": "a much longer one",
            "device_id": deviceID,
            "refresh_token": "old-refresh",
        ])
        let stored = try #require(try store.load())
        #expect(stored.tokens.accessToken == "new-access")
        #expect(stored.tokens.refreshToken == "new-refresh")
        #expect(stored.tokens.expiresAt == Date(timeIntervalSince1970: 4_102_444_800))
        #expect(try await auth.accessToken() == "new-access")
        #expect(await auth.isSignedIn)
    }

    @Test(arguments: [
        (400, #"{"error":"weak_password","detail":"Use at least 12 characters."}"#, PasswordChangeError.weakPassword("Use at least 12 characters.")),
        (400, #"{"error":"weak_password"}"#, PasswordChangeError.weakPassword(nil)),
        (400, #"{"error":"bad_request","detail":"missing field"}"#, PasswordChangeError.rejected),
        (403, #"{"error":"invalid_current_password","detail":"no"}"#, PasswordChangeError.invalidCurrentPassword),
        (409, #"{"error":"not_supported"}"#, PasswordChangeError.notSupported),
        (404, #"{"detail":"Not Found"}"#, PasswordChangeError.notSupported),
        (429, #"{"error":"rate_limited"}"#, PasswordChangeError.rateLimited),
        (503, #"{"error":"unavailable"}"#, PasswordChangeError.unavailable),
        (500, "oops", PasswordChangeError.rejected),
    ])
    func failuresKeepTheSessionAndItsTokens(status: Int, body: String, expected: PasswordChangeError) async throws {
        let store = try signedIn()
        let transport = ScriptedAuthTransport(["/api/auth/password": [Reply(status: status, body: body)]])
        let auth = try session(store, transport)

        await #expect(throws: expected) { try await auth.changePassword(current: "old password!", to: "a much longer one") }

        #expect(await auth.isSignedIn)
        #expect(try store.load()?.tokens.refreshToken == "old-refresh")
        #expect(transport.requests(to: "/auth/native/refresh").isEmpty)
    }

    @Test func rejectedAccessTokenRefreshesOnceAndRetriesWithTheRotatedPair() async throws {
        let store = try signedIn()
        let refreshed = #"{"access_token":"mid-access","refresh_token":"mid-refresh","expires_at":4102444800,"provider":"basic"}"#
        let transport = ScriptedAuthTransport([
            "/api/auth/password": [Reply(status: 401, body: "{}"), Reply(status: 200, body: issuedTokens)],
            "/auth/native/refresh": [Reply(status: 200, body: refreshed)],
        ])
        let auth = try session(store, transport)

        try await auth.changePassword(current: "old password!", to: "a much longer one")

        let attempts = transport.requests(to: "/api/auth/password")
        #expect(attempts.count == 2)
        #expect(attempts[1].value(forHTTPHeaderField: "Authorization") == "Bearer mid-access")
        #expect(try jsonBody(attempts[1])["refresh_token"] == "mid-refresh")
        #expect(try store.load()?.tokens.refreshToken == "new-refresh")
    }

    @Test func refreshDuringTheChangeWaitsAndGetsTheNewPair() async throws {
        let store = try signedIn()
        let (gate, open) = AsyncStream<Void>.makeStream()
        let transport = ScriptedAuthTransport(
            ["/api/auth/password": [Reply(status: 200, body: issuedTokens)], "/auth/native/refresh": [Reply(status: 401, body: "{}")]],
            holdingPasswordUntil: gate
        )
        let auth = try session(store, transport)

        let change = Task { try await auth.changePassword(current: "old password!", to: "a much longer one") }
        for _ in 0..<200 where transport.requests(to: "/api/auth/password").isEmpty { await Task.yield() }
        #expect(transport.requests(to: "/api/auth/password").count == 1)
        let refresh = Task { try await auth.refreshAccessToken(rejecting: "old-access") }
        for _ in 0..<50 { await Task.yield() }
        open.yield()
        open.finish()

        try await change.value
        #expect(try await refresh.value == "new-access")
        #expect(transport.requests(to: "/auth/native/refresh").isEmpty)
        #expect(await auth.isSignedIn)
        #expect(try store.load()?.tokens.refreshToken == "new-refresh")
    }

    @Test func localEngineSessionsCannotChangeAPassword() async throws {
        let store = try signedIn(localHome: "/tmp/hermes-home")
        let transport = ScriptedAuthTransport([:])
        let auth = try session(store, transport)

        await #expect(throws: PasswordChangeError.notSupported) { try await auth.changePassword(current: "a", to: "b") }
        #expect(await auth.canChangePassword() == false)
        #expect(transport.requests.isEmpty)
    }
}

@Suite("Password change availability")
struct PasswordChangeAvailabilityTests {
    private func available(provider: String? = "basic", _ body: String, status: Int = 200) async throws -> Bool {
        let transport = ScriptedAuthTransport(["/api/auth/providers": [Reply(status: status, body: body)]])
        return await (try session(try signedIn(provider: provider), transport)).canChangePassword()
    }

    @Test func thePasswordProviderThatSupportsItOffersIt() async throws {
        #expect(try await available(
            #"{"providers":[{"name":"nous","supports_password":false,"supports_password_change":false},"#
                + #"{"name":"basic","supports_password":true,"supports_password_change":true}]}"#
        ))
    }

    @Test func olderServersThatOmitTheFieldDoNot() async throws {
        #expect(try await available(#"{"providers":[{"name":"basic","supports_password":true}]}"#) == false)
    }

    @Test func aManagedPasswordDoesNot() async throws {
        #expect(try await available(#"{"providers":[{"name":"basic","supports_password":true,"supports_password_change":false}]}"#) == false)
    }

    @Test func browserProvidersDoNot() async throws {
        let body = #"{"providers":[{"name":"nous","supports_password":false,"supports_password_change":true},"#
            + #"{"name":"basic","supports_password":true,"supports_password_change":true}]}"#
        #expect(try await available(provider: "nous", body) == false)
    }

    @Test func unknownProviderOrUnreachableServerDoesNot() async throws {
        let body = #"{"providers":[{"name":"basic","supports_password":true,"supports_password_change":true}]}"#
        #expect(try await available(provider: nil, body) == false)
        #expect(try await available(body, status: 503) == false)
    }
}

@Suite("Password change form")
struct PasswordChangeFormTests {
    @Test func emptyFieldsShowNoIssueButCannotSubmit() {
        let form = PasswordChangeForm()
        #expect(form.newPasswordIssue == nil)
        #expect(form.confirmationIssue == nil)
        #expect(!form.isSubmittable)
    }

    @Test func newPasswordMirrorsTheServerPolicy() {
        #expect(PasswordChangeForm(current: "x", new: "elevenchars").newPasswordIssue == .tooShort)
        #expect(PasswordChangeForm(current: "x", new: String(repeating: "a", count: 1025)).newPasswordIssue == .tooLong)
        #expect(PasswordChangeForm(current: "twelve chars", new: "twelve chars").newPasswordIssue == .sameAsCurrent)
        #expect(PasswordChangeForm(current: "x", new: "twelve chars").newPasswordIssue == nil)
    }

    @Test func confirmationMustMatch() {
        let form = PasswordChangeForm(current: "old", new: "twelve chars", confirmation: "twelve chars!")
        #expect(form.confirmationIssue == .confirmationMismatch)
        #expect(!form.isSubmittable)
        #expect(PasswordChangeForm(current: "old", new: "twelve chars", confirmation: "twelve chars").isSubmittable)
    }
}
