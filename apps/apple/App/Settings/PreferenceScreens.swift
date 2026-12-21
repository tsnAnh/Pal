import PalDesign
import PalProtocol
import PalSettings
import Observation
import SwiftUI

struct AppearanceScreen: View {
    let back: () -> Void

    @Environment(AppearanceStore.self) private var appearance
    @Environment(\.openURL) private var openURL
    @AppStorage(SettingsDefaults.hapticsKey) private var hapticsEnabled = true

    private static let top: [AppearanceMode] = [.followSystem, .light, .dark]
    private static let bottom: [AppearanceMode] = [.black]

    private static func icon(for mode: AppearanceMode) -> AppearanceTileIcon {
        switch mode {
        case .followSystem: .followSystem
        case .light: .light
        case .dark: .dark
        case .black: .black
        }
    }

    var body: some View {
        SettingsPage(title: "Appearance", identifier: "appearanceScreen", surface: .canvas, back: back) {
            VStack(spacing: PalMetrics.appearanceRowSpacing) {
                row(Self.top)
                row(Self.bottom)
            }
            .padding(.horizontal, PalMetrics.screenMargin)
            GroupedCard(accessibilityIdentifier: "appearanceLanguageCard") {
                SettingsRow.navigate(
                    String(localized: "Language"), value: LanguageName.current, accessibilityIdentifier: "settingsLanguageRow"
                ) {
                    if let url = SystemSettings.notificationSettingsURL { openURL(url) }
                }
            }
            if Haptics.isSupported {
                GroupedCard(accessibilityIdentifier: "hapticsCard") {
                    SettingsRow.toggle(
                        String(localized: "Haptics"), subtitle: String(localized: "Feel a tap when you change a setting."),
                        isOn: Binding(
                            get: { hapticsEnabled },
                            set: { value in
                                hapticsEnabled = value
                                SettingsHaptics.selection()
                            }
                        ),
                        accessibilityIdentifier: "hapticsToggle"
                    )
                }
            }
        }
    }

    private func row(_ modes: [AppearanceMode]) -> some View {
        HStack(alignment: .top, spacing: PalMetrics.appearanceTileSpacing) {
            ForEach(modes) { mode in
                AppearanceTile(
                    title: mode.title, icon: Self.icon(for: mode), isSelected: appearance.mode == mode,
                    accessibilityIdentifier: "appearanceMode-\(mode.rawValue)"
                ) {
                    guard appearance.mode != mode else { return }
                    SettingsHaptics.selection()
                    appearance.mode = mode
                }
            }
        }
    }
}

@MainActor
@Observable
final class DataSharingModel {
    private(set) var state: Loadable<SettingsWire.SharedMetrics> = .loading
    var failure: String?

    private let surfaces: SurfaceCache
    private static let surfaceKey = SurfaceKey.screen("data-sharing")

    init(surfaces: SurfaceCache) {
        self.surfaces = surfaces
    }

    func load(api: SettingsAPI) async {
        if state.value == nil, let cached = await surfaces.value(SettingsWire.SharedMetrics.self, Self.surfaceKey), state.value == nil {
            state = .loaded(cached)
        }
        do {
            adopt(try await api.sharedMetrics())
        } catch is CancellationError {
            return
        } catch {
            if state.value == nil { state = .failed(SettingsFailure(error).message) }
        }
    }

    private func adopt(_ metrics: SettingsWire.SharedMetrics) {
        state = .loaded(metrics)
        surfaces.persist(metrics, Self.surfaceKey)
    }

    func set(enabled: Bool, send: Bool, api: SettingsAPI) async {
        do {
            adopt(try await api.setSharedMetrics(enabled: enabled, send: send))
        } catch {
            failure = SettingsFailure(error).message
            await load(api: api)
        }
    }
}

struct DataSharingScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: DataSharingModel

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { DataSharingModel(surfaces: hub.connection.surfaces) }
    }

    var body: some View {
        SettingsPage(title: "Data sharing", identifier: "dataSharingScreen", back: back) {
            switch model.state {
            case .loading:
                GroupedCard(accessibilityIdentifier: "dataSharingLoading") {
                    LoadingRow(title: "Data sharing", identifier: "dataSharingLoadingRow")
                }
            case .failed(let message):
                FailureCard(message: message, identifier: "dataSharingFailure") { Task { await model.load(api: hub.api) } }
            case .loaded(let metrics):
                VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                    GroupedCard(accessibilityIdentifier: "dataSharingCard") {
                        SettingsRow.toggle(
                            "Share usage data", subtitle: "Help improve Pal with anonymous usage information.",
                            isOn: Binding(
                                get: { metrics.enabled },
                                set: { value in Task { await model.set(enabled: value, send: metrics.send, api: hub.api) } }
                            ),
                            accessibilityIdentifier: "dataSharingEnabledToggle"
                        )
                        SettingsRow.toggle(
                            "Send reports automatically", subtitle: "Upload the shared usage data to Pal.",
                            isOn: Binding(
                                get: { metrics.enabled && metrics.send },
                                set: { value in Task { await model.set(enabled: metrics.enabled, send: value, api: hub.api) } }
                            ),
                            accessibilityIdentifier: "dataSharingSendToggle"
                        )
                        .disabled(!metrics.enabled)
                        .opacity(metrics.enabled ? 1 : 0.5)
                    }
                    CardFootnote("Your conversations are never part of this data.", accessibilityIdentifier: "dataSharingFootnote")
                }
            }
        }
        .task { await model.load(api: hub.api) }
        .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
            MacDialogContent(String(localized: "Data sharing"), message: model.failure ?? "", actions: [MacDialogAction("OK", role: .cancel)])
        }
    }
}

