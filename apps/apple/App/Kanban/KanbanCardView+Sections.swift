import PalDesign
import PalKanban
import PalTransport
import SwiftUI

extension KanbanCardView {
    func facts(_ detail: KanbanCardDetail, row: KanbanCardRow) -> some View {
        let state = detail.lifecycle
        return section("Card", identifier: "kanbanLifecycle") {
            KanbanFactRow("Status", value: KanbanPresentation.statusTitle(state.status), identifier: "kanbanLifecycleStatus")
            if let assignee = state.assignee, !assignee.isEmpty {
                KanbanFactRow("Assignee", identifier: nil) {
                    KanbanAssignee(handle: assignee, size: 18)
                }
            }
            if let project = row.project, !project.isEmpty {
                KanbanFactRow("Project", value: project, identifier: "kanbanLifecycleProject")
            }
            if let kind = state.blockKind, !kind.isEmpty {
                KanbanFactRow("Blocked by", value: kind, identifier: "kanbanLifecycleBlock")
            }
            if let branch = detail.branchName, !branch.isEmpty {
                KanbanFactRow("Branch", value: branch, identifier: "kanbanLifecycleBranch")
            }
            if let created = KanbanTime.text(state.createdAt) {
                KanbanFactRow(DateSentence.createdLabel(), value: created, identifier: "kanbanLifecycleCreated")
            }
            if let started = KanbanTime.text(state.startedAt) {
                KanbanFactRow(DateSentence.startedLabel(), value: started, identifier: "kanbanLifecycleStarted")
            }
            if let completed = KanbanTime.text(state.completedAt) {
                KanbanFactRow(DateSentence.completedLabel(), value: completed, identifier: "kanbanLifecycleCompleted")
            }
        }
    }

    @ViewBuilder
    func runs(_ detail: KanbanCardDetail) -> some View {
        if !detail.execution.runs.isEmpty {
            section("Execution runs", identifier: "kanbanRuns") {
                ForEach(detail.execution.runs) { run in
                    SettingsRow.value(
                        runTitle(run, current: detail.execution.currentRunID),
                        value: run.status,
                        subtitle: runSubtitle(run),
                        accessibilityIdentifier: "kanbanRun-\(run.runID)"
                    )
                }
            }
        }
    }

    private func runTitle(_ run: KanbanRun, current: Int?) -> String {
        run.runID == current ? "Run \(run.runID) (live)" : "Run \(run.runID)"
    }

