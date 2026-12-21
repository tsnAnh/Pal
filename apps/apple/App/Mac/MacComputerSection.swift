#if os(macOS)
import PalDesign
import PalSettings
import SwiftUI

struct MacComputerSection: View {
    let hub: SettingsHub
    let connection: ConnectionModel

    @LazyState private var devices: DevicesModel
    @State private var selectedDevice: DeviceEntry?

    init(hub: SettingsHub, connection: ConnectionModel) {
        self.hub = hub
        self.connection = connection
        _devices = LazyState { DevicesModel(surfaces: connection.surfaces) }
    }

    var body: some View {
        MacSectionPage(destination: .botComputer) {
            BotComputerContent(hub: hub)
            MacGroup(title: "Manage devices") {
                DevicesSection(model: devices, hub: hub, connection: connection, selected: $selectedDevice)
            }
        }
        .task { await devices.load(api: hub.api, localDeviceID: connection.localDeviceID) }
        .macAlert(isPresented: Binding(get: { devices.failure != nil }, set: { if !$0 { devices.failure = nil } })) {
            MacDialogContent(String(localized: "Devices"), message: devices.failure ?? "", actions: [MacDialogAction("OK", role: .cancel)])
        }
    }
}

#endif
