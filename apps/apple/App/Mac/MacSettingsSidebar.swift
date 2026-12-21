#if os(macOS)
import PalDesign
import SwiftUI

struct MacSettingsSidebar: View {
    let hub: SettingsHub
    let selection: SettingsDestination
    @Binding var query: String

    @Environment(MacShell.self) private var shell

    private var pages: [SettingsDestination] { SettingsDestination.macSidebar(query: query, availability: hub.availability) }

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
                ForEach(pages) { item in
                    row(item)
                }
                if pages.isEmpty {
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

    private func badge(for item: SettingsDestination) -> Int {
        switch item {
        case .apps:
            if case .loaded(let apps) = hub.summaries.apps { apps.needsSignIn } else { 0 }
        case .hostUpdate:
            hub.summaries.hostUpdate?.status == .updateAvailable ? 1 : 0
        default:
            0
        }
    }

    private func row(_ item: SettingsDestination) -> some View {
        let isSelected = selection == item
        let count = badge(for: item)
        return Button { shell.openSettings(SettingsDestination.macTarget(page: item, query: query, availability: hub.availability)) } label: {
            HStack(spacing: 8) {
                PalIcon(item.symbol, ink: isSelected ? .primary : .secondary)
                    .font(.callout)
                    .frame(width: MacSettingsMetrics.iconTile, height: MacSettingsMetrics.iconTile)
                    .background(PalTokens.control, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                Text(item.sidebarTitle)
                    .font(.body.weight(isSelected ? .semibold : .regular))
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                Spacer(minLength: 0)
                if count > 0 {
                    Text("\(count)")
                        .font(.caption2.weight(.bold))
                        .foregroundStyle(.white)
                        .padding(.horizontal, 6)
                        .frame(minWidth: 18, minHeight: 18)
                        .background(Color.red, in: Capsule())
                        .accessibilityIdentifier("macSettingsBadge-\(item.rawValue)")
                }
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
#endif
