import Foundation
import Observation
import PalProtocol

public enum SecureFormPhase: Sendable, Equatable {
    case editing
    case sending
    case error(String)
    case submitted
    case cancelled
    case expired
    case resolvedElsewhere
    case allowed
    case denied

    public var isTerminal: Bool {
        switch self {
        case .submitted, .cancelled, .expired, .resolvedElsewhere, .allowed, .denied: true
        case .editing, .sending, .error: false
        }
    }

    public var acceptsInput: Bool {
        switch self {
        case .editing, .error: true
        case .sending, .submitted, .cancelled, .expired, .resolvedElsewhere, .allowed, .denied: false
        }
    }
}

public enum SecureFormTakeoverStage: Sendable, Equatable {
    case waiting
    case opening
    case inControl(since: Date)
    case openFailed
}

public struct SecureFormSubmission: Sendable {
    public let values: [String: SecretString]

    public var providedFieldIDs: Set<String> { Set(values.keys) }
}

@MainActor
@Observable
public final class SecureFormModel {
    public static let revealDuration: TimeInterval = 30

    public let request: SecureFormRequest
    public private(set) var phase: SecureFormPhase = .editing
    public private(set) var offerAccepted = false
    public private(set) var takeoverStage: SecureFormTakeoverStage = .waiting
    private var texts: [String: String] = [:]
    private var revealDeadlines: [String: Date] = [:]
    private var tick = 0

    @ObservationIgnored private var inFlight: [String: SecretString] = [:]
    @ObservationIgnored private let clock: @MainActor @Sendable () -> Date

    public init(request: SecureFormRequest, clock: @escaping @MainActor @Sendable () -> Date = { Date() }) {
        self.request = request
        self.clock = clock
    }

    public var kind: SecureFormKind { request.kind }
    public var fields: [SecureFormField] { request.fields }
    public var isLocked: Bool { phase == .sending }
    public var showsOffer: Bool { kind == .connector && (fields.isEmpty || !offerAccepted) }
    public var showsFields: Bool { !fields.isEmpty && !showsOffer }

    public var isExpired: Bool {
        guard let expiresAt = request.expiresAt else { return false }
        return clock() >= expiresAt
    }

    public var canSubmit: Bool {
        guard phase.acceptsInput, !isExpired else { return false }
        return fields.allSatisfy { $0.optional || Self.trimmed(texts[$0.id]) != nil }
    }

    public var takeoverElapsed: TimeInterval? {
        _ = tick
        guard case .inControl(let since) = takeoverStage else { return nil }
        return max(0, clock().timeIntervalSince(since))
    }

    public func text(for fieldID: String) -> String { texts[fieldID] ?? "" }

    public func setText(_ text: String, for fieldID: String) {
        guard phase.acceptsInput, fields.contains(where: { $0.id == fieldID }) else { return }
        texts[fieldID] = text
        if case .error = phase { phase = .editing }
    }

    public func isRevealed(_ fieldID: String) -> Bool {
        _ = tick
        guard let deadline = revealDeadlines[fieldID] else { return false }
        return deadline > clock()
    }

    public func toggleReveal(_ fieldID: String) {
        guard phase.acceptsInput, fields.contains(where: { $0.id == fieldID && $0.secret }) else { return }
        if isRevealed(fieldID) {
            revealDeadlines[fieldID] = nil
        } else {
            revealDeadlines[fieldID] = clock().addingTimeInterval(Self.revealDuration)
        }
    }

    public func refresh() {
        let current = clock()
        revealDeadlines = revealDeadlines.filter { $0.value > current }
        if !phase.isTerminal, phase != .sending, isExpired { finish(.expired) }
        if !phase.isTerminal { tick &+= 1 }
    }

    public func enteredBackground() {
        texts = [:]
        revealDeadlines = [:]
        inFlight = [:]
    }

    public func connectTapped() -> SecureFormSubmission? {
        guard kind == .connector, showsOffer else { return nil }
        guard fields.isEmpty else {
            offerAccepted = true
            return nil
        }
        return beginSubmit()
    }

