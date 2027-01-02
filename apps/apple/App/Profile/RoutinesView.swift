import PalBotProfile
import PalDesign
import SwiftUI

struct RoutinesView: View {
    @State private var model: RoutinesModel

    @State private var creation: NewRoutineModel?
    @State private var selected: String?
    @State private var opened: String?
    @Environment(\.hermesTheme) private var theme
    @Environment(\.horizontalSizeClass) private var sizeClass

    init(model: RoutinesModel) {
        _model = State(initialValue: model)
    }

    var body: some View {
        ScrollViewReader { proxy in
            layout.onChange(of: model.focusedRoutine, initial: true) { _, routine in
                if let routine { proxy.scrollTo(routine, anchor: .center) }
            }
        }
    }

    private var splits: Bool { sizeClass != .compact }

    @ViewBuilder
    private var layout: some View {
        if splits {
            HStack(spacing: 0) {
                screen.frame(width: RoutinesMetrics.listPaneWidth)
                PalHairline(axis: .vertical)
                historyPane.frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        } else {
            screen.navigationDestination(item: $opened) { id in
                if let routine = model.routines.first(where: { $0.id == id }) {
                    ModelHost { model.runsModel(for: routine) } content: { RoutineRunsScreen(model: $0) }
                }
            }
        }
    }

    private var shownRoutine: Routine? {
        guard model.phase == .ready else { return nil }
        return model.routines.first { $0.id == selected } ?? model.routines.first
    }

    @ViewBuilder
    private var historyPane: some View {
        if let routine = shownRoutine {
            ModelHost { model.runsModel(for: routine) } content: { RoutineRunsPane(model: $0) }
                .id(routine.id)
        } else {
            Color(theme.palette.sheetBackground).ignoresSafeArea()
        }
    }

    private func open(_ routine: Routine) {
        if splits { selected = routine.id } else { opened = routine.id }
    }

    private var screen: some View {
        BotSettingsScreen(
            title: String(localized: "Routines"),
            identifier: "routinesScreen",
            topPadding: RoutinesMetrics.topPadding,
            action: BotSettingsAction(title: String(localized: "New Routine"), symbol: "plus", identifier: "routinesNewButton") {
                creation = model.creationModel()
            },
            content: { content }
        )
        .task { await model.load() }
        .task { await model.followOffers() }
        .refreshable { await model.load() }
        .toast($model.toast)
        .macSheet(item: $creation, size: .form) { created in
            NewRoutineSheet(model: created) { creation = nil }
        }
        .routineRemovalConfirm(model)
    }

    @ViewBuilder
    private var content: some View {
        RoutineOffersSection(model: model, introducesRoutines: model.phase == .ready && !model.routines.isEmpty)
        routineList
        if model.phase == .ready { RoutineOffersSwitch(model: model) }
    }

    @ViewBuilder
    private var routineList: some View {
        switch model.phase {
        case .loading:
            DelayedProgressView()
                .padding(.top, 80)
                .accessibilityIdentifier("routinesLoading")
        case .failed:
            RoutinesNotice(
                title: String(localized: "Couldn't load routines"),
                message: String(localized: "Check your connection and try again."),
                actionTitle: String(localized: "Try again"),
                action: { Task { await model.load() } },
                accessibilityIdentifier: "routinesFailed"
            )
        case .ready where model.routines.isEmpty:
            RoutinesNotice(
                title: String(localized: "No routines yet"),
                message: String(localized: "A routine runs a prompt on a schedule and delivers the result to your chat."),
                actionTitle: String(localized: "New Routine"),
                action: { creation = model.creationModel() },
                accessibilityIdentifier: "routinesEmpty"
            )
        case .ready:
            GroupedCard(accessibilityIdentifier: "routinesCard") {
                ForEach(model.routines) { routine in
                    SwipeActionRow(
                        actionTitle: String(localized: "Delete"),
                        accessibilityIdentifier: "routine-\(routine.id)",
                        action: { model.pendingRemoval = routine }
                    ) {
                        RoutineRow(
                            routine: routine,
                            isSelected: splits && routine.id == shownRoutine?.id,
                            isOn: Binding(
                                get: { model.routines.first { $0.id == routine.id }?.isEnabled ?? false },
                                set: { enabled in Task { await model.setEnabled(enabled, for: routine) } }
                            ),
                            open: { open(routine) }
                        )
                    }
                    .macOnly { $0.routineDeleteMenu(routine, model: model) }
                    .id(routine.id)
                }
            }
        }
    }
}

extension NewRoutineModel: Identifiable {}

extension View {
    func routineRemovalConfirm(_ model: RoutinesModel) -> some View {
        macConfirm(item: Bindable(model).pendingRemoval) { routine in
            MacDialogContent(
                String(localized: "Delete this routine?"),
                message: String(localized: "\(routine.title) won't run again."),
                actions: [
                    MacDialogAction(String(localized: "Delete"), role: .destructive, identifier: "routineDeleteConfirm") {
                        Task { await model.remove(routine) }
                    },
                    MacDialogAction(String(localized: "Cancel"), role: .cancel),
                ]
            )
        }
    }

