import PalDesign
import SwiftUI

struct ReportPillView: View {
    let thumbnail: Data?
    let report: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(spacing: 10) {
            ReportThumbnail(data: thumbnail, width: ReportMetrics.pillThumbnailWidth, height: ReportMetrics.pillThumbnailHeight)
            Text("Something wrong?")
                .hermesText(.rowTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .lineLimit(1)
            Button("Report", action: report)
                .buttonStyle(ReportButtonStyle(prominent: true))
                .accessibilityIdentifier("reportPillAction")
        }
        .padding(.vertical, 6)
        .padding(.leading, 10)
        .padding(.trailing, 8)
        .reportSurface(Capsule())
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("reportPill")
    }
}

struct ReportCrashPillView: View {
    let skip: () -> Void
    let send: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Pal quit unexpectedly")
                    .hermesText(.rowTitle)
                    .fontWeight(.semibold)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                Text("Send a report so it can be fixed?")
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Button("Skip", action: skip)
                .buttonStyle(ReportButtonStyle(prominent: false))
                .accessibilityIdentifier("reportCrashSkip")
            Button("Send", action: send)
                .buttonStyle(ReportButtonStyle(prominent: true))
                .accessibilityIdentifier("reportCrashSend")
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 16)
        .frame(maxWidth: 520)
        .reportSurface(RoundedRectangle(cornerRadius: 20, style: .continuous))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("reportCrashPill")
    }
}

struct ReportFixedCardView: View {
    let sentence: String
    let actionTitle: String
    let act: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        layout {
            VStack(alignment: .leading, spacing: 2) {
                Text("Your problem is fixed")
                    .hermesText(.rowTitle)
                    .fontWeight(.semibold)
                    .lineLimit(1)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                Text(sentence)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .lineLimit(2)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Button(actionTitle, action: act)
                .buttonStyle(ReportButtonStyle(prominent: true))
                .accessibilityIdentifier("reportFixedAction")
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 16)
        .frame(maxWidth: PlatformVariant.pick(mac: 380, iOS: 560))
        .reportSurface(RoundedRectangle(cornerRadius: 20, style: .continuous))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("reportFixedBanner")
    }

    private var layout: AnyLayout {
        PlatformVariant.pick(mac: AnyLayout(VStackLayout(alignment: .leading, spacing: 10)), iOS: AnyLayout(HStackLayout(spacing: 12)))
    }
}

struct ReportBottomBanner: View {
    @Environment(ReportCenter.self) private var reports: ReportCenter?

    var body: some View {
        if let reports {
            content(reports)
                .padding(.bottom, 8)
                .transition(.move(edge: .bottom).combined(with: .opacity))
                .animation(.snappy(duration: 0.2), value: reports.banner)
        }
    }

    @ViewBuilder
    private func content(_ reports: ReportCenter) -> some View {
        switch reports.banner {
        case .screenshot(let pill)?:
            ReportPillView(thumbnail: pill.thumbnail, report: { reports.openPillReport() })
        case .crash?:
            ReportCrashPillView(skip: { reports.skipCrash() }, send: { Task { await reports.sendCrashReport() } })
        case nil:
            EmptyView()
        }
    }
}

struct ReportFixedOverlay: ViewModifier {
    @Environment(ReportCenter.self) private var reports: ReportCenter?

    func body(content: Content) -> some View {
        content.overlay(alignment: PlatformVariant.pick(mac: .topTrailing, iOS: .top)) {
            if let reports, let fixed = reports.fixedReport {
                ReportFixedCardView(sentence: fixed.sentence, actionTitle: action(reports).title, act: action(reports).run)
                    .padding(.horizontal, 16)
                    .padding(.top, PlatformVariant.pick(mac: 56, iOS: 8))
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(.snappy(duration: 0.2), value: reports?.fixedReport?.key)
    }

    private func action(_ reports: ReportCenter) -> (title: String, run: () -> Void) {
        #if os(macOS)
        reports.updateStaged()
            ? (String(localized: "Reopen Pal"), { reports.restartForFixed() })
            : (String(localized: "View"), { reports.openFixed() })
        #else
        (String(localized: "Update"), { reports.openFixed() })
        #endif
    }
}

extension View {
    func reportFixedOverlay() -> some View { modifier(ReportFixedOverlay()) }
}

private struct ReportSurface<S: InsettableShape>: ViewModifier {
    let shape: S

    @Environment(\.hermesTheme) private var theme

    func body(content: Content) -> some View {
        content
            .background(Color(theme.palette.groupedCard), in: shape)
            .shadow(color: .black.opacity(0.12), radius: 12, y: 3)
    }
}

extension View {
    fileprivate func reportSurface<S: InsettableShape>(_ shape: S) -> some View { modifier(ReportSurface(shape: shape)) }
}
