import Foundation
import PalAuth
import PalDiagnostics
import PalClient
import PalREST
import PalTransport

struct LaunchStores {
    let credentials: any CredentialStore
    let deviceID: any DeviceIDStore
}

extension ConnectionModel {
    static func live(
        isTestHost: Bool = TestHostMode.isActive,
        keychain: () -> LaunchStores = { ConnectionModel.keychainStores() }
    ) -> ConnectionModel {
        let diagnostics = Diagnostics.osLog()
        let stores = isTestHost
            ? LaunchStores(credentials: InMemoryCredentialStore(), deviceID: InMemoryDeviceIDStore())
            : keychain()
        let store = stores.credentials
        if ProcessInfo.processInfo.arguments.contains("-hermes-reset-credentials") {
            try? store.clear()
        }
        let transport = URLSessionHTTPTransport()
        let identity = DeviceIdentity.resolve(
            store: stores.deviceID,
            formFactor: DeviceInfo.formFactor,
            appVersion: DeviceIdentity.appVersion(of: .main),
            model: DeviceInfo.hardwareIdentifier,
            os: DeviceInfo.osDescription,
            diagnostics: diagnostics
        )
        let auth: AuthSession
        var keychainUnavailable = false
        do {
            auth = try AuthSession(store: store, transport: transport, diagnostics: diagnostics, deviceID: identity.deviceID)
        } catch KeychainError.corruptItem {
            try? store.clear()
            auth = Self.keychainSession(store: store, transport: transport, diagnostics: diagnostics, deviceID: identity.deviceID)
        } catch {
            diagnostics.info("auth", "credentials unavailable at launch: \(Diagnostics.describe(error))")
            keychainUnavailable = true
            auth = AuthSession(signedOutWith: transport, diagnostics: diagnostics, deviceID: identity.deviceID)
        }
        return ConnectionModel(
            auth: auth,
            transport: transport,
            diagnostics: diagnostics,
            initialBaseURL: "",
            presence: ReachPresence(identity: identity, diagnostics: diagnostics),
            localDeviceID: identity.deviceID,
            keychainUnavailable: keychainUnavailable
        )
    }

    private static let keychainService = Bundle.main.bundleIdentifier ?? "dev.tsnanh.pal"

    static func keychainStores() -> LaunchStores {
        LaunchStores(
            credentials: credentialStore(),
            deviceID: KeychainDeviceIDStore(service: KeychainNamespace.qualified("\(keychainService).device"))
        )
    }

    static func credentialStore() -> KeychainCredentialStore {
        KeychainCredentialStore(service: KeychainNamespace.qualified("\(keychainService).credentials"))
    }

    private static func keychainSession(
        store: any CredentialStore,
        transport: any HTTPTransport,
        diagnostics: Diagnostics,
        deviceID: String
    ) -> AuthSession {
        (try? AuthSession(store: store, transport: transport, diagnostics: diagnostics, deviceID: deviceID))
            ?? AuthSession(signedOutWith: transport, diagnostics: diagnostics, deviceID: deviceID)
    }
}
