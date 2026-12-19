import PalDesign
import PalRoster
import SwiftUI

extension View {
    func botManagementDialogs(roster: RosterModel, router: AppRouter) -> some View {
        modifier(BotManagementDialogs(roster: roster, router: router))
    }
}

private struct BotManagementDialogs: ViewModifier {
    let roster: RosterModel
    @Bindable var router: AppRouter

    private var deletingBot: BotRow? { router.deletingBot.flatMap { roster.bot(named: $0) } }

    func body(content: Content) -> some View {
        content
            .macConfirm(item: deletingBinding, deleteContent)
            .macAlert(isPresented: adminErrorBinding, adminErrorContent)
            .renameBotSheet(roster: roster, router: router)
            .iOSOnly { $0.sidebarGroupDialogs(roster: roster) }
    }

    private var deletingBinding: Binding<BotRow?> {
        Binding(get: { deletingBot }, set: { if $0 == nil { router.deletingBot = nil } })
    }

    private var adminErrorBinding: Binding<Bool> {
        Binding(get: { roster.adminError != nil }, set: { if !$0 { roster.dismissAdminError() } })
    }

    private func deleteContent(_ bot: BotRow) -> MacDialogContent {
        MacDialogContent(
            String(localized: "Delete \(bot.displayName)?"),
            message: String(localized: "Its conversation and settings are removed from all your devices. This can't be undone."),
            actions: [
                MacDialogAction(String(localized: "Delete"), role: .destructive, identifier: "deleteBotConfirm") {
                    Task { await roster.delete(bot) }
                },
                MacDialogAction(String(localized: "Cancel"), role: .cancel),
            ]
        )
    }

    private func adminErrorContent() -> MacDialogContent {
        MacDialogContent(
            String(localized: "Couldn't update the bot"),
            message: AdminErrorCopy.message(roster.adminError),
            actions: [MacDialogAction(String(localized: "OK"), role: .cancel)]
        )
    }
}
