import Foundation
import PalProtocol

extension Transcript {
    static let ownerCardTools: Set<String> = ["clarify", ConnectionCard.toolName]

    mutating func addCard(_ prompt: PendingPrompt) {
        let id = "prompt:\(prompt.promptID)"
        guard !items.contains(where: { $0.id == id }) else { return }
        releaseInterim(keep: true)
        switch prompt.kind {
        case .clarify:
            items.append(TranscriptItem(id: id, content: .clarify(PromptCard(prompt: prompt))))
        case .approval:
            guard let form = prompt.ownerForm() else {
                ignoredPromptIDs.insert(prompt.promptID)
                return
            }
            items.append(TranscriptItem(id: id, content: .clarify(PromptCard(prompt: form))))
        case .form:
            guard let request = prompt.secureForm else {
                ignoredPromptIDs.insert(prompt.promptID)
                return
            }
            let card = SecureFormCard(promptID: prompt.promptID, executionGeneration: prompt.executionGeneration, request: request)
            items.append(TranscriptItem(id: id, content: .secureForm(card)))
        }
    }

    public mutating func noteFormProvided(promptID: String, fieldIDs: Set<String>) {
        guard let index = items.firstIndex(where: { $0.id == "prompt:\(promptID)" }),
              var card = items[index].secureFormCard, card.outcome == nil
        else { return }
        card.providedFieldIDs = fieldIDs
        items[index].content = .secureForm(card)
    }
}
