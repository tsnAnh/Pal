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
