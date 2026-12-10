import Foundation
import PalProtocol

public protocol ChatConnectionClient: Sendable {
    func connections() async throws -> [ChatConnectionWire]
    func setSendGrant(provider: String, enabled: Bool) async throws -> Bool
}
