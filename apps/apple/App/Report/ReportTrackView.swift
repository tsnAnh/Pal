import PalDesign
import PalReport
import SwiftUI

struct ReportTrackView: View {
    let center: ReportCenter
    let key: String

    var body: some View {
        if let report = center.reports.first(where: { $0.key == key }) {
            ReportTrackContent(
                report: report, progress: center.progress(for: report), close: { center.sheet = nil },
                retry: { Task { _ = await center.retryDelivery(key) } }
            )
        } else {
            Color.clear.task { center.sheet = nil }
        }
    }
}

struct ReportTrackContent: View {
    let report: StoredReport
    let progress: ReportProgress
    let close: () -> Void
    let retry: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        SheetChrome(
            title: ReportCopy.trackTitle(number: report.delivery.number), surface: .soft, accessibilityIdentifier: "reportTrack",
            leadingAccessibilityIdentifier: "reportTrackClose", leadingText: String(localized: "Close"), onLeading: close,
            content: {
                ReportScroll {
                    undelivered
                    if let workaround = progress.workaround, !workaround.isEmpty {
                        ReportNote(identifier: "reportWorkaround", lead: String(localized: "Workaround:") + " ", text: workaround)
                    }
                    ReportCard(identifier: "reportSteps") {
                        VStack(alignment: .leading, spacing: 14) {
                            ForEach(progress.steps, id: \.step) { line in ReportStepRow(line: line) }
                        }
                        .padding(.horizontal, SettingsSurface.rowInset)
                        .padding(.vertical, 12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    ReportCard(identifier: "reportSummary") {
                        VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                            Text(report.sentence)
                                .hermesText(.rowTitle)
                                .foregroundStyle(Color(theme.palette.textPrimary))
                                .fixedSize(horizontal: false, vertical: true)
                            Text("\(report.device), \(report.appVersion) (\(report.build))")
                                .hermesText(.rowSubtitle)
                                .foregroundStyle(Color(theme.palette.textSecondary))
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, SettingsSurface.rowInset)
                        .padding(.vertical, 12)
                    }
                }
                .reportBottomBar(actions)
            }
        )
    }

    @ViewBuilder
    private var undelivered: some View {
        switch report.delivery {
        case .waiting, .sending:
            ReportNote(identifier: "reportOfflineNote", text: ReportCopy.offlineNote)
        case .failed(let reason):
            let failure = ReportCopy.failure(reason)
            ReportNote(identifier: "reportErrorNote", lead: failure.lead, leadIsAlert: true, text: failure.rest)
        case .sent:
            EmptyView()
        }
    }

    private var actions: [ReportAction] {
        guard case .failed = report.delivery else { return [] }
        return [ReportAction(title: String(localized: "Send again"), identifier: "reportRetry", prominent: true, run: retry)]
    }
}

private struct ReportStepRow: View {
    let line: ReportProgress.Line

    @Environment(\.hermesTheme) private var theme

    private var green: Color { Color(theme.palette.workingDot) }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            marker.padding(.top, 5)
            VStack(alignment: .leading, spacing: 1) {
                Text(ReportCopy.title(line.step))
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(line.status == .pending ? theme.palette.textTertiary : theme.palette.textPrimary))
                if let detail = ReportCopy.detail(line) {
                    Text(detail)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                }
            }
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var marker: some View {
        switch line.status {
        case .done: Circle().fill(green).frame(width: 11, height: 11)
        case .current: Circle().strokeBorder(green, lineWidth: 2).frame(width: 11, height: 11)
        case .pending: Circle().strokeBorder(Color(theme.palette.textTertiary), lineWidth: 2).frame(width: 11, height: 11)
        }
    }
}
