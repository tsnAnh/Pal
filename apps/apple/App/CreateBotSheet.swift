import PalBotProfile
import PalDesign
import PalRoster
import SwiftUI

struct CreateBotSheet: View {
    @Bindable var model: CreateBotModel
    @Bindable var importer: TemplateImportModel
    let roster: RosterModel
    let router: AppRouter

    @State private var nameFocused = false

    private let metrics = BotLookMetrics.phone

    var body: some View {
        SheetChrome(
            title: String(localized: "Create New Bot"),
            surface: .grouped,
            accessibilityIdentifier: "createBotSheet",
            onLeading: { router.dismissSheet() },
            content: {
                ScrollView {
                    VStack(spacing: 14) {
                        CreateBotHead(model: model, isFocused: $nameFocused, metrics: metrics) { nameFocused = false }
                        CreateBotShapeCard(model: model, metrics: metrics)
                        CreateBotColorCard(model: model, metrics: metrics)
                        CreateBotSourceCard(model: model, importer: importer, roster: roster, router: router, metrics: metrics)
                    }
                    .padding(.horizontal, PalMetrics.screenMargin)
                    .padding(.top, 4)
                    .padding(.bottom, 24)
                }
                .scrollBounceBehavior(.basedOnSize)
                .scrollDismissesKeyboard(.interactively)
                .palHardScrollEdge(for: .bottom)
                .disabled(model.isCreating)
                .opacity(model.isCreating ? 0.55 : 1)
                .sheetBottomAction(keyboardUp: nameFocused) {
                    CreateBotConfirmButton(model: model, roster: roster, router: router) { nameFocused = false }
                }
            }
        )
        .interactiveDismissDisabled(model.isCreating)
        .trackingTakenNames(of: roster, in: model)
    }
}

extension View {
    func trackingTakenNames(of roster: RosterModel, in model: CreateBotModel) -> some View {
        onChange(of: roster.bots.map(\.name), initial: true) { _, names in model.takenSlugs = Set(names) }
    }
}

private struct CreateBotConfirmButton: View {
    let model: CreateBotModel
    let roster: RosterModel
    let router: AppRouter
    let willCreate: () -> Void

    var body: some View {
        SheetBottomButton(
            String(localized: "Create"), isBusy: model.isCreating, isEnabled: model.canCreate,
            accessibilityIdentifier: "createBotConfirm"
        ) {
            willCreate()
            Task {
                guard let created = await model.create(in: roster) else { return }
                router.openChat(botName: created.name)
            }
        }
    }
}
