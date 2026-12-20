import PalDesign
import PalKanban
import PalTransport
import SwiftUI

struct KanbanChip: View {
    let text: String
    var symbol: String?
    var tone: Color = .secondary
    var size: KanbanChipSize = .tile

    var body: some View {
        HStack(spacing: size.spacing) {
            if let symbol { PalIcon(symbol, ink: .custom(tone)).font(.system(size.iconStyle, weight: .semibold)) }
            Text(text).lineLimit(1)
        }
        .hermesText(size.textStyle)
        .fontWeight(.medium)
        .foregroundStyle(tone)
        .kanbanChipFrame(size)
        .background(tone.opacity(0.14), in: Capsule())
    }
}

struct KanbanBadges: View {
    let row: KanbanCardRow

    var body: some View {
        if hasBadges {
            KanbanFlow(spacing: 8) {
                if let ref = row.ref { KanbanRefChip(ref: ref) }
                if let kind = row.card.blockKind, !kind.isEmpty {
                    KanbanChip(text: kind, symbol: "exclamationmark.circle", tone: .red, size: .header)
                }
                if let pullRequest = row.pullRequest { KanbanPullRequestChip(pullRequest: pullRequest, showsState: true, size: .header) }
                if let proof { KanbanChip(text: proof.text, symbol: proof.symbol, tone: proof.tone, size: .header) }
            }
        }
    }

    private var hasBadges: Bool {
        row.ref != nil || !(row.card.blockKind ?? "").isEmpty || row.pullRequest != nil || proof != nil
    }

    private struct Proof {
        let text: String
        let symbol: String
        let tone: Color
    }

    private var proof: Proof? {
        if let outcome = row.detail?.outcomeVerification, outcome.state == .verified {
            if outcome.verification == .independent {
                return Proof(text: String(localized: "Verified"), symbol: "checkmark.seal", tone: .green)
            }
            return Proof(text: String(localized: "Attested"), symbol: "checkmark.seal", tone: .secondary)
        }
        guard row.card.governed else { return nil }
        return Proof(text: String(localized: "Contract"), symbol: "doc.text", tone: .secondary)
    }
}

struct KanbanRoster: Sendable, Equatable {
    var names = KanbanBots()
    var specs: [String: BotAvatarSpec] = [:]

    func spec(_ handle: String) -> BotAvatarSpec {
        specs[handle] ?? BotAvatarSpec(name: handle, uiMeta: nil)
    }
}

extension EnvironmentValues {
    @Entry var kanbanRoster = KanbanRoster()
}

extension View {
    func kanbanGlass<S: Shape>(_ shape: S) -> some View {
        modifier(KanbanGlass(shape: shape))
    }
}

private struct KanbanGlass<S: Shape>: ViewModifier {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    let shape: S

    func body(content: Content) -> some View {
        if reduceTransparency {
            content
                .background(PalTokens.sidebar, in: shape)
                .overlay(shape.stroke(PalTokens.borderStrong, lineWidth: 0.5))
        } else {
            content.palGlass(shape, interactive: false)
        }
    }
}

struct KanbanAssignee: View {
    let handle: String?
    var size: CGFloat = 20

    @Environment(\.kanbanRoster) private var roster

    var body: some View {
        if let handle, let name = roster.names.name(for: handle) {
            HStack(spacing: 6) {
                BotAvatarView(spec: roster.spec(handle), size: size, animated: false)
                    .frame(width: size, height: size)
                Text(name).lineLimit(1)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("kanbanAssignee-\(handle)")
        }
    }
}

struct KanbanPullRequestChip: View {
    let pullRequest: KanbanPullRequest
    var showsState = false
    var size: KanbanChipSize = .tile

    @Environment(\.hermesTheme) private var theme

    private var tone: Color {
        switch pullRequest.state {
        case .open: .green
        case .merged: .purple
        case .checksFailing: Color(theme.palette.destructive)
        }
    }

    private var symbol: String {
        switch pullRequest.state {
        case .open: "arrow.triangle.pull"
        case .merged: "arrow.triangle.merge"
        case .checksFailing: "xmark.circle"
        }
    }

    var body: some View {
        HStack(spacing: size.spacing) {
            PalIcon(symbol, ink: .custom(tone)).font(.system(size.iconStyle, weight: .semibold))
            Text(showsState ? "\(pullRequest.numberText) \(pullRequest.stateTitle)" : pullRequest.numberText).lineLimit(1)
        }
        .hermesText(size.textStyle)
        .fontWeight(.semibold)
        .foregroundStyle(tone)
        .kanbanChipFrame(size, tileHeight: 20)
        .background(tone.opacity(0.14), in: Capsule())
        .overlay(Capsule().strokeBorder(tone.opacity(0.35), lineWidth: 0.5))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(pullRequest.spokenLabel))
        .accessibilityIdentifier("kanbanPullRequest")
    }
}

extension KanbanPullRequest {
    var stateTitle: String {
        switch state {
        case .open: String(localized: "Open")
        case .merged: String(localized: "Merged")
        case .checksFailing: String(localized: "Checks failing")
        }
    }

    var numberText: String {
        number.map { "#\($0)" } ?? String(localized: "PR")
    }

    var spokenLabel: String {
        String(localized: "Pull request \(numberText), \(stateTitle)")
    }
}

struct KanbanTile: View {
    let row: KanbanCardRow
    let isSelected: Bool
    let action: () -> Void

