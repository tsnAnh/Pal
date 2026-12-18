import Foundation
import Observation
import PalProtocol

public enum ClaudeLoginState: Sendable, Equatable {
    case pastedToken
    case claudeCode
    case notSignedIn
    case notWorking
    case unavailable

    public init(_ status: ClaudeLoginStatus) {
        switch (status.isClaudeCodeInstalled, status.source, status.isLoggedIn) {
        case (false, _, _): self = .unavailable
        case (true, .token, true): self = .pastedToken
        case (true, .token, false): self = .notWorking
        case (true, .claudeCode, _): self = .claudeCode
        case (true, .none, _): self = .notSignedIn
        }
    }

    public var headline: String {
        switch self {
        case .pastedToken, .claudeCode: "Signed in"
        case .notSignedIn: "Not signed in"
        case .notWorking: "Not working"
        case .unavailable: "Unavailable"
        }
    }

    public var footnote: String {
        switch self {
        case .claudeCode: ClaudeLoginCopy.claudeCodeFootnote
        case .unavailable: ClaudeLoginCopy.unavailableFootnote
        case .pastedToken, .notSignedIn, .notWorking: ClaudeLoginCopy.defaultFootnote
        }
    }

    public var notice: String? {
        self == .notWorking ? ClaudeLoginCopy.notWorkingNotice : nil
    }

    public var canRemove: Bool { self == .pastedToken || self == .notWorking }

    public var actionTitle: String? {
        switch self {
        case .pastedToken: "Replace"
        case .claudeCode: "Use a token instead"
        case .notSignedIn: "Sign in"
        case .notWorking: "Sign in again"
        case .unavailable: nil
        }
    }
}

public enum ClaudeLoginCopy {
    public static let title = "Claude for this machine"
    public static let rowSubtitle = "Used by bots that run on your Claude plan"
    public static let defaultFootnote = "Every bot on this computer uses this sign-in. A token is never shown again after you save it."
    public static let claudeCodeFootnote = "Signed in with Claude Code on this computer. Saving a token here replaces it."
    public static let unavailableFootnote = "Install Claude Code on the computer Pal runs on to use your Claude plan."
    public static let notWorkingNotice = "The saved sign-in no longer works. Sign in again."
    public static let loadFailure = "Couldn't check the Claude sign-in."
    public static let notAToken = "That doesn't look like a Claude token. Run claude setup-token and paste the whole token it prints."
    public static let rejected = "That token wasn't accepted. Run claude setup-token again and paste the new token."
    public static let ownerOnly = "Only the owner can manage the Claude sign-in."
    public static let saveFailure = "Couldn't save the token. Try again."
    public static let removeFailure = "Couldn't remove the sign-in. Try again."
    public static let purpose =
        "On a computer with Claude Code, run claude setup-token, sign in, and paste the token it prints. "
        + "Every bot on this computer uses it. It can't be read back."
    public static let removeTitle = "Remove the Claude sign-in?"
    public static let removeMessage = "Bots on your Claude plan stop working until you sign in again."
}

@MainActor
@Observable
public final class ClaudeLoginModel {
    public enum Phase: Sendable, Equatable {
        case loading
        case failed
        case ready(ClaudeLoginState)
    }

    public enum Entry: Sendable, Equatable {
        case closed
        case idle
        case submitting
        case failed(String)
    }

    public private(set) var phase: Phase = .loading
    public private(set) var entry: Entry = .closed
    public private(set) var isRemoving = false
    public private(set) var removeFailed = false
    public var pendingRemoval = false

    @ObservationIgnored private let client: ClaudeLoginClient
    @ObservationIgnored private var isLoading = false

    public init(client: ClaudeLoginClient) {
        self.client = client
    }

    public var state: ClaudeLoginState? {
        if case .ready(let state) = phase { state } else { nil }
    }

    public var notice: String? {
        removeFailed ? ClaudeLoginCopy.removeFailure : state?.notice
    }

    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            apply(try await client.status())
        } catch is CancellationError {
        } catch {
            if state == nil { phase = .failed }
        }
    }

    public func retry() async {
        phase = .loading
        await load()
    }

    public func beginEntry() {
        guard state != nil, state != .unavailable else { return }
        entry = .idle
    }

    public func cancelEntry() {
        entry = .closed
    }

    public func submit(_ value: String) async {
        guard entry == .idle || isFailedEntry else { return }
        entry = .submitting
        do {
            apply(try await client.setToken(SecretString(value)))
            entry = .closed
        } catch is CancellationError {
            entry = .idle
        } catch {
            handleSubmitFailure(error as? ClaudeLoginFailure ?? .unavailable)
        }
    }

    public func confirmRemoval() async {
        pendingRemoval = false
        guard !isRemoving else { return }
        isRemoving = true
        removeFailed = false
        defer { isRemoving = false }
        do {
            apply(try await client.clear())
        } catch is CancellationError {
        } catch {
            removeFailed = true
        }
    }

    private var isFailedEntry: Bool {
        if case .failed = entry { true } else { false }
    }

    private func apply(_ status: ClaudeLoginStatus) {
        phase = .ready(ClaudeLoginState(status))
        removeFailed = false
    }

    private func handleSubmitFailure(_ failure: ClaudeLoginFailure) {
        switch failure {
        case .notAToken: entry = .failed(ClaudeLoginCopy.notAToken)
        case .rejected: entry = .failed(ClaudeLoginCopy.rejected)
        case .ownerOnly: entry = .failed(ClaudeLoginCopy.ownerOnly)
        case .claudeCodeMissing:
            phase = .ready(.unavailable)
            entry = .closed
        case .unsupported, .unavailable, .faulted: entry = .failed(ClaudeLoginCopy.saveFailure)
        }
    }
}
