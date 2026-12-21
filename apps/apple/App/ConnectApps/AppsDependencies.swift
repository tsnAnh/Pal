import Observation
import PalConnect

@MainActor
@Observable
final class AppsDependencies {
    let connection: ConnectionModel
    let hostPool: DeviceHostPool
    let roster: RosterModel

    init(connection: ConnectionModel, hostPool: DeviceHostPool, roster: RosterModel) {
        self.connection = connection
        self.hostPool = hostPool
        self.roster = roster
    }
}

@MainActor
@Observable
final class AppsSignInBadge {
    private(set) var count: Int?

    private let store: ConnectCatalogStore

    init(connection: ConnectionModel, profile: String? = nil) {
        store = connection.connectCatalogStore(profile: profile)
        count = store.held?.needsSignInCount
    }

    func refresh() async {
        if count == nil, let restored = await store.restored() { count = restored.needsSignInCount }
        if let fresh = try? await store.refreshed() { count = fresh.needsSignInCount }
    }
}
