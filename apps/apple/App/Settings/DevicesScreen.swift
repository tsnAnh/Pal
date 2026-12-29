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
            if let selected, !SettingsHeroMetrics.isMac {
                DeviceDetailScreen(device: selected, model: model, hub: hub, connection: connection) { self.selected = nil }
            } else {
                SettingsPage(title: "Manage your devices", identifier: "devicesScreen", back: back) {
                    DevicesSection(model: model, hub: hub, connection: connection, selected: $selected)
                }
                .refreshable { await model.load(api: hub.api, localDeviceID: connection.localDeviceID) }
            }
        }
        .task { await model.load(api: hub.api, localDeviceID: connection.localDeviceID) }
        .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
            MacDialogContent(
                String(localized: "Devices"),
                message: model.failure ?? "",
                actions: [MacDialogAction("OK", role: .cancel)]
            )
        }
    }
}

struct DevicesSection: View {
    let model: DevicesModel
    let hub: SettingsHub
    let connection: ConnectionModel
    @Binding var selected: DeviceEntry?

    @State private var removing: DeviceEntry?

    var body: some View {
        #if os(macOS)
        confirmable
            .macSheet(item: $selected, size: .compact) { device in
                DeviceDetailSheet(device: device, model: model, hub: hub, connection: connection) { selected = nil }
            }
        #else
        content
        #endif
    }

    private var confirmable: some View {
        content
            .macConfirm(item: $removing) { device in
                DeviceRemoval.dialog(for: device) {
                    Task { _ = await model.forget(device, api: hub.api, localDeviceID: connection.localDeviceID) }
                }
            }
    }

    @ViewBuilder
    private var content: some View {
        switch model.state {
        case .loading:
            SettingsCard(identifier: "devicesLoading") {
                LoadingRow(title: "Devices", identifier: "devicesLoadingRow")
            }
        case .failed(let message):
            FailureCard(message: message, identifier: "devicesFailure") {
                Task { await model.load(api: hub.api, localDeviceID: connection.localDeviceID) }
            }
        case .loaded(let devices):
            SettingsCard(identifier: "devicesCard") {
                ForEach(devices) { device in
                    DeviceRow(device: device, open: { selected = device }, remove: { removing = device })
                }
            }
        }
    }
}

private enum DeviceRemoval {
    @MainActor
    static func dialog(for device: DeviceEntry, remove: @escaping @MainActor () -> Void) -> MacDialogContent {
        MacDialogContent(
            String(localized: "Remove \(device.name)?"),
            message: String(localized: "It will be signed out and will stop receiving notifications."),
            actions: [
                MacDialogAction("Remove", role: .destructive, perform: remove),
                MacDialogAction("Cancel", role: .cancel),
            ]
        )
    }
}

private struct DeviceRow: View {
    let device: DeviceEntry
    let open: () -> Void
    let remove: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Button(action: open) {
                HStack(spacing: 12) {
                    SettingsIconTile(symbol: device.symbolName)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(device.name)
                            .hermesText(.rowTitle)
                            .foregroundStyle(PalTokens.textPrimary)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(device.kindLabel)
                            .hermesText(.rowSubtitle)
                            .foregroundStyle(PalTokens.textSecondary)
                        HStack(spacing: 5) {
                            StatusDot(isOn: device.isOnline)
                            Text(device.statusText(now: Date()))
                                .hermesText(.rowSubtitle)
                                .foregroundStyle(PalTokens.textSecondary)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if !SettingsHeroMetrics.isMac {
                        PalIcon("chevron.right", ink: .tertiary).font(.subheadline).accessibilityHidden(true)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("device-\(device.id)")
            if SettingsHeroMetrics.isMac, !device.isThisDevice {
                Button("Remove", action: remove)
                    .glassButtonStyle()
                    .accessibilityIdentifier("deviceRemove-\(device.id)")
            }
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, 8)
        .frame(minHeight: 65)
    }
}

private struct DeviceDetailContent: View {
    let device: DeviceEntry
    let model: DevicesModel
    let hub: SettingsHub
    let connection: ConnectionModel
    let removed: () -> Void

    @State private var confirming = false

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.cardGap) {
            SettingsCard(identifier: "deviceDetailCard") {
                SettingsValueRow("Type", value: device.kindLabel, identifier: "deviceDetailType")
                SettingsValueRow(DateSentence.statusLabel(), value: device.statusText(now: Date()), identifier: "deviceDetailStatus")
            }
            if !device.isThisDevice {
                SettingsCard(identifier: "deviceRemoveCard") {
                    SettingsTileRow(
                        title: String(localized: "Remove Device"), symbol: "trash", role: .destructive,
                        identifier: "deviceRemoveRow", action: { confirming = true }
                    )
                }
            }
        }
        .macConfirm(isPresented: $confirming) {
            DeviceRemoval.dialog(for: device) {
                Task { if await model.forget(device, api: hub.api, localDeviceID: connection.localDeviceID) { removed() } }
            }
        }
    }
}

struct DeviceDetailScreen: View {
    let device: DeviceEntry
    let model: DevicesModel
    let hub: SettingsHub
    let connection: ConnectionModel
    let back: () -> Void

    var body: some View {
        SettingsPage(title: device.name, identifier: "deviceDetailScreen", back: back) {
            DeviceDetailContent(device: device, model: model, hub: hub, connection: connection, removed: back)
        }
    }
}

#if os(macOS)
private struct DeviceDetailSheet: View {
    let device: DeviceEntry
    let model: DevicesModel
    let hub: SettingsHub
    let connection: ConnectionModel
    let close: () -> Void

    var body: some View {
        SheetChrome(title: device.name, accessibilityIdentifier: "deviceDetailScreen", onLeading: close) {
            ScrollView {
                DeviceDetailContent(device: device, model: model, hub: hub, connection: connection, removed: close)
                    .padding(.horizontal, PalMetrics.screenMargin)
            }
        }
    }
}
#endif
