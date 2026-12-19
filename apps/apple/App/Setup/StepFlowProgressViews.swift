import PalConnect
import PalDesign
import SwiftUI

struct StepFlowSegments: View {
    let engine: StepFlowEngine
    let layout: StepFlowLayout

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 4) {
                ForEach(engine.checklist) { row in segment(row) }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text([engine.positionLabel, engine.automaticStepsNote].compactMap { $0 }.joined(separator: ". ")))
            .accessibilityIdentifier("stepFlowSegments")
            Text(engine.positionLabel)
                .font(.caption)
                .foregroundStyle(PalTokens.textSecondary)
                .accessibilityIdentifier("stepFlowPosition")
            if let note = engine.automaticStepsNote {
                Text(note)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textTertiary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityHidden(true)
            }
        }
        .padding(.horizontal, layout == .stepper ? StepperMetrics.contentMargin : PalMetrics.screenMargin)
        .padding(.bottom, layout == .stepper ? 0 : PalMetrics.captionToCardGap)
    }

    private func segment(_ row: StepFlowEngine.Row) -> some View {
        Capsule()
            .fill(fill(row.state))
            .overlay {
                if row.isAutomatic {
                    Capsule().strokeBorder(PalTokens.textTertiary, style: StrokeStyle(lineWidth: 1, dash: [3, 2]))
                }
            }
            .frame(height: 4)
    }

    private func fill(_ state: StepFlowEngine.RowState) -> Color {
        switch state {
        case .done, .current: PalTokens.textPrimary
        case .upcoming: PalTokens.control
        }
    }
}

struct StepFlowChecklist: View {
    let engine: StepFlowEngine
    let savedNote: String?

    var body: some View {
        MacOverflowScroll {
            VStack(alignment: .leading, spacing: 2) {
                ForEach(engine.checklist) { row in checklistRow(row) }
                if let savedNote {
                    Text(savedNote)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(PalTokens.textTertiary)
                        .padding(.top, PalMetrics.screenMargin)
                        .padding(.horizontal, 8)
                        .accessibilityIdentifier("stepFlowSavedNote")
                }
                Spacer(minLength: 0)
            }
            .padding(PalMetrics.screenMargin)
        }
        .frame(width: 196)
        .frame(maxHeight: .infinity, alignment: .top)
        .background(PalTokens.sidebar)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("stepFlowChecklist")
    }

    private func checklistRow(_ row: StepFlowEngine.Row) -> some View {
        HStack(spacing: 9) {
            marker(row)
            VStack(alignment: .leading, spacing: 0) {
                Text(row.title)
                    .hermesText(.rowSubtitle)
                    .fontWeight(row.state == .current ? .semibold : .regular)
                    .foregroundStyle(row.state == .upcoming ? PalTokens.textTertiary : row.state == .done ? PalTokens.textSecondary : PalTokens.textPrimary)
                    .lineLimit(2)
                if row.isAutomatic {
                    Text("Pal does this")
                        .font(.ramp(iOS: .caption, mac: .subheadline))
                        .foregroundStyle(PalTokens.textTertiary)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(8)
        .background(row.state == .current ? PalTokens.selected : Color.clear, in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("stepFlowRow-\(row.id)")
    }

    private func marker(_ row: StepFlowEngine.Row) -> some View {
        ZStack {
            Circle()
                .fill(row.state == .done ? PalTokens.inverseFill : Color.clear)
                .overlay {
                    Circle().strokeBorder(
                        row.state == .done ? PalTokens.inverseFill : row.state == .current ? PalTokens.textPrimary : PalTokens.borderStrong,
                        style: StrokeStyle(lineWidth: 1.5, dash: row.isAutomatic ? [3, 2] : [])
                    )
                }
            if row.state == .done {
                PalIcon("checkmark", ink: .onInverseFill).font(.ramp(iOS: .caption2, mac: .caption, weight: .bold))
            } else {
                Text("\(row.number)")
                    .font(.ramp(iOS: .caption, mac: .subheadline))
                    .foregroundStyle(row.state == .current ? PalTokens.textPrimary : PalTokens.textTertiary)
            }
        }
        .frame(width: 20, height: 20)
        .accessibilityHidden(true)
    }
}

struct StepFlowCalmCopy {
    enum Mark {
        case spinner
        case success
        case pending
    }

    let mark: Mark
    let title: String
    let body: String
}

struct StepFlowCalmView: View {
    let copy: StepFlowCalmCopy

    private var identifier: String {
        switch copy.mark {
        case .spinner: "stepFlowWaiting"
        case .success: "stepFlowSuccess"
        case .pending: "stepFlowPending"
        }
    }

    var body: some View {
        ViewThatFits(in: .vertical) {
            stack
            ScrollView { stack.frame(maxWidth: .infinity) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }

    private var stack: some View {
        VStack(spacing: 14) {
            switch copy.mark {
            case .spinner:
                ProgressView().controlSize(.extraLarge)
            case .success:
                StepFlowSuccessMark()
            case .pending:
                PalIcon("clock", ink: .secondary)
                    .font(.ramp(iOS: .title2, mac: .largeTitle))
                    .frame(width: 54, height: 54)
                    .background(PalTokens.control, in: Circle())
                    .accessibilityHidden(true)
            }
            Text(copy.title)
                .font(.title2.weight(.bold))
                .foregroundStyle(PalTokens.textPrimary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("stepFlowCalmTitle")
            if !copy.body.isEmpty {
                Text(copy.body)
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textSecondary)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("stepFlowCalmBody")
            }
        }
        .frame(maxWidth: 420)
        .padding(PalMetrics.screenMargin)
    }
}

struct SetupChrome<Content: View>: View {
    let title: String
    let accessibilityIdentifier: String
    let closeIdentifier: String
    let close: () -> Void
    private let content: Content

    @Environment(\.sheetChromeHostedInNavigation) private var pushed

    init(
        title: String, app: ConnectApp? = nil, progress: StepFlowEngine? = nil, accessibilityIdentifier: String,
        closeIdentifier: String = "stepFlowClose", close: @escaping () -> Void, @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.accessibilityIdentifier = accessibilityIdentifier
        self.closeIdentifier = closeIdentifier
        self.close = close
        self.content = content()
    }

    var body: some View {
        SheetChrome(
            title: title,
            leading: pushed ? .back : .close,
            accessibilityIdentifier: accessibilityIdentifier,
            leadingAccessibilityIdentifier: pushed ? "stepFlowBack" : closeIdentifier,
            onLeading: close,
            content: { content }
        )
    }
}

private struct StepFlowSuccessMark: View {
    @Environment(\.hermesTheme) private var theme
    @ScaledMetric(relativeTo: .title) private var diameter: CGFloat = StepFlowSuccessMark.baseDiameter

    #if os(macOS)
    private static let baseDiameter: CGFloat = 56
    #else
    private static let baseDiameter: CGFloat = 72
    #endif

    var body: some View {
        PalIcon("checkmark", ink: .success)
            .font(.ramp(iOS: .title, mac: .title, weight: .semibold))
            .frame(width: diameter, height: diameter)
            .background(Color(theme.palette.workingDot).opacity(0.16), in: Circle())
            .accessibilityHidden(true)
    }
}
