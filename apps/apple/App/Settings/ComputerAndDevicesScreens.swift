import PalDesign
import PalProtocol
import PalSettings
import Observation
import SwiftUI

@MainActor
@Observable
final class DevicesModel {
    private(set) var state: Loadable<[DeviceEntry]> = .loading
    var failure: String?

    private let surfaces: SurfaceCache
    private static let surfaceKey = SurfaceKey.screen("devices")

    init(surfaces: SurfaceCache) {
        self.surfaces = surfaces
    }

    func load(api: SettingsAPI, localDeviceID: String?) async {
        if state.value == nil, let cached = await surfaces.value([DeviceEntry].self, Self.surfaceKey), state.value == nil {
            state = .loaded(cached)
        }
        do {
            let devices = DeviceEntry.ordered(try await api.devices(), localDeviceID: localDeviceID)
            state = .loaded(devices)
            surfaces.persist(devices, Self.surfaceKey)
        } catch is CancellationError {
            return
        } catch {
            if state.value == nil { state = .failed(SettingsFailure(error).message) }
        }
    }

    func forget(_ device: DeviceEntry, api: SettingsAPI, localDeviceID: String?) async -> Bool {
        do {
            try await api.forgetDevice(id: device.id)
            await load(api: api, localDeviceID: localDeviceID)
            return true
        } catch {
            failure = SettingsFailure(error).message
            return false
        }
    }
}

struct DevicesScreen: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    let back: () -> Void

    @LazyState private var model: DevicesModel
    @State private var selected: DeviceEntry?

    init(hub: SettingsHub, connection: ConnectionModel, back: @escaping () -> Void) {
        self.hub = hub
        self.connection = connection
        self.back = back
        _model = LazyState { DevicesModel(surfaces: connection.surfaces) }
    }

    var body: some View {
        Group {
            if let selected {
                DeviceDetailScreen(device: selected, model: model, hub: hub, connection: connection) { self.selected = nil }
            } else {
                list
            }
        }
        .task { await model.load(api: hub.api, localDeviceID: connection.localDeviceID) }
    }

    private var list: some View {
        SettingsPage(title: "Manage your devices", identifier: "devicesScreen", back: back) {
            switch model.state {
            case .loading:
                GroupedCard(accessibilityIdentifier: "devicesLoading") {
                    LoadingRow(title: "Devices", identifier: "devicesLoadingRow")
                }
            case .failed(let message):
                FailureCard(message: message, identifier: "devicesFailure") {
                    Task { await model.load(api: hub.api, localDeviceID: connection.localDeviceID) }
                }
            case .loaded(let devices):
                GroupedCard(accessibilityIdentifier: "devicesCard") {
                    ForEach(devices) { device in
                        SignedInDeviceRow(device: device) { selected = device }
                    }
                }
            }
        }
        .refreshable { await model.load(api: hub.api, localDeviceID: connection.localDeviceID) }
    }
}

private struct SignedInDeviceRow: View {
    let device: DeviceEntry
    let open: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        LeadingSettingsRow(
            title: device.name, subtitle: device.subtitle(now: Date()), trailing: .chevron, leadingSpacing: 8,
            accessibilityIdentifier: "device-\(device.id)", action: open
        ) {
            HStack(spacing: 8) {
                StatusDot(isOn: device.isOnline)
                PalIcon(device.symbolName, ink: .secondary)
                    .font(.ramp(iOS: .title3, mac: .title, weight: .light))
                    .frame(width: 26)
                    .accessibilityHidden(true)
            }
        }
        .frame(minHeight: 65)
    }
}

private struct DeviceDetailScreen: View {
    let device: DeviceEntry
    let model: DevicesModel
    let hub: SettingsHub
    let connection: ConnectionModel
    let back: () -> Void

    @State private var confirming = false

    var body: some View {
        SettingsPage(title: device.name, identifier: "deviceDetailScreen", back: back) {
            GroupedCard(accessibilityIdentifier: "deviceDetailCard") {
                SettingsRow.value("Type", value: device.kindLabel, accessibilityIdentifier: "deviceDetailType")
                SettingsRow.value(
                    "Status", value: device.statusText(now: Date()), accessibilityIdentifier: "deviceDetailStatus"
                )
            }
            if !device.isThisDevice {
                GroupedCard(accessibilityIdentifier: "deviceRemoveCard") {
                    SettingsRow.destructive("Remove Device", accessibilityIdentifier: "deviceRemoveRow", action: { confirming = true })
                }
            }
        }
        .macConfirm(isPresented: $confirming) {
            MacDialogContent(
                String(localized: "Remove \(device.name)?"),
                message: String(localized: "It will be signed out and will stop receiving notifications."),
                actions: [
                    MacDialogAction("Remove", role: .destructive) {
                        Task { if await model.forget(device, api: hub.api, localDeviceID: connection.localDeviceID) { back() } }
                    },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
        .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
            MacDialogContent(
                String(localized: "Devices"),
                message: model.failure ?? "",
                actions: [MacDialogAction("OK", role: .cancel)]
            )
        }
    }
}
