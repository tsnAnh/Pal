#if os(macOS)
import PalBotProfile
import PalDesign
import PalRoster
import SwiftUI

struct MacCreateBot: View {
    @Bindable var model: CreateBotModel
    let roster: RosterModel
    let router: AppRouter

    @FocusState private var focus: MacCreateBotField?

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

    private static let previewSize: CGFloat = 104
    private static let fieldWidth: CGFloat = 320
    private static let shapePitch: CGFloat = 52
    private static let swatchPitch: CGFloat = 36

    private func panel(scrolls: Bool) -> some View {
        MacBotFormPanel(title: "Create New Bot", scrolls: scrolls) {
            form.disabled(model.isCreating)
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
        VStack(spacing: 0) {
            CreateBotPreview(spec: model.spec, size: Self.previewSize)
                .padding(.top, 8)
                .padding(.bottom, 24)
            BotNameField(
                text: $model.name, isFocused: nameFocus, state: model.nameState, failure: model.failure?.message,
                style: .panel, onSubmit: create
            )
            .frame(width: Self.fieldWidth)
            BotLookCaption(title: "Shape", style: .panel, alignment: .center)
                .padding(.top, 20)
                .padding(.bottom, 8)
            CreateBotShapeGrid(model: model, metrics: .mac, showsKeyboardFocus: focus == .shapes)
                .frame(width: Self.shapePitch * 5)
                .lookKeys(focus: $focus, field: .shapes, onMove: moveShape, onSubmit: create)
            BotLookCaption(title: "Colour", style: .panel, alignment: .center)
                .padding(.top, 16)
                .padding(.bottom, 8)
            CreateBotSwatchGrid(model: model, metrics: .mac, columns: BotLookCatalog.swatches.count, showsKeyboardFocus: focus == .colors)
                .frame(width: Self.swatchPitch * CGFloat(BotLookCatalog.swatches.count))
                .lookKeys(focus: $focus, field: .colors, onMove: moveSwatch, onSubmit: create)
            CreateBotSourceRow(model: model, roster: roster, style: .panel)
                .padding(.top, 24)
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 20)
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
        model.shape = BotLookCatalog.shapes[BotLookCatalog.move(current, direction, rowLengths: BotLookCatalog.shapeRowLengths)]
    }

    private func moveSwatch(_ direction: LookDirection) {
        let current = BotLookCatalog.swatches.firstIndex { $0.hex.caseInsensitiveCompare(model.colorHex) == .orderedSame } ?? 0
        let next = BotLookCatalog.move(current, direction, rowLengths: [BotLookCatalog.swatches.count])
        model.colorHex = BotLookCatalog.swatches[next].hex
    }

    private func create() {
        guard model.gate.canCreate else { return }
        focus = nil
        Task {
            guard let created = await model.create(in: roster, startsFresh: true) else { return }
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
