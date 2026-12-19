#if os(macOS)
import PalDesign
import PalRoster
import SwiftUI

struct MacRenameBot: View {
    let router: AppRouter

    @LazyState private var model: RenameBotModel
    @State private var isFocused = false

    init(bot: BotRow, roster: RosterModel, router: AppRouter) {
        self.router = router
        _model = LazyState { RenameBotModel(bot: bot, roster: roster) }
    }

    var body: some View {
        MacBotFormPanel(title: "Rename Bot") {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .top, spacing: 12) {
                    Color.clear
                        .frame(width: Self.avatarSize, height: BotFormStyle.panel.fieldMinHeight)
                        .overlay {
                            BotAvatarView(spec: model.bot.spec, size: Self.avatarSize, animated: false)
                                .accessibilityHidden(true)
                        }
                    BotNameField(
                        text: $model.name, isFocused: $isFocused, state: model.nameState, failure: model.failureMessage,
                        style: .panel, alignment: .leading, fieldIdentifier: "renameBotField", errorIdentifier: "renameBotError",
                        onSubmit: save
                    )
                }
                Text("Chats, files and routines stay with the bot.")
                    .hermesText(.footnoteCaption)
                    .foregroundStyle(PalTokens.textSecondary)
                    .padding(.leading, Self.avatarSize + 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal, 24)
            .padding(.top, 8)
            .padding(.bottom, 20)
            .disabled(model.isSaving)
        } footer: {
            MacModalActions(
                isBusy: model.isSaving,
                canConfirm: model.canSave,
                confirmTitle: "Save",
                busyTitle: "Saving…",
                cancelIdentifier: "renameBotCancel",
                confirmIdentifier: "renameBotSave",
                onCancel: { router.renamingBot = nil },
                onConfirm: save
            )
        }
        .task {
            for _ in 0..<10 where !isFocused {
                isFocused = true
                try? await Task.sleep(for: .milliseconds(120))
            }
        }
        .palEscapePolicy(EscapePolicy(blocking: .inFlight, when: model.isSaving))
    }

    private static let avatarSize: CGFloat = 44

    private func save() {
        Task { if await model.save() { router.renamingBot = nil } }
    }
}
#endif
