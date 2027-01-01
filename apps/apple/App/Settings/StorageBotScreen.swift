import PalDesign
import PalProtocol
import PalSettings
import SwiftUI

struct StorageBotScreen: View {
    let model: StorageModel
    let hub: SettingsHub
    let name: String
    let back: () -> Void

    private static let gigabyte: Int64 = 1_000_000_000
    private static let choices = [5, 10, 20, 50]

    private var bot: SettingsWire.StorageBot? { model.usage?.bots.first { $0.profile == name } }
    private var row: BotRow? { hub.roster.bots.first { $0.name == name } }

    var body: some View {
        SettingsPage(title: row?.displayName ?? name, identifier: "storageBotScreen", isSubpage: true, back: back) {
            if let bot {
                hero(bot)
                limit(bot)
                if !bot.types.isEmpty {
                    StorageSection(String(localized: "What is using space"), identifier: "storageTypesCaption") {
                        StorageTypesCard(types: bot.types, showsReasons: true, identifier: "storageTypesCard")
                    }
                }
            }
        }
    }

    private func hero(_ bot: SettingsWire.StorageBot) -> some View {
        SettingsHeroLayout {
            BotAvatarView(
                spec: row?.spec ?? BotAvatarSpec(name: name, meta: BotAvatarMeta()), size: StorageMetrics.botHeroAvatar, animated: false
            )
            SettingsHeroValue(text: bot.measured ? StorageSize.text(bot.bytes) : "–", identifier: "storageBotUsed")
            SettingsHeroHeadline(text: headline(bot), identifier: "storageBotHeadline")
            SettingsHeroDetail(text: detail(bot), identifier: "storageBotDetail")
            if bot.measured, bot.limitBytes > 0 {
                PalMeterBar(fraction: bot.fraction, tone: bot.tone)
                    .frame(width: StorageMetrics.botHeroMeterWidth)
                    .padding(.top, 12)
            }
        }
    }

    private func headline(_ bot: SettingsWire.StorageBot) -> String {
        if !bot.measured { return String(localized: "Not measured yet") }
        if bot.limitBytes == 0 { return String(localized: "No limit") }
        return bot.overLimit ? String(localized: "Over its limit") : String(localized: "Within its limit")
    }

    private func detail(_ bot: SettingsWire.StorageBot) -> String {
        if bot.overLimit { return StorageCopy.paused }
        return bot.limitBytes > 0 ? String(localized: "of \(StorageSize.text(bot.limitBytes))") : " "
    }

    private func limit(_ bot: SettingsWire.StorageBot) -> some View {
        let current = Int(bot.limitBytes / Self.gigabyte)
        let choices = Self.choices.contains(current) || current == 0 ? Self.choices : (Self.choices + [current]).sorted()
        return VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SettingsCard(identifier: "storageLimitCard") {
                SettingsMenuRow(
                    title: String(localized: "Limit"), current: limitText(current),
                    options: (choices + [0]).map { SettingsMenuOption(value: $0, label: limitText($0)) },
                    selection: Binding(
                        get: { current },
                        set: { gigabytes in Task { await model.setLimit(bot: name, gigabytes: gigabytes, api: hub.api) } }
                    ),
                    identifier: "storageLimitMenu"
                )
                .disabled(model.isSaving)
            }
            if model.saveFailure == .limit {
                SettingsNoticeLine(notice: .failure(StorageCopy.saveFailed), identifier: "storageLimitFailure")
            } else {
                SettingsFootnote(
                    String(localized: "Over the limit, new downloads and builds are paused for this bot."), identifier: "storageLimitFootnote"
                )
            }
        }
    }

    private func limitText(_ gigabytes: Int) -> String {
        gigabytes == 0 ? String(localized: "No limit") : StorageSize.text(Int64(gigabytes) * Self.gigabyte)
    }
}
