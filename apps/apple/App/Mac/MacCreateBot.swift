#if os(macOS)
import PalBotProfile
import PalDesign
import PalRoster
import SwiftUI

struct MacCreateBot: View {
    @Bindable var model: CreateBotModel
    @Bindable var importer: TemplateImportModel
    let roster: RosterModel
    let router: AppRouter

    @FocusState private var focus: MacCreateBotField?

    private let metrics = BotLookMetrics.mac

    var body: some View {
        ViewThatFits(in: .vertical) {
            panel(scrolls: false)
            panel(scrolls: true)
        }
        .trackingTakenNames(of: roster, in: model)
        .task {
            for _ in 0..<10 where focus != .name {
                focus = .name
                try? await Task.sleep(for: .milliseconds(120))
            }
        }
    }

    private func panel(scrolls: Bool) -> some View {
        MacBotFormPanel(title: "Create New Bot", scrolls: scrolls) {
            form
                .disabled(model.isCreating)
                .opacity(model.isCreating ? 0.55 : 1)
        } footer: {
            MacModalActions(
                isBusy: model.isCreating,
                canConfirm: model.gate.canCreate,
                confirmTitle: "Create",
                busyTitle: "Creating…",
                cancelIdentifier: "createBotCancel",
                confirmIdentifier: "createBotConfirm",
                onCancel: { router.dismissSheet() },
                onConfirm: create
            )
        }
    }

    private var form: some View {
        VStack(spacing: 16) {
            CreateBotHead(model: model, isFocused: nameFocus, metrics: metrics, onSubmit: create)
            CreateBotShapeCard(model: model, metrics: metrics, showsKeyboardFocus: focus == .shapes)
                .lookKeys(focus: $focus, field: .shapes, onMove: moveShape, onSubmit: create)
            CreateBotColorCard(model: model, metrics: metrics, showsKeyboardFocus: focus == .colors)
                .lookKeys(focus: $focus, field: .colors, onMove: moveSwatch, onSubmit: create)
            CreateBotSourceCard(model: model, importer: importer, roster: roster, router: router, metrics: metrics)
        }
        .padding(.horizontal, 22)
        .padding(.top, 4)
        .padding(.bottom, 18)
    }

    private var nameFocus: Binding<Bool> {
        Binding(
            get: { focus == .name },
            set: { wants in
                if wants { focus = .name } else if focus == .name { focus = nil }
            }
        )
    }

    private func moveShape(_ direction: LookDirection) {
        let current = BotLookCatalog.shapes.firstIndex(of: model.shape) ?? 0
        model.shape = BotLookCatalog.shapes[BotLookCatalog.move(current, direction, rowLengths: metrics.shapeRowLengths)]
    }

    private func moveSwatch(_ direction: LookDirection) {
        let current = BotLookCatalog.swatches.firstIndex { $0.hex.caseInsensitiveCompare(model.colorHex) == .orderedSame } ?? 0
        let next = BotLookCatalog.move(current, direction, rowLengths: metrics.swatchRowLengths)
        model.colorHex = BotLookCatalog.swatches[next].hex
    }

    private func create() {
        guard model.gate.canCreate else { return }
        focus = nil
        Task {
            guard let created = await model.create(in: roster) else { return }
            router.openChat(botName: created.name)
        }
    }
}

enum MacCreateBotField: Hashable {
    case name
    case shapes
    case colors
}

private extension View {
    func lookKeys(
        focus: FocusState<MacCreateBotField?>.Binding,
        field: MacCreateBotField,
        onMove: @escaping (LookDirection) -> Void,
        onSubmit: @escaping () -> Void
    ) -> some View {
        focusable()
            .focused(focus, equals: field)
            .focusEffectDisabled()
            .onKeyPress(.leftArrow) { onMove(.left); return .handled }
            .onKeyPress(.rightArrow) { onMove(.right); return .handled }
            .onKeyPress(.upArrow) { onMove(.up); return .handled }
            .onKeyPress(.downArrow) { onMove(.down); return .handled }
            .onKeyPress(.return) { onSubmit(); return .handled }
    }
}
#endif
