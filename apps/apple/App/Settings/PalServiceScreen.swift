import PalBotProfile
import PalDesign
import SwiftUI

struct PalServiceScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: GatewayServiceModel
    @LazyState private var host: HostServerModel

    private static let sinceStyle = Date.FormatStyle(date: .abbreviated, time: .shortened)

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        let connection = hub.connection
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        _model = LazyState { GatewayServiceModel(client: GatewayServiceClient(gateway: gateway), surfaces: connection.surfaces) }
        _host = LazyState { HostServerModel(client: HostServerClient(gateway: gateway), surfaces: connection.surfaces) }
    }

    var body: some View {
        SettingsPage(title: "Server", identifier: "hermesServiceScreen", back: back) {
            VStack(alignment: .leading, spacing: 12) {
                hero
                if let info = model.info { actions(info) }
                if model.loadFailed || model.isUnreachable { retryCard }
                notice
            }
            #if os(macOS)
            if hub.connection.isLocalEngine {
                LocalEngineSettingsSection(engine: hub.connection.localEngine)
            }
            #endif
            ServerHealthSection(host: host)
            ServerLogSection(host: host)
        }
        .task {
            await model.load()
            await host.refresh()
        }
        .refreshable {
            await model.load()
            await host.refresh()
        }
    }

    private var hero: some View {
        SettingsStatusHero(
            tone: model.tone,
            label: String(localized: "Status"),
            headline: model.stateText,
            lines: heroLines,
            isLoading: model.info == nil && !model.loadFailed && !model.isUnreachable,
            identifier: "hermesServiceState"
        )
    }

    private var heroLines: [String] {
        var lines: [String] = []
        if let since = model.info?.startedAt {
            lines.append(String(localized: "Running since \(Self.sinceStyle.format(since))"))
        }
        lines.append(hub.connection.gatewayHost)
        return lines
    }

    @ViewBuilder
    private func actions(_ info: GatewayServiceInfo) -> some View {
        if info.canRestart || info.canInstall {
            SettingsCard(identifier: "hermesServiceActionCard") {
                if info.canRestart {
                    SettingsTileRow(
                        title: model.activity == .restarting ? model.restartingTitle : String(localized: "Restart Pal"),
                        symbol: "arrow.counterclockwise",
                        subtitle: info.activeRuns > 0 ? String(localized: "A chat is running. Restart once it finishes.") : nil,
                        accessory: model.activity == .restarting ? .spinner : .none,
                        identifier: "hermesServiceRestartRow",
                        action: { Task { await model.restart() } }
                    )
                    .disabled(model.isBusy)
                }
                if info.canInstall {
                    SettingsTileRow(
                        title: model.activity == .installing ? String(localized: "Installing…") : String(localized: "Start Pal automatically"),
                        symbol: "clock",
                        subtitle: String(localized: "Keeps Pal and its scheduled jobs running when you sign in."),
                        accessory: model.activity == .installing ? .spinner : .none,
                        identifier: "hermesServiceInstallRow",
                        action: { Task { await model.install() } }
                    )
                    .disabled(model.isBusy)
                }
            }
        }
    }

    private var retryCard: some View {
        SettingsCard(identifier: "hermesServiceRetryCard") {
            SettingsTileRow(
                title: String(localized: "Check again"), symbol: "arrow.counterclockwise",
                identifier: "hermesServiceRetryRow", action: { Task { await model.load() } }
            )
            .disabled(model.isBusy)
        }
    }

    @ViewBuilder
    private var notice: some View {
        if let text = model.noticeText, model.noticeIsProblem {
            Text(text)
                .hermesText(.rowSubtitle)
                .foregroundStyle(.red)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, SettingsSurface.rowInset)
                .settingsPageMargin()
                .accessibilityIdentifier("hermesServiceFootnote")
        } else {
            SettingsFootnote(model.noticeText ?? footnote, identifier: "hermesServiceFootnote")
        }
    }

    private var footnote: String {
        #if os(macOS)
        if hub.connection.isLocalEngine && model.info?.reason == nil && !model.loadFailed {
            return String(localized: "The Pal service on this Mac.")
        }
        #endif
        return model.footnote
    }
}

extension GatewayServiceModel {
    var restartingTitle: String {
        guard let progress else { return String(localized: "Restarting…") }
        return String(localized: "Restarting… waiting for Pal (\(progress.attempt) of \(progress.limit))")
    }

    var stateText: String {
        if isUnreachable { return String(localized: "Not responding") }
        guard let info else { return loadFailed ? String(localized: "Unavailable") : " " }
        return switch info.state {
        case .running: String(localized: "Running")
        case .stopped: String(localized: "Stopped")
        case .notInstalled: String(localized: "Not installed")
        case .restartNeeded: String(localized: "Restart needed")
        case .unsupported: String(localized: "Not supported here")
        case .unknown: String(localized: "Unknown")
        }
    }

    var tone: SettingsTone {
        if isUnreachable { return .critical }
        guard let info else { return loadFailed ? .critical : .quiet }
        return switch info.state {
        case .running: .good
        case .restartNeeded: .warning
        case .stopped: .critical
        case .notInstalled, .unsupported, .unknown: .quiet
        }
    }

    var noticeIsProblem: Bool {
        switch notice {
        case .didNotReturn?, .busy?, .unavailable?, .failure?: true
        default: false
        }
    }

    var footnote: String {
        if loadFailed { return String(localized: "Couldn't reach Pal. Pull to refresh.") }
        return info?.reason ?? String(localized: "The Pal service on the computer you're connected to.")
    }
}
