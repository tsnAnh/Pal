import PalBotProfile
import PalDesign
import SwiftUI

struct RoutineRunsScreen: View {
    let model: RoutineRunsModel

    @State private var openRun: String?

    var body: some View {
        BotSettingsScreen(
            title: String(localized: "Run history", table: "RoutineRuns"),
            identifier: "routineRunsScreen",
            topPadding: RoutinesMetrics.topPadding,
            content: { RoutineRunsContent(model: model, openRun: $openRun) }
        )
        .refreshable { await model.load() }
        .routineRunsLifecycle(model, openRun: $openRun)
    }
}

struct RoutineRunsPane: View {
    let model: RoutineRunsModel

    @State private var openRun: String?
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(spacing: 0) {
            Text(String(localized: "Run history", table: "RoutineRuns"))
                .hermesText(.sheetTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .lineLimit(1)
                .accessibilityAddTraits(.isHeader)
                .frame(maxWidth: .infinity)
                .padding(.vertical, RoutinesMetrics.paneTitlePadding)
            ScrollView {
                RoutineRunsContent(model: model, openRun: $openRun)
                    .padding(.top, RoutinesMetrics.topPadding)
                    .padding(.bottom, 32)
            }
            .refreshable { await model.load() }
        }
        .background(Color(theme.palette.sheetBackground).ignoresSafeArea())
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("routineRunsPane")
        .routineRunsLifecycle(model, openRun: $openRun)
    }
}

extension View {
    fileprivate func routineRunsLifecycle(_ model: RoutineRunsModel, openRun: Binding<String?>) -> some View {
        task { await model.load() }
            .onChange(of: model.phase) { _, phase in
                if phase == .revoked { openRun.wrappedValue = nil }
            }
            .macSheet(item: openRun, size: .form) { id in
                RoutineRunDetail(model: model, runID: id) { openRun.wrappedValue = nil }
            }
    }
}

private struct RoutineRunsContent: View {
    let model: RoutineRunsModel
    @Binding var openRun: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            switch model.phase {
            case .loading:
                RoutineRunsLoading()
            case .failed:
                RoutinesNotice(
                    title: String(localized: "Couldn't load the details", table: "RoutineRuns"),
                    message: String(localized: "Check your connection and try again.", table: "RoutineRuns"),
                    actionTitle: String(localized: "Try again", table: "RoutineRuns"),
                    action: { Task { await model.load() } },
                    accessibilityIdentifier: "routineRunsFailed"
                )
            case .revoked:
                RoutineRunsRevoked()
            case .ready:
                if let staleSince = model.staleSince {
                    RoutineRunsStaleBanner(since: staleSince) { Task { await model.load() } }
                }
                RoutineRunsHead(routine: model.routine, clock: model.clock)
                if model.runs.isEmpty {
                    RoutinesNotice(
                        title: String(localized: "No runs yet", table: "RoutineRuns"),
                        message: String(localized: "The first run will show here after the routine runs.", table: "RoutineRuns"),
                        accessibilityIdentifier: "routineRunsEmpty"
                    )
                } else {
                    RoutineRunsList(model: model, openRun: $openRun)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct RoutineRunsLoading: View {
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        DelayedReveal {
            VStack(spacing: 8) {
                ProgressView()
                Text(String(localized: "Loading…", table: "RoutineRuns"))
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 80)
        .accessibilityIdentifier("routineRunsLoading")
    }
}

private struct RoutineRunsRevoked: View {
    var body: some View {
        RoutinesNotice(
            title: String(localized: "No access anymore", table: "RoutineRuns"),
            message: String(
                localized: "The content was removed from this device. If you think this is a mistake, contact your administrator.",
                table: "RoutineRuns"
            ),
            accessibilityIdentifier: "routineRunsRevoked"
        )
    }
}

private struct RoutineRunsStaleBanner: View {
    let since: Date
    let retry: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(RoutineRunWording.stale(since: since))
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.destructive))
                .fixedSize(horizontal: false, vertical: true)
            Button(String(localized: "Try again", table: "RoutineRuns"), action: retry)
                .glassButtonStyle()
                .accessibilityIdentifier("routineRunsStaleRetry")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(theme.palette.chipFill), in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous)
                .strokeBorder(Color(theme.palette.cardStroke), lineWidth: PalMetrics.separatorThickness)
        )
        .padding(.horizontal, PalMetrics.screenMargin)
        .padding(.bottom, 16)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("routineRunsStale")
    }
}

private struct RoutineRunsHead: View {
    let routine: Routine
    let clock: RoutineRunClock

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(routine.title)
                .hermesText(.sheetTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .fixedSize(horizontal: false, vertical: true)
                .padding(.bottom, 2)
                .accessibilityAddTraits(.isHeader)
            if let schedule = routine.scheduleText, !schedule.isEmpty {
                Text(schedule)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
            }
            Text(RoutineRunWording.zoneLine(clock: clock, at: Date()))
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, PalMetrics.screenMargin + 4)
        .padding(.bottom, 16)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("routineRunsHead")
    }
}

private struct RoutineRunsList: View {
    let model: RoutineRunsModel
    @Binding var openRun: String?

    var body: some View {
        SectionCaption(RoutineRunWording.listCaption(clock: model.clock), accessibilityIdentifier: "routineRunsCaption")
            .padding(.bottom, 8)
        GroupedCard(accessibilityIdentifier: "routineRunsCard") {
            ForEach(model.runs) { run in
                Button { openRun = run.id } label: {
                    RoutineRunRow(run: run, clock: model.clock)
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("routineRun-\(run.id)")
            }
        }
        .environment(\.groupedCardDividers, true)
    }
}

private struct RoutineRunRow: View {
    let run: RoutineRun
    let clock: RoutineRunClock

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let stacked = typeSize.isAccessibilitySize
        let layout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 12))
        layout {
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                time
                    .hermesText(.rowTitle)
                    .fixedSize(horizontal: false, vertical: true)
                Text(RoutineRunWording.summary(run.outcome))
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            RoutineRunStatus(outcome: run.outcome)
            if !stacked {
                PalIcon("chevron.right", ink: .tertiary)
                    .font(.subheadline)
                    .accessibilityHidden(true)
            }
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, RoutinesMetrics.rowVerticalPadding)
        .frame(minHeight: PalMetrics.minimumHitTarget)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var time: Text {
        let main = Text(RoutineRunWording.time(run, clock: clock))
            .foregroundStyle(Color(theme.palette.textPrimary))
        guard let mine = RoutineRunWording.viewerTime(run, clock: clock) else { return main }
        return Text("\(main) \(Text(mine).foregroundStyle(Color(theme.palette.textSecondary)))")
    }
}

struct RoutineRunStatus: View {
    let outcome: RoutineRunOutcome

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(spacing: 4) {
            PalIcon(RoutineRunWording.symbol(outcome), ink: ink)
                .font(.caption.weight(.bold))
                .accessibilityHidden(true)
            Text(RoutineRunWording.label(outcome))
                .hermesText(.rowSubtitle)
                .fontWeight(.semibold)
                .foregroundStyle(color)
        }
        .fixedSize()
        .accessibilityElement(children: .combine)
    }

    private var ink: PalIconInk {
        switch RoutineRunWording.tone(outcome) {
        case .success: .success
        case .danger: .destructive
        case .neutral: .secondary
        }
    }

    private var color: Color {
        switch RoutineRunWording.tone(outcome) {
        case .success: Color(theme.palette.workingDot)
        case .danger: Color(theme.palette.destructive)
        case .neutral: Color(theme.palette.textSecondary)
        }
    }
}
