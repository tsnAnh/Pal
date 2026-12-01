import Foundation
import PalDiagnostics
import PalProtocol
import PalTransport

public struct DeviceToolStack: Sendable {
    public let host: DeviceToolHost
    public let profile: String?
    public let ledger: ConnectorLedger
    public let executor: DeviceToolExecutor
    let alwaysOn: [DeviceConnectorID]

    public static func make(
        host: DeviceToolHost,
        profile: String?,
        providers: DeviceProviders,
        permissions: any DevicePermissions,
        consent: any ConsentPrompting,
        environment: DeviceToolEnvironment = DeviceToolEnvironment()
    ) -> DeviceToolStack {
        let ledger = ConnectorLedger(api: HostConnectorsAPI(host: host, profile: profile))
        let executor = DeviceToolExecutor(providers: providers, permissions: permissions, ledger: ledger, consent: consent, environment: environment)
        return DeviceToolStack(host: host, profile: profile, ledger: ledger, executor: executor, alwaysOn: providers.availableConnectors)
    }
}
