import PalClient
import PalConnect
import PalDesign
import PalProtocol
import SwiftUI

extension ConnectionModel {
    var supportsConnectorAccess: Bool {
        RuntimeDescription.supports(ConnectorAccessWire.capability, advertised: negotiatedRuntime)
    }
}

enum ConnectorAccessCopy {
    static var note: String {
        String(localized: "Turn on to let a bot use every app without asking. When off, the bot asks before using a new app.", table: "PermissionAccess")
    }
    static var unreadable: String {
        String(localized: "Pal couldn’t read the app permissions, so bots can’t use any app right now.", table: "PermissionAccess")
    }
    static var saveFailed: String { String(localized: "Couldn't change that setting. Try again.", table: "PermissionAccess") }
}

extension AppsRequest {
    static func page(ofBot bot: String) -> AppsRequest {
        AppsRequest(profile: bot == "default" ? nil : bot)
    }
}

struct ConnectorBotLabel: View {
    let name: String
    var subtitle: String?
    let spec: BotAvatarSpec?

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(spacing: SettingsRowMetrics.spacing) {
            avatar.accessibilityHidden(true)
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text(verbatim: name)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .fixedSize(horizontal: false, vertical: true)
                if let subtitle {
                    Text(verbatim: subtitle)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private var avatar: some View {
        if let spec {
            BotAvatarView(spec: spec, size: SettingsRowMetrics.tile, animated: false)
        } else {
            InitialAvatar(initial: String(name.prefix(1)).uppercased(), diameter: SettingsRowMetrics.tile)
        }
    }
}

struct AppAccessScreen: View {
    let hub: SettingsHub
    let openApps: (AppsRequest) -> Void
    let back: () -> Void

    @LazyState private var model: ConnectorAccessModel

    init(hub: SettingsHub, openApps: @escaping (AppsRequest) -> Void, back: @escaping () -> Void) {
        self.hub = hub
        self.openApps = openApps
        self.back = back
        _model = LazyState {
            ConnectorAccessModel(
                service: ConnectorAccessService(rpc: ConnectionRPC(model: hub.connection)), surfaces: hub.connection.surfaces
            )
        }
    }

    var body: some View {
        SettingsPage(title: SettingsDestination.appAccess.title, identifier: "appAccessScreen", back: back) {
            switch model.phase {
            case .loading: loading
            case .failed:
                FailureCard(
                    message: String(localized: "Couldn't load your bots.", table: "PermissionAccess"), identifier: "appAccessFailed",
                    retryTitle: String(localized: "Try Again", table: "PermissionAccess")
                ) {
                    Task { await model.load() }
                }
            case .loaded: loaded
            }
        }
        .task { await model.load() }
    }

    private var loading: some View {
        SettingsCard(identifier: "appAccessLoading") {
            HStack(spacing: SettingsRowMetrics.spacing) {
                ProgressView().controlSize(.small)
                Text("Loading your bots", tableName: "PermissionAccess")
                    .hermesText(.rowTitle)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, SettingsSurface.rowInset)
            .frame(minHeight: SettingsSurface.rowMinHeight)
        }
    }

    @ViewBuilder
    private var loaded: some View {
        if !model.readable {
            SettingsNoticeLine(notice: .failure(ConnectorAccessCopy.unreadable), identifier: "appAccessUnreadable")
        }
        SettingsFootnote(ConnectorAccessCopy.note, identifier: "appAccessNote")
        SettingsRowGroup(identifier: "appAccessBots") {
            ForEach(model.bots) { row($0) }
        }
        if model.saveFailed {
            SettingsNoticeLine(notice: .failure(ConnectorAccessCopy.saveFailed), identifier: "appAccessSaveFailed")
        }
    }

    private func row(_ bot: ConnectorAccessBot) -> some View {
        HStack(spacing: SettingsRowMetrics.spacing) {
            Button { openApps(.page(ofBot: bot.bot)) } label: {
                ConnectorBotLabel(name: bot.name, subtitle: bot.summary, spec: hub.roster.bot(named: bot.bot)?.spec)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("appAccessBot-\(bot.bot)")
            Toggle(bot.name, isOn: Binding(
                get: { bot.allApps },
                set: { on in Task { await model.setAllApps(on, bot: bot.bot) } }
            ))
            .labelsHidden()
            .toggleStyle(.switch)
            .disabled(model.saving.contains(bot.bot))
            .accessibilityIdentifier("appAccessAll-\(bot.bot)")
            Button { openApps(.page(ofBot: bot.bot)) } label: {
                PalIcon("chevron.right", ink: .tertiary)
                    .font(.footnote.weight(.semibold))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHidden(true)
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, 8)
        .frame(minHeight: SettingsSurface.rowMinHeight)
    }
}
