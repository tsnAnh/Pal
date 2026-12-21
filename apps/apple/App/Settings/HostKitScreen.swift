import PalBotProfile
import PalDesign
import SwiftUI

enum HostKitCopy {
    static let title = "Kit"
    static let rowSubtitle = "Version, update, key and reloads on this host"
    static let footnote = "The kit on the computer you're connected to. Operations run one at a time."
}

struct HostKitScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: KitModel
    @State private var confirmingGatewayReload = false
    @State private var confirmingRotate = false

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        let connection = hub.connection
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        _model = LazyState { KitModel(client: KitClient(gateway: gateway), surfaces: connection.surfaces) }
    }

    var body: some View {
        SettingsPage(title: HostKitCopy.title, identifier: "hostKitScreen", back: back) {
            hero
            if model.report?.status != nil || model.credentialText != nil {
                SettingsCard(identifier: "hostKitStatusCard") {
                    if let status = model.report?.status {
                        SettingsValueRow("Status", value: status, subtitle: model.report?.message, identifier: "hostKitStatus")
                    }
                    if let credential = model.credentialText {
                        SettingsValueRow("Key", value: credential, identifier: "hostKitCredential")
                    }
                }
            }
            if model.phase != .failed(.gatewayUnsupported) {
                actionsCard
                reloadCard
            }
            outcomeNote
            SettingsFootnote(footnoteText, identifier: "hostKitFootnote")
        }
        .task { await model.refreshStatus() }
        .refreshable { await model.refreshStatus() }
        .macConfirm(isPresented: $confirmingGatewayReload) {
            MacDialogContent(
                String(localized: "Reload the gateway?"),
                message: String(localized: "Chats on this host reconnect once it is back."),
                actions: [
                    MacDialogAction("Reload gateway", role: .destructive) { Task { await model.reload(.gateway) } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
        .macConfirm(isPresented: $confirmingRotate) {
            MacDialogContent(
                String(localized: "Replace the app's key to the kit?"),
                message: String(localized: "The app uses the new key from its next request."),
                actions: [
                    MacDialogAction("Replace key", role: .destructive) { Task { await model.rotate() } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
    }

    private static let tileFill = Color(red: 0xA9 / 255, green: 0x82 / 255, blue: 0x5B / 255) // glass-lint: ok

    private var hero: some View {
        SettingsHeroLayout {
            SettingsIconTile(symbol: "shippingbox", size: .hero, fill: Self.tileFill, glyph: .white)
                .padding(.bottom, 10)
            SettingsHeroLabel(text: String(localized: "Version"))
            SettingsHeroValue(text: versionText, identifier: "hostKitVersion")
        }
    }

    private var actionsCard: some View {
        SettingsCard(identifier: "hostKitActionsCard") {
            SettingsTileRow(
                title: title(.update, idle: String(localized: "Update kit"), busy: String(localized: "Updating…")),
                symbol: "arrow.down.circle",
                accessory: model.running == .update ? .spinner : .none,
                identifier: "hostKitUpdateRow", action: { Task { await model.update() } }
            )
            .disabled(!model.canAct)
            SettingsTileRow(
                title: title(.rotate, idle: String(localized: "Rotate key"), busy: String(localized: "Rotating…")),
                symbol: "lock",
                accessory: model.running == .rotate ? .spinner : .none,
                identifier: "hostKitRotateRow", action: { confirmingRotate = true }
            )
            .disabled(!model.canRotate)
        }
    }

    private var reloadCard: some View {
        SettingsCard(identifier: "hostKitReloadCard") {
            SettingsTileRow(
                title: title(.reload, idle: String(localized: "Reload routes"), busy: String(localized: "Reloading…")),
                symbol: "globe",
                accessory: model.running == .reload ? .spinner : .none,
                identifier: "hostKitReloadRoutesRow", action: { Task { await model.reload(.routes) } }
            )
            .disabled(!model.canAct)
            SettingsTileRow(
                title: String(localized: "Reload gateway"), symbol: "server.rack",
                identifier: "hostKitReloadGatewayRow", action: { confirmingGatewayReload = true }
            )
            .disabled(!model.canAct)
        }
    }

    @ViewBuilder
    private var outcomeNote: some View {
        if let text = outcomeText {
            SettingsFootnote(text, identifier: "hostKitOutcome")
        }
    }

    private func title(_ operation: KitOperation, idle: String, busy: String) -> String {
        model.running == operation ? busy : idle
    }

    private var versionText: String {
        switch model.phase {
        case .loading: " "
        case .ready(let report): report.version ?? "Unknown"
        case .failed(.kitUnavailable): "Not installed"
        case .failed(.busy): "Updating…"
        case .failed(.gatewayUnsupported): "Not supported yet"
        case .failed: "Unavailable"
        }
    }

    private var footnoteText: String {
        if case .failed(let failure) = model.phase { return failure.message }
        return HostKitCopy.footnote
    }

    private var outcomeText: String? {
        switch model.outcome {
        case nil: return nil
        case .succeeded(_, let report)?: return [report.message ?? "Done.", report.nextAction].compactMap { $0 }.joined(separator: " ")
        case .failed(_, let failure)?:
            return [failure.message, failure.tail].compactMap { $0 }.joined(separator: " ")
        }
    }
}
