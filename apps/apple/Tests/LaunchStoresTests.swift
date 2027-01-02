import Foundation
import PalAuth
import PalREST
import Testing

@testable import Pal

@MainActor
struct LaunchStoresTests {
    private static let deviceID = "synthetic-device-0001"

    private func syntheticStores() throws -> LaunchStores {
        let tokens = TokenSet(
            accessToken: "synthetic-access", refreshToken: "synthetic-refresh",
            expiresAt: .distantFuture, provider: "basic", userID: "synthetic-user"
        )
        let credentials = StoredCredentials(baseURL: try GatewayBaseURL(validating: "https://gateway.invalid"), tokens: tokens)
        return LaunchStores(
            credentials: InMemoryCredentialStore(credentials),
            deviceID: InMemoryDeviceIDStore(Self.deviceID)
        )
    }

    @Test func unitTestHostNeverAsksForTheKeychainStores() throws {
        #if os(macOS)
        #expect(TestHostMode.isActive)
        #endif
        let stores = try syntheticStores()
        var requests = 0

        let model = ConnectionModel.live(isTestHost: true) {
            requests += 1
            return stores
        }

        #expect(requests == 0)
        #expect(model.auth.restoredIdentity == nil)
        #expect(model.localDeviceID != Self.deviceID)
    }

    @Test func normalLaunchRestoresFromTheKeychainStores() throws {
        let stores = try syntheticStores()

        let model = ConnectionModel.live(isTestHost: false) { stores }

        #expect(model.auth.restoredIdentity?.userID == "synthetic-user")
        #expect(model.localDeviceID == Self.deviceID)
    }
}