    func routineDeleteMenu(_ routine: Routine, model: RoutinesModel) -> some View {
        contextMenu {
            Button(role: .destructive) { model.pendingRemoval = routine } label: {
                Label("Delete", palIcon: "trash")
            }
            .accessibilityIdentifier("routineDelete-\(routine.id)")
        }
    }
}

private struct RoutineRow: View {
    let routine: Routine
    let isSelected: Bool
    @Binding var isOn: Bool
    let open: () -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let roomy = typeSize.isAccessibilitySize
        HStack(spacing: 12) {
            Button(action: open) {
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                        Text(routine.title)
                            .hermesText(.rowTitle)
                            .foregroundStyle(Color(theme.palette.textPrimary))
                            .lineLimit(roomy ? nil : 2)
                        Text(routine.caption())
                            .hermesText(.rowSubtitle)
                            .foregroundStyle(Color(theme.palette.textSecondary))
                            .lineLimit(roomy ? nil : 2)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if !roomy {
                        PalIcon("chevron.right", ink: .tertiary)
                            .font(.subheadline)
                            .accessibilityHidden(true)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint(Text(String(localized: "Run history", table: "RoutineRuns")))
            .accessibilityAddTraits(isSelected ? .isSelected : [])
            .accessibilityIdentifier("routineOpen-\(routine.id)")
            Toggle(routine.title, isOn: $isOn)
                .labelsHidden()
                .palSwitch()
                .accessibilityLabel(Text(routine.title))
                .accessibilityIdentifier("routineToggle-\(routine.id)")
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, RoutinesMetrics.rowVerticalPadding)
        .frame(minHeight: RoutinesMetrics.rowHeight)
        .background(isSelected ? PalTokens.chipFill : .clear)
        .contentShape(Rectangle())
    }
}

struct RoutinesNotice: View {
    let title: String
    let message: String
    var actionTitle: String?
    var action: (() -> Void)?
    let accessibilityIdentifier: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(spacing: 8) {
            Text(title)
                .hermesText(.rowTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
            Text(message)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .multilineTextAlignment(.center)
            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .glassButtonStyle()
                    .accessibilityIdentifier("\(accessibilityIdentifier)-action")
                    .padding(.top, 8)
            }
        }
        .padding(.horizontal, 48)
        .padding(.top, 96)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(accessibilityIdentifier)
    }
}

enum RoutinesMetrics {
    static let topPadding: CGFloat = 12
    static let rowHeight: CGFloat = 65
    static let rowVerticalPadding: CGFloat = 12
    static let listPaneWidth: CGFloat = 340
    static let paneTitlePadding: CGFloat = 14
    static let factLabelWidth: CGFloat = 140
}