    @Environment(\.kanbanRoster) private var roster

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 8) {
                Text(row.displayTitle)
                    .font(.ramp(iOS: .subheadline, mac: .body, weight: .semibold))
                    .foregroundStyle(row.column == .done ? PalTokens.textSecondary : PalTokens.textPrimary)
                    .multilineTextAlignment(.leading)
                    .lineLimit(2)
                    .frame(maxWidth: .infinity, alignment: .leading)
                HStack(spacing: 6) {
                    KanbanAssignee(handle: row.bot, size: 16)
                    Spacer(minLength: 4)
                    KanbanAge(row: row)
                }
                .font(.ramp(iOS: .footnote, mac: .subheadline))
                .foregroundStyle(PalTokens.textSecondary)
                KanbanStatusBadge(row: row)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(PalTokens.elevated, in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous)
                    .strokeBorder(isSelected ? PalTokens.textPrimary : PalTokens.borderStrong, lineWidth: isSelected ? 2 : 0.5)
            }
            .contentShape(RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(KanbanCardSpeech.label(row, roster: roster)))
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("kanbanCard-\(row.card.taskID)")
    }
}

struct KanbanAge: View {
    let row: KanbanCardRow

    var body: some View {
        if let age = KanbanPresentation.age(since: KanbanPresentation.ageSource(row.card), now: .now) {
            Text(age).monospacedDigit().lineLimit(1)
        }
    }
}

struct KanbanStatusBadge: View {
    let row: KanbanCardRow

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if let pullRequest = row.pullRequest {
            KanbanPullRequestChip(pullRequest: pullRequest)
        } else if row.column == .blocked, let kind = row.card.blockKind, !kind.isEmpty {
            KanbanChip(text: kind, symbol: "exclamationmark.circle", tone: Color(theme.palette.destructive))
        } else if row.column == .inProgress {
            HStack(spacing: 4) {
                Circle().fill(Color(theme.palette.workingDot)).frame(width: 6, height: 6)
                Text("Running").lineLimit(1)
            }
            .hermesText(.footnoteCaption)
            .foregroundStyle(PalTokens.textSecondary)
            .kanbanChipFrame(.tile)
            .background(PalTokens.chipFill, in: Capsule())
        } else if row.evidenceCount > 0 {
            KanbanChip(text: String(localized: "\(row.evidenceCount) evidence"))
        }
    }
}

enum KanbanCardSpeech {
    static func label(_ row: KanbanCardRow, roster: KanbanRoster) -> String {
        var parts = [row.displayTitle]
        if let ref = row.ref { parts.append(ref) }
        if let name = roster.names.name(for: row.bot) { parts.append(name) }
        parts.append(KanbanPresentation.statusTitle(row.card.status))
        if let pullRequest = row.pullRequest { parts.append(pullRequest.spokenLabel) }
        if let age = KanbanPresentation.age(since: KanbanPresentation.ageSource(row.card), now: .now) { parts.append(age) }
        return parts.joined(separator: ", ")
    }
}

struct KanbanColumns: View {
    let layout: KanbanBoardLayout
    let selected: String?
    let open: (String) -> Void

    var body: some View {
        GeometryReader { proxy in
            let inset = PalMetrics.screenMargin
            let count = CGFloat(max(layout.columns.count, 1))
            let fit = (proxy.size.width - inset * 2 - (count - 1) * KanbanBoardMetrics.columnGap) / count
            ScrollView(.horizontal) {
                HStack(alignment: .top, spacing: KanbanBoardMetrics.columnGap) {
                    ForEach(layout.columns) { column in
                        KanbanColumnView(layout: column, selected: selected, width: max(fit, KanbanBoardMetrics.columnMinWidth), open: open)
                    }
                }
                .padding(.horizontal, inset)
                .frame(minHeight: proxy.size.height, alignment: .top)
            }
            .scrollIndicators(.hidden)
        }
    }
}

struct KanbanColumnView: View {
    let layout: KanbanColumnLayout
    let selected: String?
    let width: CGFloat
    let open: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Text(layout.column.title)
                    .font(.ramp(iOS: .footnote, mac: .subheadline, weight: .semibold))
                    .foregroundStyle(PalTokens.textSecondary)
                Text("\(layout.rows.count)")
                    .font(.ramp(iOS: .footnote, mac: .subheadline).monospacedDigit())
                    .foregroundStyle(PalTokens.textTertiary)
            }
            .padding(.horizontal, 4)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("kanbanColumnHeader-\(layout.column.id)")
            ScrollView {
                LazyVStack(spacing: 8) {
                    ForEach(layout.rows) { row in
                        KanbanTile(row: row, isSelected: selected == row.card.taskID) { open(row.card.taskID) }
                    }
                    if layout.rows.isEmpty { empty }
                }
                .padding(.bottom, 12)
            }
            .scrollIndicators(.hidden)
        }
        .frame(width: width)
        .frame(maxHeight: .infinity, alignment: .top)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("kanbanColumn-\(layout.column.id)")
    }

    private var empty: some View {
        Group {
            if layout.total == 0 { Text("No cards") } else { Text("No matches") }
        }
        .font(.ramp(iOS: .footnote, mac: .subheadline))
        .foregroundStyle(PalTokens.textTertiary)
        .frame(maxWidth: .infinity, minHeight: 60)
        .overlay {
            RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous)
                .strokeBorder(PalTokens.borderStrong, style: StrokeStyle(lineWidth: 1, dash: [4, 3]))
        }
    }
}
