import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

enum SettingsCopy {
    static let vaultSubtitle = "Logins, cards and contact info your Bots can use"
    static let timeZoneAutoTitle = "Set Time Zone Automatically"
    static let timeZoneAutoSubtitle = "Your Bot's computer follows this device's time zone."
}

struct SettingsSheet: View {
    @Bindable var model: ConnectionModel
    let hub: SettingsHub
    let hostPool: DeviceHostPool
    let onClose: () -> Void

    @Environment(ReportCenter.self) private var reports: ReportCenter?
    @State private var path: [SettingsDestination]
    @State private var appsRequest = AppsRequest()

    init(
        model: ConnectionModel, hub: SettingsHub, hostPool: DeviceHostPool, initialDestination: SettingsDestination?,
        onClose: @escaping () -> Void
    ) {
        self.model = model
        self.hub = hub
        self.hostPool = hostPool
        self.onClose = onClose
        let start = initialDestination.flatMap { $0.platforms.contains(.phone) ? $0 : nil }
        _path = State(initialValue: start.map { [$0] } ?? [])
    }

    var body: some View {
        NavigationStack(path: $path) {
            SettingsRootView(hub: hub, connection: model, onClose: onClose) { open($0) }
                .environment(\.sheetChromeHostedInNavigation, true)
                .navigationDestination(for: SettingsDestination.self) { destination in
                    SettingsDestinationView(
                        destination: destination,
                        context: SettingsContext(
                            hub: hub, hostPool: hostPool, apps: appsRequest, openApps: openApps, open: open, back: { path.removeLast() }
                        )
                    )
                    .environment(\.sheetChromeHostedInNavigation, true)
                }
        }
        .environment(\.groupedCardDividers, true)
        .environment(\.groupedCardStyle, .insetGrouped)
        .reportSheetHost(reports)
        .macAlert(isPresented: Binding(get: { hub.message != nil }, set: { if !$0 { hub.message = nil } })) {
            MacDialogContent(
                String(localized: "Settings"),
                message: hub.message ?? "",
                actions: [MacDialogAction("OK", role: .cancel)]
            )
        }
        .task { await hub.refresh() }
    }

    private func open(_ destination: SettingsDestination) {
        if destination == .apps { appsRequest = AppsRequest() }
        path.append(destination)
    }

    private func openApps(_ request: AppsRequest) {
        appsRequest = request
        path.append(.apps)
    }
}