struct TimeZoneScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @State private var query = ""
    @Environment(\.hermesTheme) private var theme

    private static let identifiers = TimeZone.knownTimeZoneIdentifiers.sorted()

    private var matches: [String] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return Self.identifiers }
        return Self.identifiers.filter { TimeZoneNames.display($0).localizedStandardContains(needle) }
    }

    var body: some View {
        SheetChrome(
            title: "Time Zone", leading: .back, accessibilityIdentifier: "timeZoneScreen", onLeading: back
        ) {
            VStack(spacing: 12) {
                GroupedCard(accessibilityIdentifier: "timeZoneAutoCard") {
                    SettingsRow.toggle(
                        SettingsCopy.timeZoneAutoTitle, subtitle: SettingsCopy.timeZoneAutoSubtitle,
                        isOn: Binding(get: { hub.timeZoneIsAutomatic }, set: { enabled in Task { await hub.setTimeZoneAutomatic(enabled) } }),
                        accessibilityIdentifier: "settingsTimeZoneAutoToggle"
                    )
                }
                .padding(.horizontal, PalMetrics.screenMargin)
                if hub.timeZoneIsAutomatic {
                    GroupedCard(accessibilityIdentifier: "timeZoneCurrentCard") {
                        SettingsRow.value(
                            String(localized: "Time Zone"), value: TimeZoneNames.display(hub.timeZoneDisplay),
                            accessibilityIdentifier: "settingsTimeZoneRow"
                        )
                    }
                    .padding(.horizontal, PalMetrics.screenMargin)
                    Spacer(minLength: 0)
                } else {
                    zoneList
                }
            }
        }
    }

    @ViewBuilder
    private var zoneList: some View {
        PalTextField("Search time zones", text: $query)
            .neverAutocapitalized()
            .autocorrectionDisabled()
            .hermesText(.rowTitle)
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .background(Color(theme.palette.groupedCard), in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
            .padding(.horizontal, PalMetrics.screenMargin)
            .accessibilityIdentifier("timeZoneSearch")
        List(matches, id: \.self) { identifier in
            Button {
                Task {
                    await hub.setTimeZone(identifier)
                    back()
                }
            } label: {
                HStack {
                    Text(TimeZoneNames.display(identifier))
                        .hermesText(.rowTitle)
                        .foregroundStyle(Color(theme.palette.textPrimary))
                    Spacer()
                    if identifier == hub.aboutYou?.timezone {
                        PalIcon("checkmark")
                    }
                }
            }
            .listRowBackground(Color(theme.palette.groupedCard))
            .listRowSeparatorTint(Color(theme.palette.separator))
            .accessibilityIdentifier("timeZone-\(identifier)")
        }
        .scrollContentBackground(.hidden)
        .accessibilityIdentifier("timeZoneList")
    }
}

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

    var body: some View {
        SettingsPage(title: "Notifications by Bot", identifier: "botNotificationsScreen", back: back) {
            if !model.isLoaded {
                GroupedCard(accessibilityIdentifier: "botNotificationsLoading") {
                    LoadingRow(title: "Bots", identifier: "botNotificationsLoadingRow")
                }
            } else if hub.roster.bots.isEmpty {
                GroupedCard(accessibilityIdentifier: "botNotificationsEmpty") {
                    PlaceholderRow("No Bots yet", accessibilityIdentifier: "botNotificationsEmptyRow")
                }
            } else {
                GroupedCard(accessibilityIdentifier: "botNotificationsCard") {
                    ForEach(hub.roster.bots) { bot in
                        SettingsRow.toggle(
                            bot.displayName,
                            isOn: Binding(
                                get: { model.flags[bot.name] ?? true },
                                set: { enabled in Task { await model.set(enabled, bot: bot, api: hub.api) } }
                            ),
                            accessibilityIdentifier: "botNotifications-\(bot.name)"
                        )
                    }
                }
            }
        }
        .task { await model.load(bots: hub.roster.bots, api: hub.api) }
        .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
            MacDialogContent(String(localized: "Notifications"), message: model.failure ?? "", actions: [MacDialogAction("OK", role: .cancel)])
        }
    }
}
