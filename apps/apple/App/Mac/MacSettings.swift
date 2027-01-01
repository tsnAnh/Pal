#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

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
    let hostPool: DeviceHostPool

    @Environment(MacShell.self) private var shell
    @Environment(ReportCenter.self) private var reports: ReportCenter?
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
                split.reportSheetHost(reports)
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
            MacSettingsSidebar(hub: hub, selection: shell.settingsPage, query: $query)
                .frame(width: MacSettingsMetrics.sidebarWidth)
            Divider()
            page
                .id(shell.settingsPage)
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
            let pages = SettingsDestination.macSidebar(query: text, availability: hub.availability)
            guard !pages.contains(shell.settingsPage), let first = pages.first else { return }
            shell.settingsPage = first
        }
        .onChange(of: hub.availability) { _, availability in
            if !shell.settingsPage.isAvailable(availability) { shell.settingsPage = .general }
        }
    }

    private var page: some View {
        SettingsDestinationView(
            destination: shell.settingsPage,
            context: SettingsContext(
                hub: hub, hostPool: hostPool, apps: shell.appsRequest,
                openApps: { request in
                    shell.appsRequest = request
                    shell.openSettings(.apps)
                },
                open: { shell.openSettings($0) }, back: {}
            )
        )
        .environment(\.settingsHostedInWindow, true)
    }
}

private struct MacSettingsModalLayers: View {
    @Environment(\.macSheetCenter) private var sheets
    @Environment(\.macWindowSize) private var windowSize

    var body: some View {
        ZStack {
            if let sheets { MacSheetLayer(center: sheets) }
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
            shell.followSettingsRequest(of: router)
            openWindow(id: MacSettingsWindow.sceneID)
        }
    }
}

struct MacSectionPage<Accessory: View, Content: View>: View {
    let title: String
    let identifier: String
    let back: (() -> Void)?
    @ViewBuilder let accessory: Accessory
    @ViewBuilder let content: Content

    init(
        title: String, identifier: String, back: (() -> Void)? = nil,
        @ViewBuilder accessory: () -> Accessory, @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.identifier = identifier
        self.back = back
        self.accessory = accessory()
        self.content = content()
    }

    init(destination: SettingsDestination, @ViewBuilder accessory: () -> Accessory, @ViewBuilder content: () -> Content) {
        self.init(title: destination.sidebarTitle, identifier: destination.rawValue, accessory: accessory, content: content)
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                if let back {
                    Button(action: back) { PalIcon("chevron.backward").font(.body.weight(.medium)) }
                        .glassButtonStyle()
                        .accessibilityLabel(Text("Back"))
                        .accessibilityIdentifier("macSettingsBack")
                }
                Text(title)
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
        .accessibilityIdentifier("macSettingsPage-\(identifier)")
    }
}

extension MacSectionPage where Accessory == EmptyView {
    init(destination: SettingsDestination, @ViewBuilder content: () -> Content) {
        self.init(destination: destination, accessory: { EmptyView() }, content: content)
    }

    init(title: String, identifier: String, @ViewBuilder content: () -> Content) {
        self.init(title: title, identifier: identifier, accessory: { EmptyView() }, content: content)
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
        MacSectionPage(destination: .updates) {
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
