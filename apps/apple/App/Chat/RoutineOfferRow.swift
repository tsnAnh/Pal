import PalBotProfile
import PalDesign
import SwiftUI

struct RoutineOfferRow: View {
    let card: RoutineOfferCard
    let model: ChatModel

    @Environment(\.openRoutine) private var openRoutine

    var body: some View {
        let offers = model.offerFeed.model
        if card.isOpen {
            RoutineOfferCardView(card: card, botName: model.bot.displayName, actions: RoutineOfferActions(
                choose: { choice in Task { await offers.answer(choice, card.id) } },
                toggleDetails: { offers.toggleDetails(card.id) }
            ))
            .bubbleWidth(.leading)
        } else {
            RoutineOfferQuietLine(card: card, botName: model.bot.displayName) { openRoutine(card.offer.jobID) }
                .chatRowFrame(for: .bot)
        }
    }
}

struct RoutineOfferCardView: View {
    let card: RoutineOfferCard
    let botName: String
    let actions: RoutineOfferActions

    @Environment(\.hermesTheme) private var theme
    @ScaledMetric(relativeTo: .subheadline) private var iconWidth: CGFloat = 18

    private var offer: RoutineOffer { card.offer }
    private var identifier: String { "routineOffer-\(card.id)" }
    private var showsWholeTask: Bool { RoutineOfferStyle.showsWholeTask(offer.task) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 6) {
                Text(verbatim: offer.title)
                    .font(.headline)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !offer.when.isEmpty { fact("clock", offer.when) }
                if !offer.sendsTo.isEmpty { fact("bubble.left", RoutineOfferWording.place(offer.sendsTo)) }
            }
            if !offer.task.isEmpty { task }
            if case .failed(let failure) = card.phase {
                RoutineOfferError(failure: failure, botName: botName, identifier: "\(identifier)-error")
            }
            RoutineOfferButtons(
                phase: card.phase, title: offer.title, addLabel: "Add routine", choose: actions.choose, identifier: identifier
            )
            .frame(maxWidth: .infinity, alignment: .trailing)
        }
        .clarifySurface()
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text("Routine offer"))
        .accessibilityIdentifier(identifier)
    }

    private func fact(_ symbol: String, _ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            PalIcon(symbol, ink: .secondary).frame(width: iconWidth).accessibilityHidden(true)
            Text(verbatim: text)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .fixedSize(horizontal: false, vertical: true)
        }
        .font(RoutineOfferStyle.detail)
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var task: some View {
        if card.isExpanded {
            RoutineOfferTask(text: offer.task)
        } else {
            Text(verbatim: offer.task)
                .font(RoutineOfferStyle.detail)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .lineLimit(showsWholeTask ? nil : 2)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !showsWholeTask {
            RoutineOfferDetailsButton(
                isExpanded: card.isExpanded, font: RoutineOfferStyle.detail, identifier: "\(identifier)-details", toggle: actions.toggleDetails
            )
        }
    }
}

struct RoutineOfferQuietLine: View {
    let card: RoutineOfferCard
    let botName: String
    let view: () -> Void

    @Environment(\.hermesTheme) private var theme

    private var isAdded: Bool { if case .added = card.phase { true } else { false } }

    private var symbol: String {
        switch card.phase {
        case .added(isScheduled: true): "checkmark.circle"
        case .added(isScheduled: false): "exclamationmark.triangle"
        case .declined: "minus.circle"
        case .ended, .waiting, .sending, .failed: "clock"
        }
    }

    private var text: String {
        switch card.phase {
        case .added(isScheduled: true): RoutineOfferWording.added(card.offer)
        case .added(isScheduled: false): RoutineOfferWording.unscheduled(card.offer.title)
        case .declined: RoutineOfferWording.declined(card.offer.title)
        case .ended, .waiting, .sending, .failed: RoutineOfferWording.ended(bot: botName)
        }
    }

    var body: some View {
        HStack(spacing: 8) {
            HStack(spacing: 8) {
                PalIcon(symbol, ink: .secondary).font(.ramp(iOS: .subheadline, mac: .body)).accessibilityHidden(true)
                Text(verbatim: text)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("routineOffer-\(card.id)-settled")
            if isAdded { viewButton }
        }
        .frame(minHeight: PlatformVariant.pick(mac: PalMetrics.chipCompactHeight, iOS: ChatMetrics.minimumHitTarget))
    }

    private var viewButton: some View {
        Button(action: view) { Text("View").fontWeight(PlatformVariant.pick(mac: .regular, iOS: .semibold)) }
            .iOSOnly { button in
                button
                    .buttonStyle(.plain)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .frame(minWidth: ChatMetrics.minimumHitTarget, minHeight: ChatMetrics.minimumHitTarget)
                    .contentShape(Rectangle())
            }
            .macOnly { $0.glassButtonStyle() }
            .accessibilityLabel(Text("View \(card.offer.title) in Routines"))
            .accessibilityIdentifier("routineOffer-\(card.id)-view")
    }
}
