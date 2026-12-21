import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

private enum TileMetrics {
    static var isMac: Bool { SettingsPlatform.current == .mac }
    static var gap: CGFloat { isMac ? 12 : 10 }
    static var radius: CGFloat { isMac ? 14 : 18 }
    static var padding: CGFloat { isMac ? 12 : 14 }
    static var minHeight: CGFloat { isMac ? 100 : 112 }
    static var icon: CGFloat { isMac ? 28 : 32 }
    static var columns: Int { isMac ? 3 : 2 }
}

struct SettingsTilesGrid: View {
    let hub: SettingsHub
    let open: (SettingsDestination) -> Void

    var body: some View {
        LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: TileMetrics.gap), count: TileMetrics.columns),
            spacing: TileMetrics.gap
        ) {
            ForEach(SettingsDestination.tiles(platform: .current, availability: hub.availability)) { tile in
                SettingsTile(destination: tile, hub: hub, open: open)
            }
        }
        .padding(.horizontal, TileMetrics.isMac ? 0 : PalMetrics.screenMargin)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("settingsTiles")
    }
}

private struct SettingsTile: View {
    let destination: SettingsDestination
    let hub: SettingsHub
    let open: (SettingsDestination) -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.openURL) private var openURL

    private var summaries: SettingsSummaries { hub.summaries }

    private var fill: Color {
        TileMetrics.isMac ? PalTokens.elevated : Color(theme.palette.groupedCard)
    }

    var body: some View {
        ZStack(alignment: .topTrailing) {
            Button(action: tap) {
                VStack(alignment: .leading, spacing: 0) {
                    iconTile
                    Spacer(minLength: 14)
                    Text(destination.title)
                        .font(TileMetrics.isMac ? .callout.weight(.semibold) : .body.weight(.semibold))
                        .foregroundStyle(primary)
                        .lineLimit(1)
                    value
                        .frame(minHeight: 22, alignment: .leading)
                }
                .padding(TileMetrics.padding)
                .frame(maxWidth: .infinity, minHeight: TileMetrics.minHeight, alignment: .topLeading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier(destination.linkIdentifier)
            trailing
                .padding(TileMetrics.isMac ? 10 : 12)
        }
        .background(fill, in: RoundedRectangle(cornerRadius: TileMetrics.radius, style: .continuous))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(destination.tileIdentifier)
    }

    private var primary: Color { TileMetrics.isMac ? PalTokens.textPrimary : Color(theme.palette.textPrimary) }
    private var secondary: Color { TileMetrics.isMac ? PalTokens.textSecondary : Color(theme.palette.textSecondary) }
    private var tertiary: Color { TileMetrics.isMac ? PalTokens.textTertiary : Color(theme.palette.sectionCaption) }

    private var iconTile: some View {
        PalIcon(destination.symbol, ink: .secondary)
            .font(.ramp(iOS: .body, mac: .callout, weight: .light))
            .frame(width: TileMetrics.icon, height: TileMetrics.icon)
            .background(
                TileMetrics.isMac ? PalTokens.control : Color(theme.palette.separator).opacity(0.5),
                in: RoundedRectangle(cornerRadius: TileMetrics.icon * 0.28, style: .continuous)
            )
            .accessibilityHidden(true)
    }

    private func tap() {
        if destination == .notifications, !hub.notifications.isOn {
            setNotifications(true)
        } else {
            open(destination)
        }
    }

    private func setNotifications(_ enabled: Bool) {
        let openSettings = { if let url = SystemSettings.notificationSettingsURL { openURL(url) } }
        Task { await hub.notifications.set(enabled, hub: hub, openSettings: openSettings) }
    }

    @ViewBuilder
    private var trailing: some View {
        switch destination {
        case .apps:
            if case .loaded(let apps) = summaries.apps, apps.needsSignIn > 0 {
                Text("\(apps.needsSignIn)")
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 6)
                    .frame(minWidth: 18, minHeight: 18)
                    .background(Color.red, in: Capsule())
                    .accessibilityLabel(Text("\(apps.needsSignIn) need attention"))
                    .accessibilityIdentifier("settingsTileBadge-apps")
            }
        case .notifications:
            Toggle(destination.title, isOn: Binding(get: { hub.notifications.isOn }, set: setNotifications))
                .labelsHidden()
                .palSwitch()
                .controlSize(TileMetrics.isMac ? .small : .regular)
                .accessibilityIdentifier(destination.rowIdentifier)
        default:
            EmptyView()
        }
    }

    @ViewBuilder
    private var value: some View {
        switch destination {
        case .apps: appsValue
        case .usage: usageValue
        case .botModels: modelsValue
        case .botComputer: computerValue
        case .vault: vaultValue
        case .notifications: notificationsValue
        default: EmptyView()
        }
    }

    private var skeleton: some View {
        Capsule().fill(tertiary.opacity(0.35)).frame(width: 64, height: 10).accessibilityHidden(true)
    }

    private func line(_ text: String, muted: Bool = false, color: Color? = nil) -> some View {
        Text(text)
            .font(.footnote)
            .foregroundStyle(color ?? (muted ? tertiary : secondary))
            .lineLimit(1)
            .truncationMode(.tail)
    }

    private var unavailable: some View { line(String(localized: "Unavailable"), muted: true) }

    @ViewBuilder
    private var appsValue: some View {
        switch summaries.apps {
        case .loading: skeleton
        case .failed: unavailable
        case .loaded(let apps):
            if apps.onDesk == 0 {
                line(String(localized: "None connected"), muted: true)
            } else {
                HStack(spacing: 6) {
                    HStack(spacing: -4) {
                        ForEach(apps.logos) { app in ConnectorLogoTile(app: app, size: 18, radius: 5) }
                    }
                    line(String(localized: "\(apps.onDesk) connected"))
                }
            }
        }
    }

    @ViewBuilder
    private var usageValue: some View {
        switch hub.usageState {
        case .loading: skeleton
        case .failed: unavailable
        case .loaded(let overview):
            if let usage = UsageTileSummary(overview) {
                HStack(spacing: 6) {
                    line(usage.text, color: usage.level == .critical ? Color(theme.palette.destructive) : nil)
                    UsageMeterBar(fraction: usage.fraction, level: usage.level, track: tertiary.opacity(0.3))
                }
            } else {
                line(String(localized: "No accounts yet"), muted: true)
            }
        }
    }

    @ViewBuilder
    private var modelsValue: some View {
        switch summaries.models.phase {
        case .loading: skeleton
        case .failed: unavailable
        case .ready:
            if let text = summaries.primaryModelText {
                line(text)
            } else {
                line(String(localized: "No bots yet"), muted: true)
            }
        }
    }

    @ViewBuilder
    private var computerValue: some View {
        switch summaries.computer.state {
        case .loading: skeleton
        case .failed: unavailable
        case .loaded(let computer):
            switch computer.disk {
            case .normal: diskLine(String(localized: "Disk normal"), .green)
            case .low: diskLine(String(localized: "Disk low"), .orange)
            case .critical: diskLine(String(localized: "Disk almost full"), .red)
            case .unknown: unavailable
            }
        }
    }

    private func diskLine(_ text: String, _ color: Color) -> some View {
        HStack(spacing: 6) {
            Circle().fill(color).frame(width: 7, height: 7).accessibilityHidden(true)
            line(text)
        }
    }

    @ViewBuilder
    private var vaultValue: some View {
        switch summaries.vault.state {
        case .loading: skeleton
        case .failed: unavailable
        case .loaded(let entries):
            let vault = VaultTileSummary(entries: entries)
            line(vault.text, muted: vault.logins + vault.cards == 0)
        }
    }

    @ViewBuilder
    private var notificationsValue: some View {
        if !hub.notifications.isOn {
            line(String(localized: "Off"), muted: true)
        } else if summaries.botNotifications.isLoaded {
            let summary = summaries.notificationsSummary
            line(summary.text, muted: summary.total == 0)
        } else {
            skeleton
        }
    }
}

private struct UsageMeterBar: View {
    let fraction: Double
    let level: UsageMeterLevel
    let track: Color

    private var fill: Color {
        switch level {
        case .neutral: .secondary
        case .warning: .orange
        case .critical: .red
        }
    }

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .leading) {
                Capsule().fill(track)
                Capsule().fill(fill).frame(width: proxy.size.width * max(0, min(1, fraction)))
            }
        }
        .frame(height: 6)
        .frame(minWidth: 30)
        .accessibilityHidden(true)
    }
}
