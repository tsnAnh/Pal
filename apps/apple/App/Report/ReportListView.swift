import PalDesign
import PalReport
import SwiftUI

struct ReportListView: View {
    let center: ReportCenter

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if center.reports.isEmpty {
            VStack(spacing: 8) {
                Text("No reports yet")
                    .hermesText(.sheetTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                Text("Sent reports and fix progress show here.")
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .multilineTextAlignment(.center)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 56)
            .padding(.horizontal, 24)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("reportEmpty")
        } else {
            ReportRows(identifier: "reportList") {
                ForEach(center.reports.sorted { $0.createdAt > $1.createdAt }) { report in
                    ReportListRow(
                        report: report, status: status(of: report),
                        open: { center.showTrack(report.key) },
                        retry: { Task { _ = await center.retryDelivery(report.key) } }
                    )
                }
            }
        }
    }

    private func status(of report: StoredReport) -> String? {
        guard report.delivery.isSent else { return nil }
        let progress = center.progress(for: report)
        if progress.fixedOnDevice { return String(localized: "Fixed") }
        return progress.steps.last { $0.status != .pending }.map { ReportCopy.title($0.step) }
    }
}

private struct ReportListRow: View {
    let report: StoredReport
    let status: String?
    let open: () -> Void
    let retry: () -> Void

    @Environment(\.hermesTheme) private var theme

    private var title: String {
        switch report.delivery {
        case .sent(let number): ReportCopy.trackTitle(number: number)
        case .failed: String(localized: "Not sent")
        case .waiting, .sending: String(localized: "Waiting to send")
        }
    }

    private var canRetry: Bool {
        switch report.delivery {
        case .failed, .waiting: true
        default: false
        }
    }

    var body: some View {
        HStack(spacing: 12) {
            Button(action: open) {
                HStack(alignment: .top, spacing: 12) {
                    VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                        HStack(spacing: 8) {
                            Text(title)
                                .hermesText(.rowTitle)
                                .foregroundStyle(Color(theme.palette.textPrimary))
                            if let status {
                                Text(status)
                                    .hermesText(.rowSubtitle)
                                    .foregroundStyle(Color(theme.palette.workingDot))
                            }
                        }
                        Text(report.sentence)
                            .hermesText(.rowSubtitle)
                            .foregroundStyle(Color(theme.palette.textSecondary))
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Text(report.createdAt, format: .relative(presentation: .named))
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textTertiary))
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if canRetry {
                Button("Send again", action: retry)
                    .glassButtonStyle()
                    .accessibilityIdentifier("reportRowRetry")
            }
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, 10)
        .frame(minHeight: SettingsSurface.rowMinHeight)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("reportRow")
    }
}
