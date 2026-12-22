import Foundation
import PalProtocol

extension Transcript {
    static let ownerCardTools: Set<String> = ["clarify", ConnectionCard.toolName]

    mutating func addCard(_ prompt: PendingPrompt) {
        let id = "prompt:\(prompt.promptID)"
        if let index = items.firstIndex(where: { $0.id == id }) {
            if case .clarify(let card) = items[index].content, card.isSettled { items[index].content = .clarify(PromptCard(prompt: card.prompt)) }
            return
        }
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

    static func answeredItems(toolID: String, records: [ClarifyRecord], timestamp: Date? = nil) -> [TranscriptItem] {
        records.enumerated().map { index, record in
            TranscriptItem(id: "tool:\(toolID)#\(index)", content: .clarifyAnswered(record), timestamp: timestamp)
        }
    }

    mutating func recordAnswers(toolID: String, records: [ClarifyRecord]) {
        let answered = Self.answeredItems(toolID: toolID, records: records)
        guard !items.contains(where: { $0.id == answered.first?.id }) else { return }
        if let first = answered.first, let card = clarifyCardIndex(answeredBy: records, callID: toolID) {
            supersededCards[items[card].id] = first.id
            items.replaceSubrange(card...card, with: answered)
            items.removeAll { $0.id == "tool:\(toolID)" }
        } else if let index = items.firstIndex(where: { $0.id == "tool:\(toolID)" }) {
            items.replaceSubrange(index...index, with: answered)
        } else {
            items.append(contentsOf: answered)
        }
    }

    var waitingCardIDs: [String] {
        items.filter(\.isPendingQuestion).map(\.id)
    }

    func holdsSettledCard(_ id: String) -> Bool {
        items.contains { item in
            if item.id == id, case .clarify(let card) = item.content { card.isSettled } else { false }
        }
    }

    mutating func settleCard(promptID: String) {
        items.removeAll { item in
            if case .clarify(let card) = item.content { card.prompt.promptID == promptID && card.prompt.kind != .clarify } else { false }
        }
        for index in items.indices {
            if case .clarify(let card) = items[index].content, card.prompt.promptID == promptID {
                items[index] = items[index].settlingClarify()
            }
        }
    }

    func clarifyCardIndex(answeredBy records: [ClarifyRecord], callID: String) -> Int? {
        items.lastIndex { item in
            if case .clarify(let card) = item.content { card.isAnswered(by: records, callID: callID) } else { false }
        }
    }

    mutating func takeSupersededCards() -> [String: String] {
        defer { supersededCards = [:] }
        return supersededCards
    }

    public mutating func noteFormProvided(promptID: String, fieldIDs: Set<String>) {
        guard let index = items.firstIndex(where: { $0.id == "prompt:\(promptID)" }),
              var card = items[index].secureFormCard, card.outcome == nil
        else { return }
        card.providedFieldIDs = fieldIDs
        items[index].content = .secureForm(card)
    }
}

extension PromptCard {
    public var closedRecords: [ClarifyRecord] {
        guard !prompt.questions.isEmpty else {
            return [ClarifyRecord(question: prompt.question ?? "", answer: .closed, choices: prompt.choices, multiSelect: prompt.multiSelect == true)]
        }
        return prompt.questions.map { ClarifyRecord(question: $0.question, answer: .closed, choices: $0.choices, multiSelect: $0.multiSelect) }
    }

    func isAnswered(by records: [ClarifyRecord], callID: String) -> Bool {
        guard prompt.kind == .clarify, !records.isEmpty else { return false }
        if prompt.promptID == callID { return true }
        let asked = closedRecords.map(\.question)
        return records.contains { record in asked.contains { Transcript.sameBody($0, record.question) } }
    }
}

extension TranscriptItem {
    var holdsClarify: Bool {
        switch content {
        case .clarify(let card): card.prompt.kind == .clarify
        case .clarifyAnswered: true
        default: false
        }
    }

    func settlingClarify() -> TranscriptItem {
        guard case .clarify(var card) = content, card.prompt.kind == .clarify else { return self }
        card.isSettled = true
        var item = self
        item.content = .clarify(card)
        return item
    }
}
