import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct PullRequestSymbol: View {
    let standing: PullRequestStanding

    @Environment(\.hermesTheme) private var theme
    @ScaledMetric(wrappedValue: PalTextStyle.rowTitle.size * 1.2, relativeTo: PalTextStyle.rowTitle.textStyle) private var side: CGFloat

    var body: some View {
        mark
            .frame(width: side, height: side)
            .accessibilityHidden(true)
    }

    @ViewBuilder
    private var mark: some View {
        if case .running(let done, let total) = standing {
            ring(fraction: total > 0 ? Double(done) / Double(total) : 0.25)
        } else {
            PalIcon(name, ink: ink)
                .font(.body)
                .imageScale(.large)
        }
    }

    private func ring(fraction: Double) -> some View {
        let width = side * 0.14
        return ZStack {
            Circle().stroke(color.opacity(0.28), lineWidth: width)
            Circle()
                .trim(from: 0, to: fraction)
                .stroke(color, style: StrokeStyle(lineWidth: width, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
        .padding(width / 2)
    }

    private var name: String {
        switch standing {
        case .failed: "xmark.circle.fill"
        case .passed: "checkmark.circle.fill"
        case .draft, .running: "circle.dashed"
        case .unknown: "questionmark.circle"
        case .hidden, .revoked: "lock"
        case .noChecks: "circle"
        case .merged: "arrow.triangle.merge"
        case .closed: "xmark.circle"
        }
    }

    private var ink: PalIconInk {
        switch standing {
        case .failed: .destructive
        case .passed: .success
        case .draft, .closed: .tertiary
        case .unknown, .hidden, .revoked, .noChecks, .running, .merged: .secondary
        }
    }

    private var color: Color {
        Color(ink.resolvedRGB(in: theme.palette) ?? theme.palette.textSecondary)
    }
}

struct PullRequestRowView: View {
    let row: PullRequestRow
    let isSelected: Bool
    let open: () -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        Button(action: open) {
            HStack(alignment: .top, spacing: 12) {
                PullRequestSymbol(standing: row.standing)
                text.frame(maxWidth: .infinity, alignment: .leading)
                if !typeSize.isAccessibilitySize {
                    PalIcon("chevron.forward", ink: .tertiary)
                        .font(.footnote.weight(.semibold))
                        .accessibilityHidden(true)
                }
            }
            .padding(.horizontal, PullRequestLayout.rowInset)
            .padding(.vertical, 12)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .background(isSelected ? PalTokens.selected : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("pullRequestRow-\(row.request.details?.number ?? 0)")
    }

    private var text: some View {
        VStack(alignment: .leading, spacing: 3) {
            if let details = row.request.details {
                Text(verbatim: details.title)
                    .hermesText(.rowTitle)
                    .fontWeight(row.standing.group == .needsYou ? .semibold : .regular)
                    .foregroundStyle(ink)
                    .lineLimit(typeSize.isAccessibilitySize ? 3 : 2)
            }
            Text(PullRequestWording.sentence(row.standing))
                .hermesText(.rowSubtitle)
                .foregroundStyle(ink)
                .fixedSize(horizontal: false, vertical: true)
            quiet
        }
        .multilineTextAlignment(.leading)
    }

    @ViewBuilder
    private var quiet: some View {
        if let details = row.request.details {
            let layout = typeSize.isAccessibilitySize
                ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0))
                : AnyLayout(HStackLayout(spacing: 4))
            layout {
                Text(verbatim: details.shortRepository)
                    .lineLimit(typeSize.isAccessibilitySize ? nil : 1)
                Text(verbatim: PullRequestWording.number(details.number))
                    .fixedSize()
            }
            .hermesText(.rowSubtitle)
            .foregroundStyle(Color(theme.palette.textTertiary))
        } else {
            Text(verbatim: row.request.url)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textTertiary))
                .lineLimit(1)
                .truncationMode(.middle)
        }
    }

    private var ink: Color {
        Color(row.standing.group == .done ? theme.palette.textSecondary : theme.palette.textPrimary)
    }
}

enum PullRequestLayout {
    static let rowInset: CGFloat = 16
    static let maxWidth: CGFloat = 520
    static let textInset = rowInset + 12 + PalTextStyle.rowTitle.size * 1.2
}
