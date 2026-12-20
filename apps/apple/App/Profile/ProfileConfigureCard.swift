import PalBotProfile
import PalDesign
import SwiftUI

struct ProfileConfigureCard: View {
    let model: BotProfileModel
    let router: AppRouter
    let openMessaging: (MessagingProvider, AppRoute) -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        GroupedCard(accessibilityIdentifier: "profileConfigureCard") {
            SettingsRow.navigate(
                String(localized: "Model"),
                value: model.profile?.model,
                icon: .symbol("cpu"),
                accessibilityIdentifier: "profileModelRow"
            ) { router.push(.botModel(botName: model.botName)) }
            SettingsRow.navigate(
                String(localized: "Messaging"),
                icon: .symbol("text.bubble"),
                accessibilityIdentifier: "profileMessagingRow"
            ) { router.push(.messagingSettings(botName: model.botName)) }
            SettingsRow.navigate(
                MessagingProvider.slack.rowTitle(model.slack),
                valueView: AnyView(ProfileMessagingValue(provider: .slack, status: model.slack)),
                icon: .custom(SlackMark(style: .mono(Color(theme.palette.textSecondary))).frame(width: 18, height: 18)),
                accessibilityIdentifier: "profileSlackRow"
            ) { openMessaging(.slack, .slack(botName: model.botName)) }
            SettingsRow.navigate(
                MessagingProvider.discord.rowTitle(model.discord),
                valueView: AnyView(ProfileMessagingValue(provider: .discord, status: model.discord)),
                icon: .symbol("bubble.left.and.bubble.right"),
                accessibilityIdentifier: "profileDiscordRow"
            ) { openMessaging(.discord, .discord(botName: model.botName)) }
            SettingsRow.navigate(
                String(localized: "Connect Telegram"),
                icon: .symbol("paperplane"),
                accessibilityIdentifier: "profileTelegramRow"
            ) { router.push(.telegram(botName: model.botName)) }
            SettingsRow.navigate(
                String(localized: "Channels"),
                icon: .symbol("number"),
                accessibilityIdentifier: "profileChannelsRow"
            ) { router.push(.channels(botName: model.botName)) }
            SettingsRow.navigate(
                String(localized: "Keys"),
                icon: .symbol("key"),
                accessibilityIdentifier: "profileKeysRow"
            ) { router.push(.botKeys(botName: model.botName)) }
            SettingsRow.navigate(
                String(localized: "Vault"),
                icon: .symbol("lock"),
                accessibilityIdentifier: "profileVaultRow"
            ) { router.push(.botVault(botName: model.botName)) }
            SettingsRow.navigate(
                String(localized: "Routines"),
                value: model.routinesText,
                icon: .symbol("clock"),
                accessibilityIdentifier: "profileRoutinesRow"
            ) { router.push(.routines(botName: model.botName)) }
        }
    }
}
