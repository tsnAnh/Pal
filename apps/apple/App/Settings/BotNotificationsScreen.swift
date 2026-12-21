import Observation
import PalBotProfile
import PalDesign
import PalProtocol
import PalSettings
import SwiftUI

@MainActor
@Observable
final class BotNotificationsModel {
    private(set) var flags: [String: Bool] = [:]
    private(set) var isLoaded = false
    var failure: String?

    private let surfaces: SurfaceCache
    private static let surfaceKey = SurfaceKey.screen("bot-notifications")

    init(surfaces: SurfaceCache) {
        self.surfaces = surfaces
    }

    func load(bots: [BotRow], api: SettingsAPI) async {
        if !isLoaded, let cached = await surfaces.value([String: Bool].self, Self.surfaceKey), !isLoaded {
            flags = cached
            isLoaded = true
        }
        var loaded: [String: Bool] = [:]
        await withTaskGroup(of: (String, Bool?).self) { group in
            for bot in bots {
                group.addTask { (bot.name, try? await api.notificationsEnabled(bot: bot.name)) }
            }
            for await (name, flag) in group { loaded[name] = flag }
        }
        flags = loaded.compactMapValues { $0 }
        isLoaded = true
        surfaces.persist(flags, Self.surfaceKey)
    }

    func set(_ enabled: Bool, bot: BotRow, api: SettingsAPI) async {
        let previous = flags[bot.name]
        flags[bot.name] = enabled
        do {
            try await api.setNotifications(enabled, bot: bot.name)
            surfaces.persist(flags, Self.surfaceKey)
        } catch {
            flags[bot.name] = previous
            failure = SettingsFailure(error).message
        }
    }
}

struct BotNotificationsScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: BotNotificationsModel

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { BotNotificationsModel(surfaces: hub.connection.surfaces) }
    }

    private var summary: NotificationsTileSummary {
        NotificationsTileSummary(botNames: hub.roster.bots.map(\.name), flags: model.flags)
    }

    var body: some View {
        SettingsPage(title: "Notifications by Bot", identifier: "botNotificationsScreen", back: back) {
            if !model.isLoaded {
                SettingsCard(identifier: "botNotificationsLoading") {
                    LoadingRow(title: "Bots", identifier: "botNotificationsLoadingRow")
                }
            } else if hub.roster.bots.isEmpty {
                SettingsCard(identifier: "botNotificationsEmpty") {
                    SettingsPlaceholderRow("No Bots yet", identifier: "botNotificationsEmptyRow")
                }
            } else {
                summaryCard
                BotNotificationTiles(bots: hub.roster.bots, flags: model.flags) { bot, enabled in
                    Task { await model.set(enabled, bot: bot, api: hub.api) }
                }
            }
        }
        .task { await model.load(bots: hub.roster.bots, api: hub.api) }
        .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
            MacDialogContent(String(localized: "Notifications"), message: model.failure ?? "", actions: [MacDialogAction("OK", role: .cancel)])
        }
    }

    private var summaryCard: some View {
        SettingsCard(identifier: "botNotificationsCard") {
            SettingsTileRow(
                title: String(localized: "\(summary.enabled) of \(summary.total) Bots can notify you"),
                symbol: "bell",
                subtitle: SettingsDestination.botNotifications.subtitle,
                identifier: "botNotificationsSummary"
            )
        }
    }
}

private struct BotNotificationTiles: View {
    let bots: [BotRow]
    let flags: [String: Bool]
    let set: (BotRow, Bool) -> Void

    private var columns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: 10), count: SettingsHeroMetrics.isMac ? 4 : 3)
    }

    var body: some View {
        LazyVGrid(columns: columns, spacing: 10) {
            ForEach(bots) { bot in
                BotNotificationTile(bot: bot, isOn: flags[bot.name] ?? true) { set(bot, !(flags[bot.name] ?? true)) }
            }
        }
        .settingsPageMargin()
        .accessibilityIdentifier("botNotificationsTiles")
    }
}

private struct BotNotificationTile: View {
    let bot: BotRow
    let isOn: Bool
    let toggle: () -> Void

    @Environment(\.hermesTheme) private var theme

    private var fill: Color { SettingsHeroMetrics.isMac ? PalTokens.elevated : Color(theme.palette.groupedCard) }
    private var radius: CGFloat { SettingsHeroMetrics.isMac ? 12 : 16 }

    var body: some View {
        Button(action: toggle) {
            VStack(spacing: 9) {
                BotAvatarView(spec: bot.spec, size: 40, animated: false)
                    .opacity(isOn ? 1 : 0.4)
                    .saturation(isOn ? 1 : 0)
                Text(bot.displayName)
                    .font(.ramp(iOS: .footnote, mac: .subheadline))
                    .foregroundStyle(isOn ? PalTokens.textPrimary : PalTokens.textTertiary)
                    .lineLimit(2)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity)
            }
            .padding(.horizontal, 8)
            .padding(.top, 14)
            .padding(.bottom, 12)
            .frame(maxWidth: .infinity, minHeight: 106, alignment: .top)
            .background(fill, in: RoundedRectangle(cornerRadius: radius, style: .continuous))
            .overlay(alignment: .topTrailing) { if !isOn { mutedBadge } }
            .contentShape(RoundedRectangle(cornerRadius: radius, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(bot.displayName))
        .accessibilityValue(Text(isOn ? "On" : "Off"))
        .accessibilityAddTraits(.isButton)
        .accessibilityIdentifier("botNotifications-\(bot.name)")
    }

    private var mutedBadge: some View {
        PalIcon("bell.slash.fill", ink: .destructive)
            .font(.system(size: 11, weight: .semibold))
            .frame(width: 22, height: 22)
            .background(Color(theme.palette.destructive).opacity(0.16), in: Circle())
            .padding(8)
            .accessibilityHidden(true)
    }
}
