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

    private static let margin: CGFloat = 20

    var body: some View {
        SheetChrome(
            title: String(localized: "Create New Bot"),
            surface: .grouped,
            accessibilityIdentifier: "createBotSheet",
            onLeading: { router.dismissSheet() },
            content: {
                ScrollView {
                    VStack(spacing: 0) {
                        CreateBotPreview(spec: model.spec, size: Self.previewSize)
                            .padding(.top, 4)
                        BotNameField(
                            text: $model.name, isFocused: $nameFocused, state: model.nameState, failure: failureMessage,
                            style: .sheet, onSubmit: { nameFocused = false }
                        )
                        .padding(.horizontal, Self.margin)
                        .padding(.top, 16)
                        BotLookCaption(title: "Shape", style: .sheet)
                            .padding(.horizontal, Self.margin + 4)
                            .padding(.top, 16)
                        CreateBotShapeGrid(model: model, metrics: .phone)
                            .padding(.horizontal, Self.margin)
                            .padding(.top, 8)
                        BotLookCaption(title: "Colour", style: .sheet)
                            .padding(.horizontal, Self.margin + 4)
                            .padding(.top, 16)
                        CreateBotSwatchGrid(model: model, metrics: .phone, columns: 6)
                            .padding(.horizontal, Self.margin)
                            .padding(.top, 8)
                        CreateBotSourceRow(model: model, roster: roster, style: .sheet)
                            .padding(.horizontal, Self.margin)
                            .padding(.top, 24)
                        CreateBotImportRow(importer: importer, roster: roster, router: router)
                            .padding(.top, 14)
                    }
                    .padding(.bottom, 24)
                }
                .scrollBounceBehavior(.basedOnSize)
                .scrollDismissesKeyboard(.interactively)
                .palHardScrollEdge(for: .bottom)
                .disabled(model.isCreating)
                .sheetBottomAction(keyboardUp: nameFocused) {
                    CreateBotConfirmButton(model: model, roster: roster, router: router) { nameFocused = false }
                }
            }
        )
        .interactiveDismissDisabled(model.isCreating)
        .trackingTakenNames(of: roster, in: model)
    }

    static let previewSize: CGFloat = 124

    private var failureMessage: LocalizedStringKey? { model.failure?.message }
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

struct CreateBotPreview: View {
    let spec: BotAvatarSpec
    var size: CGFloat = PalMetrics.createPreviewBox

    private enum Phase { case entering, live }

    @State private var phase = Phase.entering
    @State private var mood = AvatarMood.idle
    @State private var bounce = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let enterDuration: Duration = .milliseconds(900)
    private static let restDuration: Duration = .milliseconds(2600)

    var body: some View {
        ZStack {
            switch phase {
            case .entering:
                EnteringDot(color: dotColor)
                    .transition(.opacity)
            case .live:
                BotAvatarView(spec: spec, size: PalMetrics.createPreviewFrame, mood: mood)
                    .scaleEffect(size / PalMetrics.createPreviewFrame)
                    .transition(.scale(scale: 0.2).combined(with: .opacity))
            }
        }
        .animation(.spring(response: 0.45, dampingFraction: 0.62), value: phase)
        .frame(width: size, height: size)
        .task(id: bounce) { await run() }
        .onChange(of: spec) { bounce += 1 }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("Bot preview"))
        .accessibilityIdentifier("createBotPreview")
    }

    private var dotColor: Color {
        if case .shape(.blob(let blob)) = spec, case .custom(let color) = blob.body { return color.swiftUIColor }
        return .orange
    }

    private func run() async {
        if phase == .entering {
            if !reduceMotion { try? await Task.sleep(for: Self.enterDuration) }
            phase = .live
        }
        while !Task.isCancelled {
            mood = reduceMotion ? .idle : .done
            if reduceMotion { return }
            try? await Task.sleep(for: .seconds(AvatarMood.doneDuration + 0.1))
            mood = .idle
            try? await Task.sleep(for: Self.restDuration)
        }
    }
}

private struct EnteringDot: View {
    let color: Color

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let orbits = [(r: 34.0, size: 4.5, speed: 5.0), (r: 30.0, size: 6.5, speed: -4.0)]

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: reduceMotion)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            Canvas { canvas, size in
                let center = CGPoint(x: size.width / 2, y: size.height / 2)
                let pulse = 1 + 0.08 * sin(t * 9)
                let radius = 15.0 * pulse
                canvas.fill(Path(ellipseIn: CGRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2)), with: .color(color))
                for (index, orbit) in Self.orbits.enumerated() {
                    let angle = t * orbit.speed + Double(index) * 2.4
                    let point = CGPoint(x: center.x + cos(angle) * orbit.r, y: center.y + sin(angle) * orbit.r * 0.8)
                    canvas.fill(
                        Path(ellipseIn: CGRect(x: point.x - orbit.size, y: point.y - orbit.size, width: orbit.size * 2, height: orbit.size * 2)),
                        with: .color(color.opacity(0.75))
                    )
                }
            }
        }
        .accessibilityHidden(true)
    }
}
