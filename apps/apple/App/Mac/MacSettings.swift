#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

enum MacSettingsSection: String, CaseIterable, Identifiable {
    case general, account, providers, claude, usage
    case computer, vault, server, publicAccess
    case shortcuts, updates, diagnostics

    var id: Self { self }

    var title: String {
        switch self {
        case .general: String(localized: "General")
        case .account: String(localized: "Account")
        case .providers: String(localized: "Providers")
        case .claude: String(localized: "Claude")
        case .usage: String(localized: "Usage")
        case .computer: String(localized: "Computer")
        case .vault: String(localized: "Vault")
        case .server: String(localized: "Server")
        case .publicAccess: String(localized: "Public access")
        case .shortcuts: String(localized: "Shortcuts")
        case .updates: String(localized: "Updates")
        case .diagnostics: DiagnosticsCopy.title
        }
    }

    var symbol: String {
        switch self {
        case .general: "gearshape"
        case .account: "person"
        case .providers: "cube"
        case .claude: "key"
        case .usage: "chart.bar"
        case .computer: "desktopcomputer"
        case .vault: "lock"
        case .server: "server.rack"
        case .publicAccess: "globe"
        case .shortcuts: "keyboard"
        case .updates: "arrow.down.circle"
        case .diagnostics: "stethoscope"
        }
    }

    private var keywords: [String] {
        switch self {
        case .general: [String(localized: "Theme"), String(localized: "Language"), String(localized: "Notifications"), String(localized: "Time Zone")]
        case .account: [String(localized: "Password"), String(localized: "Sign Out"), String(localized: "Photo")]
        case .providers: [String(localized: "Model"), String(localized: "API key")]
        case .usage: [String(localized: "Billing"), String(localized: "Limits")]
        case .shortcuts: [String(localized: "Keyboard")]
        default: []
        }
    }

    func matches(_ query: String) -> Bool {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return needle.isEmpty || ([title] + keywords).contains { $0.localizedStandardContains(needle) }
    }
}

extension MacSettingsSection {
    static let sections: [SettingsRoute: MacSettingsSection] = [
        .account: .account, .changePassword: .account, .appearance: .general, .modelProviders: .providers, .claudeLogin: .claude,
        .usage: .usage, .botComputer: .computer, .devices: .computer, .vault: .vault, .hermesService: .server, .hostUpdate: .server,
        .publicAccess: .publicAccess, .diagnostics: .diagnostics,
    ]
}

enum MacSettingsMetrics {
    static let windowWidth: CGFloat = 760
    static let windowHeight: CGFloat = 620
    static let minimumHeight: CGFloat = 480
    static let sidebarWidth: CGFloat = 210
    static let rowHeight: CGFloat = 34
    static let iconTile: CGFloat = 22
    static let headerHeight: CGFloat = 52
    static let pageInset: CGFloat = 24
    static let groupSpacing: CGFloat = 20
}

struct MacSettingsWindow: View {
    static let sceneID = "settings"

    let hub: SettingsHub
    let connection: ConnectionModel

    @Environment(MacShell.self) private var shell
    @Environment(\.dismiss) private var dismiss
    @State private var query = ""

    private var hasAccount: Bool {
        switch connection.phase {
        case .connected, .connecting: true
        default: false
        }
    }

    var body: some View {
        Group {
            if hasAccount {
                split
            } else {
                ContentUnavailableView {
                    Label("Sign in to Pal", palIcon: "person.crop.circle")
                } description: {
                    Text("Settings appear here once you sign in.")
                }
                .accessibilityIdentifier("settingsSignedOut")
            }
        }
        .frame(width: MacSettingsMetrics.windowWidth)
        .frame(minHeight: MacSettingsMetrics.minimumHeight, maxHeight: .infinity)
        .background(PalTokens.content)
        .environment(\.escapeHostLayer, .panel)
        .palEscape(.panel) { dismiss() }
        .overlay { MacSettingsModalLayers() }
        .macModalEnvironment()
        .task(id: hasAccount) {
            if hasAccount { await hub.refresh() }
        }
        .onChange(of: hasAccount) { _, signedIn in
            if !signedIn { dismiss() }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("settingsSheet")
    }

    private var split: some View {
        HStack(spacing: 0) {
            MacSettingsSidebar(selection: Bindable(shell).settingsSection, query: $query)
                .frame(width: MacSettingsMetrics.sidebarWidth)
            Divider()
            page
                .id(shell.settingsSection)
                .frame(maxWidth: .infinity)
        }
        .toolbar(removing: .title)
        .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
        .macAlert(isPresented: Binding(get: { hub.message != nil }, set: { if !$0 { hub.message = nil } })) {
            MacDialogContent(String(localized: "Settings"), message: hub.message ?? "", actions: [
                MacDialogAction("OK", role: .cancel)
            ])
        }
        .onChange(of: query) { _, text in
            guard !shell.settingsSection.matches(text), let first = MacSettingsSection.allCases.first(where: { $0.matches(text) }) else { return }
            shell.settingsSection = first
        }
    }

    @ViewBuilder
    private var page: some View {
        switch shell.settingsSection {
        case .general: MacGeneralSection(hub: hub, connection: connection)
        case .account: MacAccountSection(hub: hub, connection: connection)
        case .providers: MacModelProvidersSection(hub: hub)
        case .claude: MacClaudeLoginSection(hub: hub)
        case .usage: MacUsageSection(hub: hub)
        case .computer: MacComputerSection(hub: hub, connection: connection)
        case .vault: MacVaultSection(hub: hub)
        case .server: MacServerSection(hub: hub)
        case .publicAccess: MacPublicAccessSection(hub: hub)
        case .shortcuts: MacShortcutSettingsSection()
        case .updates: MacUpdatesSection()
        case .diagnostics: MacDiagnosticsSection()
        }
    }
}

private struct MacSettingsModalLayers: View {
    @Environment(\.macSheetCenter) private var sheets
    @Environment(\.macDialogCenter) private var dialogs
    @Environment(\.macWindowSize) private var windowSize

