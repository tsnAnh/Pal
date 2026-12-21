import PalDesign
import PalSettings
import SwiftUI

struct AppearanceContent: View {
    @Environment(AppearanceStore.self) private var appearance
    @Environment(\.openURL) private var openURL
    @AppStorage(SettingsDefaults.hapticsKey) private var hapticsEnabled = true

    private static let modes: [AppearanceMode] = [.followSystem, .light, .dark, .black]

    private static func icon(for mode: AppearanceMode) -> AppearanceTileIcon {
        switch mode {
        case .followSystem: .followSystem
        case .light: .light
        case .dark: .dark
        case .black: .black
        }
    }

    private var columns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: PalMetrics.appearanceTileSpacing), count: SettingsHeroMetrics.isMac ? 4 : 2)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            LazyVGrid(columns: columns, spacing: PalMetrics.appearanceTileSpacing) {
                ForEach(Self.modes) { mode in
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
            .settingsPageMargin()
            SettingsCard(identifier: "appearanceLanguageCard") {
                SettingsNavigateRow(
                    title: String(localized: "Language"), value: LanguageName.current, identifier: "settingsLanguageRow"
                ) {
                    if let url = SystemSettings.languageSettingsURL { openURL(url) }
                }
            }
            if Haptics.isSupported {
                SettingsCard(identifier: "hapticsCard") {
                    SettingsTileRow(
                        title: String(localized: "Haptics"), symbol: "hand.tap",
                        subtitle: String(localized: "Feel a tap when you change a setting."),
                        accessory: .toggle(Binding(
                            get: { hapticsEnabled },
                            set: { value in
                                hapticsEnabled = value
                                SettingsHaptics.selection()
                            }
                        )),
                        tileFill: .orange, tileGlyph: .white, identifier: "hapticsToggle"
                    )
                }
            }
        }
    }
}

struct AppearanceScreen: View {
    let back: () -> Void

    var body: some View {
        SettingsPage(title: "Appearance", identifier: "appearanceScreen", back: back) {
            AppearanceContent()
        }
    }
}
