import PalBotProfile
import PalDesign
import SwiftUI

struct RoutineRunDetail: View {
    let model: RoutineRunsModel
    let runID: String
    let close: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        SetupChrome(
            title: String(localized: "Run details", table: "RoutineRuns"),
            accessibilityIdentifier: "routineRunDetail",
            closeIdentifier: "routineRunDetailClose",
            close: close
        ) {
            ScrollView {
                if let run = model.run(runID) {
                    VStack(alignment: .leading, spacing: 16) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(model.routine.title)
                                .hermesText(.sheetTitle)
                                .foregroundStyle(Color(theme.palette.textPrimary))
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityAddTraits(.isHeader)
                            RoutineRunStatus(outcome: run.outcome)
                        }
                        .padding(.horizontal, PalMetrics.screenMargin + 4)
                        GroupedCard(accessibilityIdentifier: "routineRunFacts") {
                            facts(run)
                        }
                        .environment(\.groupedCardDividers, true)
                    }
                    .frame(maxWidth: 560, alignment: .leading)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, PalMetrics.screenMargin)
                }
            }
            .scrollIndicators(.hidden)
        }
        .onChange(of: model.run(runID) == nil, initial: true) { _, gone in if gone { close() } }
        .task(id: runID) {
            if let run = model.run(runID) { await model.loadResult(for: run) }
        }
    }

    @ViewBuilder
    private func facts(_ run: RoutineRun) -> some View {
        let clock = model.clock
        if let time = run.time {
            RoutineRunFact(
                label: run.scheduledAt == nil
                    ? String(localized: "Started", table: "RoutineRuns")
                    : String(localized: "Scheduled time", table: "RoutineRuns"),
                identifier: "routineRunTime"
            ) {
                factText("\(clock.routineTime(time)) · \(zone(clock))")
            }
            if let mine = clock.viewerTime(time) {
                RoutineRunFact(label: String(localized: "Your time", table: "RoutineRuns"), identifier: "routineRunViewerTime") {
                    factText(mine)
                }
            }
        } else {
            RoutineRunFact(label: String(localized: "Scheduled time", table: "RoutineRuns"), identifier: "routineRunTime") {
                factText(String(localized: "Time unknown", table: "RoutineRuns"))
            }
        }
        RoutineRunFact(label: String(localized: "Duration", table: "RoutineRuns"), identifier: "routineRunDuration") {
            factText(run.duration.map(clock.duration) ?? String(localized: "Not finished", table: "RoutineRuns"))
        }
        if let reason = RoutineRunWording.failureReason(run.outcome) {
            RoutineRunFact(label: String(localized: "Failure reason", table: "RoutineRuns"), identifier: "routineRunReason") {
                factText(reason)
                if run.outcome == .failed(reason: nil) {
                    retry { Task { await model.load() } }
                }
            }
        } else {
            RoutineRunFact(label: String(localized: "Result", table: "RoutineRuns"), identifier: "routineRunResult") {
                result(run)
            }
        }
    }

    @ViewBuilder
    private func result(_ run: RoutineRun) -> some View {
        if RoutineRunWording.showsResult(run.outcome) {
            switch model.results[run.id] {
            case .loading, nil:
                factText(String(localized: "Loading the result…", table: "RoutineRuns"), secondary: true)
            case .text(let output):
                factText(output.text)
                    .textSelection(.enabled)
                if output.truncated {
                    factText(String(localized: "Shortened: only the start of the result is shown.", table: "RoutineRuns"), secondary: true)
                }
            case .notKept:
                factText(String(localized: "This run's result is no longer kept.", table: "RoutineRuns"), secondary: true)
            case .failed:
                factText(String(localized: "Couldn't load the result.", table: "RoutineRuns"), secondary: true)
                retry { Task { await model.loadResult(for: run) } }
            }
        } else {
            factText(RoutineRunWording.summary(run.outcome))
        }
    }

    private func zone(_ clock: RoutineRunClock) -> String {
        let identifier = clock.routineZone.identifier
        return ScheduleCaption.zoneName(identifier).map { "\($0) (\(identifier))" } ?? identifier
    }

    private func factText(_ text: String, secondary: Bool = false) -> some View {
        Text(text)
            .hermesText(.rowSubtitle)
            .foregroundStyle(Color(secondary ? theme.palette.textSecondary : theme.palette.textPrimary))
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func retry(_ action: @escaping () -> Void) -> some View {
        Button(String(localized: "Try again", table: "RoutineRuns"), action: action)
            .glassButtonStyle()
            .accessibilityIdentifier("routineRunRetry")
    }
}

private struct RoutineRunFact<Value: View>: View {
    let label: String
    let identifier: String
    @ViewBuilder let value: Value

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let stacked = typeSize.isAccessibilitySize
        let layout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        layout {
            Text(label)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .frame(width: stacked ? nil : RoutinesMetrics.factLabelWidth, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
            VStack(alignment: .leading, spacing: 8) { value }
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}
