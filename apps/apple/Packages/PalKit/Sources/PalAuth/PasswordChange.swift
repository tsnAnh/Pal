import Foundation
import PalDiagnostics
import PalREST

public enum PasswordChangeError: Error, Sendable, Equatable {
    case weakPassword(String?)
    case invalidCurrentPassword
    case notSupported
    case rateLimited
    case unavailable
    case sessionExpired
    case inProgress
    case rejected
}

public struct PasswordChangeForm: Sendable, Equatable {
    public static let minimumLength = 12
    public static let maximumLength = 1024

    public enum Issue: Sendable, Equatable {
        case tooShort
        case tooLong
        case sameAsCurrent
        case confirmationMismatch
    }

    public var current: String
    public var new: String
    public var confirmation: String

    public init(current: String = "", new: String = "", confirmation: String = "") {
        self.current = current
        self.new = new
        self.confirmation = confirmation
    }

    public var newPasswordIssue: Issue? {
        guard !new.isEmpty else { return nil }
        if new.unicodeScalars.count < Self.minimumLength { return .tooShort }
        if new.unicodeScalars.count > Self.maximumLength { return .tooLong }
        if !current.isEmpty, new == current { return .sameAsCurrent }
        return nil
    }

    public var confirmationIssue: Issue? {
        guard !confirmation.isEmpty, confirmation != new else { return nil }
        return .confirmationMismatch
    }

    public var isSubmittable: Bool {
        !current.isEmpty && !new.isEmpty && newPasswordIssue == nil && confirmation == new
    }
}

struct PasswordChangeBody: Encodable, Sendable {
    var currentPassword: String
    var newPassword: String
    var deviceID: String?
    var refreshToken: String

    enum CodingKeys: String, CodingKey {
        case currentPassword = "current_password"
        case newPassword = "new_password"
        case deviceID = "device_id"
        case refreshToken = "refresh_token"
    }
}

private struct PasswordChangeFailureBody: Decodable {
    var error: String?
    var detail: String?
}

extension NativeAuthAPI {
    static let passwordPath = "/api/auth/password"

    func changePassword(current: String, new: String, refreshToken: String, bearer: String) async throws -> TokenSet {
        var request = URLRequest(url: baseURL.endpoint(Self.passwordPath))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("Bearer \(bearer)", forHTTPHeaderField: "Authorization")
        let body = PasswordChangeBody(currentPassword: current, newPassword: new, deviceID: boundDeviceID, refreshToken: refreshToken)
        do {
            request.httpBody = try JSONEncoder().encode(body)
        } catch {
            throw RESTError.encoding
        }
        let result = try await transport.send(request)
        let status = result.response.statusCode
        diagnostics.debug("auth", "POST \(Self.passwordPath) -> \(status)")
        guard status == 200 else { throw Self.passwordChangeFailure(status: status, data: result.data) }
        guard let payload = try? JSONDecoder().decode(TokenSet.Payload.self, from: result.data) else { throw RESTError.decoding }
        return TokenSet(payload: payload, now: now())
    }

    static func passwordChangeFailure(status: Int, data: Data) -> PasswordChangeError {
        let body = try? JSONDecoder().decode(PasswordChangeFailureBody.self, from: data)
        switch (status, body?.error) {
        case (400, "weak_password"): return .weakPassword(userFacing(body?.detail))
        case (401, _): return .sessionExpired
        case (403, "invalid_current_password"): return .invalidCurrentPassword
        case (404, _), (405, _), (409, _): return .notSupported
        case (429, _): return .rateLimited
        case (503, _): return .unavailable
        default: return .rejected
        }
    }

    private static func userFacing(_ detail: String?) -> String? {
        guard let trimmed = detail?.trimmingCharacters(in: .whitespacesAndNewlines), !trimmed.isEmpty else { return nil }
        return String(trimmed.prefix(200))
    }
}
