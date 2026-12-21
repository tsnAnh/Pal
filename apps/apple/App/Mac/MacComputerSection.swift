#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

struct MacComputerSection: View {
    let hub: SettingsHub
    let connection: ConnectionModel

    @LazyState private var devices: DevicesModel
    @State private var removing: DeviceEntry?

    init(hub: SettingsHub, connection: ConnectionModel) {
        self.hub = hub
        self.connection = connection
        _devices = LazyState { DevicesModel(surfaces: connection.surfaces) }
    }

    var body: some View {
        MacSectionPage(destination: .botComputer) {
            devicesCard
            BotComputerContent(hub: hub)
        }
        .task { await devices.load(api: hub.api, localDeviceID: connection.localDeviceID) }
        .macConfirm(isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } })) {
            MacDialogContent(
                removing.map { String(localized: "Remove \($0.name)?") } ?? "",
                message: String(localized: "It will be signed out and will stop receiving notifications."),
                actions: [
                    MacDialogAction("Remove", role: .destructive) {
                        if let device = removing {
                            Task { _ = await devices.forget(device, api: hub.api, localDeviceID: connection.localDeviceID) }
                        }
                        removing = nil
                    },
                    MacDialogAction("Cancel", role: .cancel) { removing = nil }
                ]
            )
        }
        .macAlert(isPresented: Binding(get: { devices.failure != nil }, set: { if !$0 { devices.failure = nil } })) {
            MacDialogContent(String(localized: "Computer"), message: devices.failure ?? "", actions: [
                MacDialogAction("OK", role: .cancel)
            ])
        }
    }

    @ViewBuilder
    private var devicesCard: some View {
        MacGroup(title: "Manage devices") {
            switch devices.state {
            case .loading:
                MacCard { MacLoading() }
            case .failed(let message):
                MacFailure(message: message) { Task { await devices.load(api: hub.api, localDeviceID: connection.localDeviceID) } }
            case .loaded(let entries):
                MacCard(identifier: "devicesCard") {
                    ForEach(entries) { deviceRow($0) }
                }
            }
        }
    }

    private func deviceRow(_ device: DeviceEntry) -> some View {
        HStack(spacing: 10) {
            PalIcon(device.symbolName, ink: .secondary)
                .font(.callout.weight(.light))
                .frame(width: 20)
            VStack(alignment: .leading, spacing: 2) {
                Text(device.name).font(.body.weight(.medium)).foregroundStyle(PalTokens.textPrimary)
                HStack(spacing: 5) {
                    StatusDot(isOn: device.isOnline)
                    Text(device.subtitle(now: Date())).font(.subheadline).foregroundStyle(PalTokens.textSecondary)
                }
            }
            Spacer()
            if !device.isThisDevice {
                Button("Remove") { removing = device }
                    .glassButtonStyle()
                    .accessibilityIdentifier("deviceRemove-\(device.id)")
            }
        }
        .padding(.horizontal, 13)
        .frame(minHeight: 53)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("device-\(device.id)")
    }
}

#endif