    var body: some View {
        ZStack {
            if let sheets { MacSheetLayer(center: sheets) }
            if let dialogs { MacDialogLayer(center: dialogs, window: windowSize?.size ?? .zero) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .onGeometryChange(for: CGSize.self, of: \.size) { windowSize?.update($0) }
    }
}

struct MacSettingsOpener: ViewModifier {
    let router: AppRouter
    let shell: MacShell

    @Environment(\.openWindow) private var openWindow

    func body(content: Content) -> some View {
        content.onChange(of: router.settingsWindowRequests) {
            if let route = router.settingsRoute, let section = MacSettingsSection.sections[route] { shell.settingsSection = section }
            openWindow(id: MacSettingsWindow.sceneID)
        }
    }
}

private struct MacSettingsSidebar: View {
    @Binding var selection: MacSettingsSection
    @Binding var query: String

    var body: some View {
        VStack(spacing: 0) {
            searchField
                .padding(.horizontal, 10)
                .padding(.top, MacMetrics.topBarHeight)
                .padding(.bottom, 8)
            list
        }
        .frame(maxHeight: .infinity, alignment: .top)
        .background { PalTokens.sidebar.ignoresSafeArea() }
        .ignoresSafeArea(.container, edges: .top)
    }

    private var searchField: some View {
        HStack(spacing: 6) {
            PalIcon("magnifyingglass", ink: .secondary).font(.subheadline)
            PalTextField("Search", text: $query)
                .font(.body)
                .foregroundStyle(PalTokens.textPrimary)
                .accessibilityIdentifier("macSettingsSearchField")
        }
        .padding(.horizontal, 8)
        .frame(minHeight: 28)
        .background(PalTokens.control, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
    }

    private var list: some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                ForEach(MacSettingsSection.allCases.filter { $0.matches(query) }) { item in
                    row(item)
                }
                if !MacSettingsSection.allCases.contains(where: { $0.matches(query) }) {
                    Text("No settings match")
                        .font(.subheadline)
                        .foregroundStyle(PalTokens.textSecondary)
                        .padding(.top, 12)
                        .accessibilityIdentifier("macSettingsNoMatch")
                }
            }
            .padding(.horizontal, 8)
            .padding(.bottom, 12)
        }
        .scrollIndicators(.never)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("macSettingsSidebar")
    }

    private func row(_ item: MacSettingsSection) -> some View {
        let isSelected = selection == item
        return Button { selection = item } label: {
            HStack(spacing: 8) {
                PalIcon(item.symbol, ink: isSelected ? .primary : .secondary)
                    .font(.callout)
                    .frame(width: MacSettingsMetrics.iconTile, height: MacSettingsMetrics.iconTile)
                    .background(PalTokens.control, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                Text(item.title)
                    .font(.body.weight(isSelected ? .semibold : .regular))
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 8)
            .frame(minHeight: MacSettingsMetrics.rowHeight)
            .background(isSelected ? PalTokens.selected : .clear, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("macSettingsSection-\(item.rawValue)")
    }
}

struct MacSectionPage<Accessory: View, Content: View>: View {
    let section: MacSettingsSection
    @ViewBuilder let accessory: Accessory
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Text(section.title)
                    .font(.ramp(iOS: .headline, mac: .title3, weight: .semibold))
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier("macSettingsTitle")
                Spacer(minLength: 0)
                accessory
            }
            .padding(.horizontal, MacSettingsMetrics.pageInset)
            .frame(maxWidth: MacModalSizing.readableColumn)
            .frame(maxWidth: .infinity)
            .frame(height: MacSettingsMetrics.headerHeight)
            ScrollView {
                VStack(alignment: .leading, spacing: MacSettingsMetrics.groupSpacing) { content }
                    .padding(.horizontal, MacSettingsMetrics.pageInset)
                    .padding(.top, 4)
                    .padding(.bottom, MacSettingsMetrics.pageInset)
                    .frame(maxWidth: MacModalSizing.readableColumn)
                    .frame(maxWidth: .infinity)
            }
            .scrollIndicators(.automatic)
        }
        .ignoresSafeArea(.container, edges: .top)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("macSettingsPage-\(section.rawValue)")
    }
}

extension MacSectionPage where Accessory == EmptyView {
    init(section: MacSettingsSection, @ViewBuilder content: () -> Content) {
        self.init(section: section, accessory: { EmptyView() }, content: content)
    }
}

struct MacGroup<Content: View>: View {
    var title: LocalizedStringKey?
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let title { MacCaption(title) }
            content
        }
    }
}

struct MacUpdatesSection: View {
    var body: some View {
        MacSectionPage(section: .updates) {
            MacGroup(title: "Pal Updates") {
                MacCard(identifier: "updatesCard") {
                    MacRow(
                        title: String(localized: "Version \(AppVersion.display)"),
                        subtitle: String(localized: "Automatic updates for the Mac app are not available yet."),
                        identifier: "updatesVersionRow"
                    ) {
                        Button("Check for Updates") {}
                            .glassButtonStyle()
                            .disabled(true)
                            .accessibilityIdentifier("updatesCheckButton")
                    }
                }
            }
        }
    }
}
#endif
