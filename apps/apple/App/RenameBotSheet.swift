import PalDesign
import PalRoster
import SwiftUI

extension View {
    @ViewBuilder
    func renameBotSheet(roster: RosterModel, router: AppRouter) -> some View {
        #if os(iOS)
        sheet(item: Binding(
            get: { router.renamingBot.flatMap { roster.bot(named: $0) } },
            set: { if $0 == nil { router.renamingBot = nil } }
        )) { bot in
            RenameBotSheet(bot: bot, roster: roster, router: router)
        }
        #else
        self
        #endif
    }
}

#if os(iOS)
struct RenameBotSheet: View {
    let router: AppRouter

    @LazyState private var model: RenameBotModel
    @State private var isFocused = false
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    init(bot: BotRow, roster: RosterModel, router: AppRouter) {
        self.router = router
        _model = LazyState { RenameBotModel(bot: bot, roster: roster) }
    }

    var body: some View {
        SheetChrome(
            title: String(localized: "Rename Bot"),
            accessibilityIdentifier: "renameBotSheet",
            leadingAccessibilityIdentifier: "renameBotClose",
            onLeading: close,
            trailing: { confirm },
            content: {
                ScrollView {
                    VStack(spacing: 16) {
                        BotAvatarView(spec: model.bot.spec, size: 80, animated: false)
                            .padding(.top, 8)
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 10) {
                            BotNameField(
                                text: $model.name, isFocused: $isFocused, state: model.nameState, failure: model.failureMessage,
                                style: .sheet, alignment: .leading, fieldIdentifier: "renameBotField", errorIdentifier: "renameBotError",
                                onSubmit: save
                            )
                            Text(BotProfileWording.renameFootnote)
                                .hermesText(.footnoteCaption)
                                .foregroundStyle(PalTokens.textSecondary)
                                .padding(.horizontal, 6)
                        }
                    }
                    .padding(.horizontal, 20)
                    .disabled(model.isSaving)
                }
                .scrollBounceBehavior(.basedOnSize)
                .scrollDismissesKeyboard(.interactively)
            }
        )
        .interactiveDismissDisabled(model.isSaving)
        .presentationDetents(dynamicTypeSize.isAccessibilitySize ? [.large] : [.medium, .large])
        .task {
            try? await Task.sleep(for: .milliseconds(350))
            isFocused = true
        }
    }

    @ViewBuilder
    private var confirm: some View {
        if model.isSaving {
            ProgressView()
        } else {
            Button(role: .confirm, action: save)
                .tint(PalTokens.inverseFill)
                .disabled(!model.canSave)
                .accessibilityIdentifier("renameBotSave")
        }
    }

    private func close() {
        guard !model.isSaving else { return }
        router.renamingBot = nil
    }

    private func save() {
        Task { if await model.save() { router.renamingBot = nil } }
    }
}
#endif
