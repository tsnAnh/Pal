import PalChat
import PalDesign
import PalProtocol
import SwiftUI

struct SecureFormRowContent: View {
    let card: SecureFormCard
    let model: ChatModel

    var body: some View {
        if let record = card.record {
            SecureFormRecordCard(record: record, botName: model.bot.displayName)
                .bubbleWidth(.leading)
        } else {
            SecureFormCardView(
                card: card,
                botName: model.bot.displayName,
                botID: model.bot.name,
                botProfile: model.bot.isDefault ? nil : model.bot.name,
                answer: { decision in try await model.answerPermission(card, decision) },
                submit: { submission in try await model.submitSecureForm(card, submission) },
                cancel: { try await model.cancelSecureForm(card) }
            )
            .bubbleWidth(.leading)
        }
    }
}
