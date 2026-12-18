#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

enum MacSettingsSection: String, CaseIterable, Identifiable {
    case general, computer, vault
    case publicAccess, server
    case providers, claude
    case shortcuts, usage, updates, diagnostics

    var id: Self { self }

    var title: String {
        switch self {
        case .general: String(localized: "General")
        case .computer: String(localized: "Computer")
        case .vault: String(localized: "Vault")
        case .publicAccess: String(localized: "Public access")
        case .server: String(localized: "Server")
        case .providers: String(localized: "Model providers")
        case .claude: String(localized: "Claude")
        case .shortcuts: String(localized: "Keyboard Shortcuts")
        case .usage: String(localized: "Usage & Billing")
        case .updates: String(localized: "Updates")
        case .diagnostics: DiagnosticsCopy.title
        }
    }

    var symbol: String {
        switch self {
        case .general: "gearshape"
        case .computer: "display"
        case .vault: "circle.square"
        case .publicAccess: "network"
        case .server: "server.rack"
        case .providers: "cpu"
        case .claude: "key"
        case .shortcuts: "keyboard"
        case .usage: "chart.bar"
        case .updates: "icloud.and.arrow.down"
        case .diagnostics: "stethoscope"
        }
    }
}

struct MacSettingsModal: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    @Binding var section: MacSettingsSection

    var body: some View {
        HStack(spacing: 0) {
            sidebar
            PalHairline(axis: .vertical)
            Group {
                switch section {
                case .general: MacGeneralSection(hub: hub, connection: connection)
                case .computer: MacComputerSection(hub: hub, connection: connection)
                case .vault: MacVaultSection(hub: hub)
                case .publicAccess: MacPublicAccessSection(hub: hub)
                case .server: MacServerSection(hub: hub)
                case .providers: MacModelProvidersSection(hub: hub)
                case .claude: MacClaudeLoginSection(hub: hub)
                case .shortcuts: MacShortcutSettingsSection()
                case .usage: MacUsageSection(hub: hub)
                case .updates: MacUpdatesSection()
                case .diagnostics: MacDiagnosticsSection()
                }
            }
            .id(section)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("settingsSheet")
    }

    private var sidebar: some View {
        VStack(spacing: 1) {
            ForEach(MacSettingsSection.allCases) { item in
                Button { section = item } label: {
                    HStack(spacing: 8) {
                        PalIcon(item.symbol)
                            .font(.system(size: 12))
                            .frame(width: 14)
                        Text(item.title).font(.system(size: 12))
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(PalTokens.textPrimary)
                    .padding(.leading, 8)
                    .frame(width: 160, height: 30)
                    .background(section == item ? PalTokens.selected : .clear, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(section == item ? .isSelected : [])
                .accessibilityIdentifier("macSettingsSection-\(item.rawValue)")
            }
            Spacer()
        }
        .padding(.top, MacMetrics.topBarHeight)
        .padding(.leading, 11)
        .frame(width: 181, alignment: .leading)
    }
}

struct MacSectionPage<Accessory: View, Content: View>: View {
    let section: MacSettingsSection
    @ViewBuilder let accessory: Accessory
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text(section.title)
                    .font(.system(size: 16, weight: .medium))
                    .foregroundStyle(PalTokens.textPrimary)
                    .frame(height: 22)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier("macSettingsTitle")
                Spacer()
                accessory
            }
            .frame(maxWidth: MacModalSizing.readableColumn)
            .padding(.leading, 37)
            .padding(.trailing, 51)
            .padding(.top, 29)
            .frame(maxWidth: .infinity)
            .frame(height: 57, alignment: .top)
            ScrollView {
                VStack(alignment: .leading, spacing: 26) { content }
                    .frame(maxWidth: MacModalSizing.readableColumn)
                    .padding(.leading, 29)
                    .padding(.trailing, 30)
                    .padding(.top, 20)
                    .padding(.bottom, 28)
                    .frame(maxWidth: .infinity)
            }
            .scrollIndicators(.never)
        }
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
