import Foundation
import Observation
import PalAuth

enum ChangePasswordCopy {
    static let title = String(localized: "Change password")
    static let changing = String(localized: "Changing password…")
    static let currentField = String(localized: "Current password")
    static let newField = String(localized: "New password")
    static let confirmField = String(localized: "Confirm new password")
    static let otherDevices = String(localized: "Other devices signed in to this account will need to sign in again. This device stays signed in.")
    static let changed = String(localized: "Your password was changed. Other devices signed in to this account will need to sign in again.")
    static let tooShort = String(localized: "Use at least \(PasswordChangeForm.minimumLength) characters.")
    static let tooLong = String(localized: "Use a shorter password.")
    static let sameAsCurrent = String(localized: "Choose a password different from your current one.")
    static let mismatch = String(localized: "The passwords don't match.")
    static let wrongCurrent = String(localized: "Your current password is incorrect.")

    static func message(for issue: PasswordChangeForm.Issue) -> String {
        switch issue {
        case .tooShort: tooShort
        case .tooLong: tooLong
        case .sameAsCurrent: sameAsCurrent
        case .confirmationMismatch: mismatch
        }
    }

    static func message(for error: any Error) -> String {
        switch error {
        case let failure as PasswordChangeError: message(for: failure)
        case is URLError: String(localized: "Could not reach Pal. Check your connection and try again.")
        default: String(localized: "Pal couldn't change your password. Try again.")
        }
    }

    private static func message(for failure: PasswordChangeError) -> String {
        switch failure {
        case .weakPassword(let reason): reason ?? String(localized: "Choose a stronger password.")
        case .invalidCurrentPassword: wrongCurrent
        case .notSupported: String(localized: "This account's password can't be changed from Pal.")
        case .rateLimited: String(localized: "Too many attempts. Try again in a moment.")
        case .unavailable: String(localized: "Pal can't change your password right now. Try again shortly.")
        case .sessionExpired: String(localized: "Your session expired. Sign in again.")
        case .inProgress, .rejected: String(localized: "Pal couldn't change your password. Try again.")
        }
    }
}

@MainActor
@Observable
final class ChangePasswordModel {
    var form = PasswordChangeForm() {
        didSet { if form.current != oldValue.current { currentRejected = false } }
    }
    private(set) var isSubmitting = false
    private(set) var currentRejected = false
    private(set) var failure: String?
    @ObservationIgnored private let change: @MainActor (String, String) async throws -> Void

    init(change: @escaping @MainActor (String, String) async throws -> Void) {
        self.change = change
    }

    convenience init(connection: ConnectionModel) {
        self.init { current, new in try await connection.changePassword(current: current, to: new) }
    }

    var canSubmit: Bool { form.isSubmittable && !currentRejected && !isSubmitting }

    func submit() async -> Bool {
        guard canSubmit else { return false }
        isSubmitting = true
        failure = nil
        defer { isSubmitting = false }
        do {
            try await change(form.current, form.new)
            form = PasswordChangeForm()
            return true
        } catch PasswordChangeError.invalidCurrentPassword {
            currentRejected = true
        } catch is CancellationError {
        } catch {
            failure = ChangePasswordCopy.message(for: error)
        }
        return false
    }

    func discard() {
        form = PasswordChangeForm()
    }
}