    public func beginSubmit() -> SecureFormSubmission? {
        if phase.acceptsInput, isExpired {
            finish(.expired)
            return nil
        }
        guard canSubmit else { return nil }
        var values: [String: SecretString] = [:]
        for field in fields {
            if let value = Self.trimmed(texts[field.id]) { values[field.id] = SecretString(value) }
        }
        texts = [:]
        revealDeadlines = [:]
        inFlight = values
        phase = .sending
        return SecureFormSubmission(values: values)
    }

    public func finishSubmit(_ status: SecureFormSubmitStatus) {
        switch status {
        case .submitted: finish(.submitted)
        case .expired: finish(.expired)
        case .alreadyResolved: finish(.resolvedElsewhere)
        case .failed: restoreAfterFailure(message: failureMessage)
        }
    }

    public func submitThrew() {
        restoreAfterFailure(message: String(localized: "Couldn't send. Check your connection and try again."))
    }

    public func beginCancel() -> Bool {
        guard phase.acceptsInput else { return false }
        finish(.cancelled)
        return true
    }

    public func finishCancel(_ status: SecureFormCancelStatus) {
        switch status {
        case .cancelled: finish(.cancelled)
        case .expired: finish(.expired)
        case .alreadyResolved: finish(.resolvedElsewhere)
        case .failed: phase = .error(String(localized: "Couldn't cancel. Try again."))
        }
    }

    public func cancelThrew() {
        phase = .error(String(localized: "Couldn't cancel. Check your connection and try again."))
    }

    public func decide(
        _ decision: ConnectorDecision,
        answer: @MainActor (ConnectorDecision) async throws -> ConnectorAnswerStatus,
        connect: @MainActor (String) -> Void
    ) async {
        guard beginDecision() else { return }
        do {
            let status = try await answer(decision)
            finishDecision(status)
            if status == .notConnected, let service = request.service { connect(service) }
        } catch {
            decisionThrew()
        }
    }

    public func beginDecision() -> Bool {
        guard kind == .permission, phase.acceptsInput else { return false }
        phase = .sending
        return true
    }

    public func finishDecision(_ status: ConnectorAnswerStatus) {
        guard phase == .sending else { return }
        switch status {
        case .allowed: finish(.allowed)
        case .denied: finish(.denied)
        case .notConnected: phase = .editing
        case .alreadyResolved: finish(.resolvedElsewhere)
        }
    }

    public func decisionThrew() {
        guard phase == .sending else { return }
        phase = .error(String(localized: "Couldn't send. Check your connection and try again.", table: "PermissionAccess"))
    }

    public func apply(settled status: SecureFormStatus) {
        guard !phase.isTerminal else { return }
        switch status {
        case .submitted: finish(.submitted)
        case .cancelled: finish(.cancelled)
        case .expired: finish(.expired)
        case .allowed: finish(.allowed)
        case .denied: finish(.denied)
        }
    }

    public func beginTakeover() {
        guard phase.acceptsInput, kind == .takeover else { return }
        takeoverStage = .opening
    }

    public func takeoverOpened() {
        guard takeoverStage == .opening else { return }
        takeoverStage = .inControl(since: clock())
    }

    public func takeoverOpenFailed() {
        guard takeoverStage == .opening else { return }
        takeoverStage = .openFailed
    }

    private var failureMessage: String {
        switch kind {
        case .connector:
            let name = request.serviceName ?? request.service ?? request.title
            return String(localized: "Couldn't connect to \(name). Check the details and try again.")
        case .credential: return String(localized: "Couldn't sign in with these details. Check them and try again.")
        case .takeover: return String(localized: "Couldn't hand back. Try again.")
        case .secret: return String(localized: "Couldn't save. Check the details and try again.")
        case .permission: return String(localized: "Couldn't send. Check your connection and try again.", table: "PermissionAccess")
        }
    }

    private func finish(_ terminal: SecureFormPhase) {
        texts = [:]
        revealDeadlines = [:]
        inFlight = [:]
        phase = terminal
    }

    private func restoreAfterFailure(message: String) {
        guard phase == .sending else { return }
        for (fieldID, value) in inFlight { texts[fieldID] = value.reveal() }
        inFlight = [:]
        phase = .error(message)
    }

    private static func trimmed(_ text: String?) -> String? {
        guard let value = text?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty else { return nil }
        return value
    }
}