    private func runSubtitle(_ run: KanbanRun) -> String? {
        var parts: [String] = []
        if let profile = roster.names.name(for: run.profile) { parts.append(profile) }
        if let executor = run.executor, !executor.isEmpty { parts.append(executor) }
        if let session = run.executorSession, !session.isEmpty { parts.append("session \(session)") }
        if let outcome = run.outcome, !outcome.isEmpty { parts.append(outcome) }
        if let started = KanbanTime.text(run.startedAt) { parts.append(started) }
        if let summary = run.summary, !summary.isEmpty { parts.append(summary) }
        if let error = run.error, !error.isEmpty { parts.append(error) }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    private func proofCaption(_ title: String, _ detail: KanbanCardDetail) -> String {
        detail.proofRunID.map { "\(title) · run \($0)" } ?? title
    }

    func ciAcceptance(_ detail: KanbanCardDetail) -> some View {
        let ci = detail.ciAcceptance
        return section(proofCaption("CI acceptance", detail), identifier: "kanbanCi") {
            SettingsRow(
                title: KanbanPresentation.ciLabel(ci),
                subtitle: [ci.classification, KanbanTime.text(ci.observedAt)].compactMap { $0 }.joined(separator: " · ").nonEmpty,
                accessibilityIdentifier: "kanbanCiState"
            )
        }
    }

    func outcome(_ detail: KanbanCardDetail) -> some View {
        let verification = detail.outcomeVerification
        let contract = detail.outcomeContract.map(KanbanPresentation.contractTitle)
        return section(proofCaption("Outcome verification", detail), identifier: "kanbanOutcome") {
            SettingsRow(
                title: KanbanPresentation.outcomeLabel(verification),
                subtitle: [contract, KanbanTime.text(verification.observedAt)].compactMap { $0 }.joined(separator: " · ").nonEmpty,
                accessibilityIdentifier: "kanbanOutcomeState"
            )
        }
    }

    @ViewBuilder
    func earlierProofs(_ detail: KanbanCardDetail) -> some View {
        if !detail.proofHistory.isEmpty {
            section("Earlier runs' proofs", identifier: "kanbanProofHistory") {
                ForEach(Array(detail.proofHistory.enumerated()), id: \.offset) { _, proof in
                    SettingsRow(
                        title: KanbanPresentation.proofLabel(proof),
                        subtitle: [proof.runID.map { "Run \($0)" }, KanbanTime.text(proof.observedAt)].compactMap { $0 }.joined(separator: " · ").nonEmpty,
                        accessibilityIdentifier: "kanbanProof-\(proof.eventID ?? 0)"
                    )
                }
            }
        }
    }

    @ViewBuilder
    func links(_ title: String, _ taskIDs: [String], identifier: String) -> some View {
        if !taskIDs.isEmpty {
            section(title, identifier: identifier) {
                ForEach(taskIDs, id: \.self) { id in
                    SettingsRow.navigate(
                        linkedTitle(id), subtitle: id, accessibilityIdentifier: "\(identifier)-\(id)"
                    ) { openCard(id) }
                }
            }
        }
    }

    private func linkedTitle(_ taskID: String) -> String {
        store.session.cache(board)?.cards.values.first { $0.taskID == taskID }?.title ?? taskID
    }

    @ViewBuilder
    func activity(_ detail: KanbanCardDetail) -> some View {
        let events = store.events(board: board, taskID: taskID)
        if !events.isEmpty {
            let live = KanbanColumn(status: detail.card.status) == .inProgress
            section("Timeline", identifier: "kanbanActivity") {
                ForEach(Array(events.enumerated()), id: \.element.id) { index, event in
                    KanbanTimelineRow(
                        title: KanbanPresentation.eventTitle(event.kind),
                        detail: [event.note, KanbanTime.text(event.createdAt)].compactMap { $0?.nonEmpty }.joined(separator: " · ").nonEmpty,
                        isLive: live && index == 0
                    )
                    .accessibilityIdentifier("kanbanEvent-\(event.eventID)")
                }
            }
        }
    }
}

private struct KanbanTimelineRow: View {
    let title: String
    let detail: String?
    let isLive: Bool

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Circle()
                .fill(isLive ? Color(theme.palette.workingDot) : PalTokens.textTertiary)
                .frame(width: 7, height: 7)
                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 4 }
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                if let detail {
                    Text(detail)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(PalTokens.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, PalMetrics.rowVerticalPadding)
        .accessibilityElement(children: .combine)
    }
}

extension String {
    var nonEmpty: String? { isEmpty ? nil : self }
}

private struct KanbanFactRow<Value: View>: View {
    let title: String
    let identifier: String?
    let value: Value

    @Environment(\.dynamicTypeSize) private var typeSize

    init(_ title: String, identifier: String?, @ViewBuilder value: () -> Value) {
        self.title = title
        self.identifier = identifier
        self.value = value()
    }

    var body: some View {
        let stacked = typeSize.isAccessibilitySize
        let layout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(spacing: 12))
        let row = layout {
            Text(title)
                .hermesText(.rowTitle)
                .foregroundStyle(PalTokens.textPrimary)
            if !stacked { Spacer(minLength: 8) }
            value
                .hermesText(.rowTitle)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(stacked ? .leading : .trailing)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, PalMetrics.rowVerticalPadding)
        .frame(minHeight: PalMetrics.rowMinimumHeight)
        if let identifier {
            row
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier(identifier)
        } else {
            row
        }
    }
}

extension KanbanFactRow where Value == Text {
    init(_ title: String, value: String, identifier: String) {
        self.init(title, identifier: identifier) { Text(value) }
    }
}
