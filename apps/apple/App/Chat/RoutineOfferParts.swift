import PalBotProfile
import PalDesign
import SwiftUI

struct RoutineOfferActions {
    let choose: (RoutineOfferChoice) -> Void
    let toggleDetails: () -> Void
}

struct RoutineOfferDetailsButton: View {
    let isExpanded: Bool
    let font: Font
    let identifier: String
    let toggle: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        Button(action: toggle) {
            HStack(spacing: 5) {
                Text(isExpanded ? "Hide details" : "Show details").font(font)
                PalIcon(isExpanded ? "chevron.up" : "chevron.down", ink: .secondary)
                    .font(.caption2.weight(.semibold))
                    .accessibilityHidden(true)
            }
            .foregroundStyle(Color(theme.palette.textSecondary))
            .minimumHitTarget(visual: PalTypeRamp.size(of: .body))
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }
}

struct RoutineOfferTask: View {
    let text: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        Text(verbatim: text)
            .font(RoutineOfferStyle.detail)
            .foregroundStyle(Color(theme.palette.textPrimary))
            .bubbleTextSelection()
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(12)
            .background(Color(theme.palette.chipFill), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }
}

struct RoutineOfferError: View {
    let failure: RoutineOfferFailure
    let botName: String
    let identifier: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let message = RoutineOfferWording.failure(failure, bot: botName)
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            PalIcon("exclamationmark.triangle", ink: .destructive).accessibilityHidden(true)
            Text(verbatim: message)
                .foregroundStyle(Color(theme.palette.destructive))
                .fixedSize(horizontal: false, vertical: true)
        }
        .hermesText(.rowSubtitle)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(identifier)
        .onChange(of: message, initial: true) { _, text in AccessibilityNotification.Announcement(text).post() }
    }
}

struct RoutineOfferButtons: View {
    let phase: RoutineOfferCard.Phase
    let title: String
    let addLabel: LocalizedStringKey
    let choose: (RoutineOfferChoice) -> Void
    let identifier: String

    private var isSending: Bool { if case .sending = phase { true } else { false } }

    private var isFinal: Bool {
        switch phase {
        case .failed(.timePassed), .failed(.impossible): true
        default: false
        }
    }

    private var primaryLabel: LocalizedStringKey {
        switch phase {
        case .failed(.offline), .failed(.busy): "Try again"
        default: addLabel
        }
    }

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: PalMetrics.chipSpacing) { buttons }.fixedSize()
            VStack(alignment: .trailing, spacing: PalMetrics.chipSpacing) { buttons }
        }
    }

    @ViewBuilder
    private var buttons: some View {
        Button(isFinal ? "Dismiss" : "Not now") { choose(.decline) }
            .glassButtonStyle()
            .disabled(isSending)
            .accessibilityHint(Text(verbatim: title))
            .accessibilityIdentifier("\(identifier)-decline")
        if !isFinal {
            Button { choose(.add) } label: {
                ZStack {
                    Text(primaryLabel).opacity(phase == .sending(.add) ? 0 : 1)
                    if phase == .sending(.add) {
                        ProgressView().controlSize(.small).accessibilityLabel(Text("Adding"))
                    }
                }
            }
            .glassButtonStyle(prominent: phase != .sending(.add))
            .disabled(isSending)
            .accessibilityHint(Text(verbatim: title))
            .accessibilityIdentifier("\(identifier)-add")
        }
    }
}

enum RoutineOfferStyle {
    static let detail = Font.ramp(iOS: .subheadline, mac: .body)
    static let wholeTaskLimit = 150

    static func showsWholeTask(_ task: String) -> Bool {
        #if os(macOS)
        task.count < wholeTaskLimit
        #else
        false
        #endif
    }
}
