import SwiftUI

struct SettingsContext {
    let hub: SettingsHub
    let hostPool: DeviceHostPool
    var apps = AppsRequest()
    let open: (SettingsDestination) -> Void
    let back: () -> Void

    var connection: ConnectionModel { hub.connection }
}

struct SettingsDestinationView: View {
    let destination: SettingsDestination
    let context: SettingsContext

    private var hub: SettingsHub { context.hub }
    private var connection: ConnectionModel { context.connection }
    private var back: () -> Void { context.back }

    var body: some View {
        #if os(macOS)
        if destination.macPage != destination {
            SettingsDestinationView(destination: destination.macPage, context: context)
        } else {
            content
        }
        #else
        content
        #endif
    }

    @ViewBuilder
    private var content: some View {
        switch destination {
        case .general:
            #if os(macOS)
            MacGeneralSection(hub: hub, connection: connection, open: context.open)
            #else
            EmptyView()
            #endif
        case .account:
            #if os(macOS)
            MacAccountSection(hub: hub, connection: connection)
            #else
            AccountScreen(hub: hub, connection: connection, open: context.open, back: back)
            #endif
        case .changePassword: ChangePasswordScreen(hub: hub, connection: connection, back: back)
        case .apps: SettingsAppsHost(request: context.apps)
        case .usage:
            #if os(macOS)
            MacUsageSection(hub: hub)
            #else
            UsageScreen(hub: hub, back: back)
            #endif
        case .botModels: BotModelsScreen(hub: hub, back: back)
        case .modelProviders:
            #if os(macOS)
            MacModelProvidersSection(hub: hub)
            #else
            ModelProvidersScreen(hub: hub, back: back)
            #endif
        case .speechMemory: SpeechMemoryScreen(hub: hub, back: back)
        case .importMemory: ImportMemoryScreen(hub: hub, back: back)
        case .timeZone: TimeZoneScreen(hub: hub, back: back)
        case .codemode: CodemodeScreen(hub: hub, back: back)
        case .botComputer:
            #if os(macOS)
            MacComputerSection(hub: hub, connection: connection)
            #else
            BotComputerScreen(hub: hub, back: back)
            #endif
        case .vault:
            #if os(macOS)
            MacVaultSection(hub: hub)
            #else
            VaultScreen(hub: hub, back: back)
            #endif
        case .hostUpdate: HostUpdateScreen(hub: hub, back: back)
        case .hermesService:
            #if os(macOS)
            MacServerSection(hub: hub)
            #else
            PalServiceScreen(hub: hub, back: back)
            #endif
        case .publicAccess:
            #if os(macOS)
            MacPublicAccessSection(hub: hub)
            #else
            PublicAccessScreen(hub: hub, back: back)
            #endif
        case .hostKit: HostKitScreen(hub: hub, back: back)
        case .claudeLogin:
            #if os(macOS)
            MacClaudeLoginSection(hub: hub)
            #else
            ClaudeLoginScreen(hub: hub, back: back)
            #endif
        case .githubToken: GitHubTokenScreen(hub: hub, back: back)
        case .devices: DevicesScreen(hub: hub, connection: connection, back: back)
        case .notifications, .botNotifications: BotNotificationsScreen(hub: hub, back: back)
        case .appearance: AppearanceScreen(back: back)
        case .shortcuts:
            #if os(macOS)
            MacShortcutSettingsSection()
            #else
            EmptyView()
            #endif
        case .updates:
            #if os(macOS)
            MacUpdatesSection()
            #else
            EmptyView()
            #endif
        case .feedback: FeedbackScreen(connection: connection, back: back)
        case .diagnostics:
            #if os(macOS)
            MacDiagnosticsSection()
            #else
            DiagnosticsScreen(back: back)
            #endif
        case .dataSharing: DataSharingScreen(hub: hub, back: back)
        }
    }
}
