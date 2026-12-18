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
    @State private var removing: DeviceEntry?

    init(hub: SettingsHub, connection: ConnectionModel) {
        self.hub = hub
        self.connection = connection
        _computer = LazyState { BotComputerSettingsModel(surfaces: connection.surfaces) }
        _devices = LazyState { DevicesModel(surfaces: connection.surfaces) }
    }

    var body: some View {
        MacSectionPage(section: .computer) {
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
                    Text(diskText).font(.system(size: 11.5)).foregroundStyle(PalTokens.textSecondary)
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
                .font(.system(size: 12, weight: .light))
                .frame(width: 20)
            VStack(alignment: .leading, spacing: 2) {
                Text(device.name).font(.system(size: 12, weight: .medium)).foregroundStyle(PalTokens.textPrimary)
                HStack(spacing: 5) {
                    StatusDot(isOn: device.isOnline)
                    Text(device.subtitle(now: Date())).font(.system(size: 11)).foregroundStyle(PalTokens.textSecondary)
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
