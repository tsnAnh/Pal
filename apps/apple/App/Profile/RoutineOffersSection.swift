import PalBotProfile
import PalDesign
import SwiftUI

struct RoutineOffersSection: View {
    let model: RoutinesModel
    let introducesRoutines: Bool

    var body: some View {
        let cards = model.offers.openCards
        if !cards.isEmpty {
            SectionCaption(String(localized: "Offers"), accessibilityIdentifier: "routineOffersCaption")
                .padding(.bottom, PalMetrics.captionToCardGap)
            GroupedCard(accessibilityIdentifier: "routineOffersCard") {
                ForEach(cards) { card in
                    RoutineOfferSettingsRow(card: card, botName: model.botDisplayName, actions: RoutineOfferActions(
                        choose: { choice in Task { await model.answerOffer(choice, card) } },
                        toggleDetails: { model.offers.toggleDetails(card.id) }
                    ))
                }
            }
            .environment(\.groupedCardDividers, true)
            .padding(.bottom, PalMetrics.cardGap)
            if introducesRoutines {
                SectionCaption(String(localized: "Your routines"), accessibilityIdentifier: "routinesCaption")
                    .padding(.bottom, PalMetrics.captionToCardGap)
            }
        }
    }
}

private struct RoutineOfferSettingsRow: View {
    let card: RoutineOfferCard
    let botName: String
    let actions: RoutineOfferActions

    @Environment(\.hermesTheme) private var theme

    private var offer: RoutineOffer { card.offer }
    private var identifier: String { "routineOfferRow-\(card.id)" }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text(verbatim: offer.title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .fixedSize(horizontal: false, vertical: true)
                if !offer.when.isEmpty { caption(offer.when) }
                if !offer.sendsTo.isEmpty { caption(RoutineOfferWording.place(offer.sendsTo)) }
            }
            .accessibilityElement(children: .combine)
            if card.isExpanded { RoutineOfferTask(text: offer.task) }
            if case .failed(let failure) = card.phase {
                RoutineOfferError(failure: failure, botName: botName, identifier: "\(identifier)-error")
            }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) {
                    details
                    Spacer(minLength: 8)
                    buttons
                }
                VStack(alignment: .leading, spacing: 8) {
                    details
                    buttons.frame(maxWidth: .infinity, alignment: .trailing)
                }
            }
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, RoutinesMetrics.rowVerticalPadding)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }

    private func caption(_ text: String) -> some View {
        Text(verbatim: text)
            .hermesText(.rowSubtitle)
            .foregroundStyle(Color(theme.palette.textSecondary))
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private var details: some View {
        if !offer.task.isEmpty {
            RoutineOfferDetailsButton(
                isExpanded: card.isExpanded, font: PalTextStyle.rowSubtitle.font, identifier: "\(identifier)-details", toggle: actions.toggleDetails
            )
            .fixedSize()
        }
    }

    private var buttons: some View {
        RoutineOfferButtons(phase: card.phase, title: offer.title, addLabel: "Add", choose: actions.choose, identifier: identifier)
    }
}

struct RoutineOffersSwitch: View {
    let model: RoutinesModel

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if let isOn = model.offers.isEnabled {
            GroupedCard(accessibilityIdentifier: "routineOffersSwitchCard") {
                HStack(spacing: 12) {
                    Text("Let this bot offer routines")
                        .hermesText(.rowTitle)
                        .foregroundStyle(Color(theme.palette.textPrimary))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityHidden(true)
                    Toggle("Let this bot offer routines", isOn: Binding(
                        get: { isOn },
                        set: { enabled in Task { await model.setOffersEnabled(enabled) } }
                    ))
                    .labelsHidden()
                    .palSwitch()
                    .disabled(model.offers.isSwitching)
                    .accessibilityIdentifier("routineOffersToggle")
                }
                .padding(.horizontal, PalMetrics.rowInset)
                .frame(minHeight: PalMetrics.insetGroupRowHeight)
            }
            .padding(.top, PalMetrics.cardGap)
            CardFootnote(
                String(localized: "This bot can suggest one. Nothing runs until you add it."), accessibilityIdentifier: "routineOffersFootnote"
            )
            .padding(.top, PalMetrics.captionToCardGap)
        }
    }
}
