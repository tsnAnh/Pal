#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

struct MacComputerSection: View {
    let hub: SettingsHub
    let connection: ConnectionModel

    @LazyState private var computer: BotComputerSettingsModel
    @LazyState private var devices: DevicesModel
    @State private var confirmingReset = false
    @State private var selectedDevice: DeviceEntry?

    init(hub: SettingsHub, connection: ConnectionModel) {
        self.hub = hub
        self.connection = connection
        _computer = LazyState { BotComputerSettingsModel(surfaces: connection.surfaces) }
        _devices = LazyState { DevicesModel(surfaces: connection.surfaces) }
    }

    var body: some View {
        MacSectionPage(destination: .botComputer) {
            devicesCard
            computerCard
        }
        .task { await computer.load(api: hub.api) }
        .task { await devices.load(api: hub.api, localDeviceID: connection.localDeviceID) }
        .macConfirm(isPresented: $confirmingReset) {
            MacDialogContent(
                String(localized: "Reset Computer?"),
                message: String(localized: "Rebuild from your last saved snapshot. Very recent changes may be lost."),
                actions: [
                    MacDialogAction("Reset Computer", role: .destructive) { Task { await computer.reset(api: hub.api) } },
                    MacDialogAction("Cancel", role: .cancel)
                ]
            )
        }
        .macAlert(isPresented: Binding(
            get: { computer.failure != nil || devices.failure != nil },
            set: { if !$0 { computer.failure = nil; devices.failure = nil } }
        )) {
            MacDialogContent(String(localized: "Computer"), message: computer.failure ?? devices.failure ?? "", actions: [
                MacDialogAction("OK", role: .cancel)
            ])
        }
    }

    private var diskText: String {
        switch computer.state {
        case .loading: " "
        case .loaded(let summary): summary.disk.text
        case .failed: String(localized: "Unavailable")
        }
    }

    private var computerCard: some View {
        MacGroup(title: "Bot's computer") {
            MacCard(identifier: "botComputerResetCard") {
                MacRow(title: String(localized: "Disk space"), identifier: "botComputerDisk") {
                    Text(diskText).font(.subheadline).foregroundStyle(PalTokens.textSecondary)
                }
                MacRow(
                    title: String(localized: "Reset Computer"),
                    subtitle: String(localized: "Rebuild from your last saved snapshot. Very recent changes may be lost."),
                    identifier: "botComputerResetRow"
                ) {
                    Button("Reset") { confirmingReset = true }
                        .glassButtonStyle()
                        .disabled(computer.isResetting)
                        .accessibilityIdentifier("botComputerResetButton")
                }
            }
            MacFootnote(text: computer.notice ?? String(localized: "The one computer your Bots share."), identifier: "botComputerFootnote")
        }
    }

    private var devicesCard: some View {
        MacGroup(title: "Manage devices") {
            DevicesSection(model: devices, hub: hub, connection: connection, selected: $selectedDevice)
        }
    }
}

#endif
