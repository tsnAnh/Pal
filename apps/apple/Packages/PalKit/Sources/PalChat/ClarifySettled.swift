import Foundation
import PalProtocol

public struct ClarifySettled: Sendable, Hashable {
    public struct Entry: Sendable, Hashable {
        public var question: String
        public var chosen: [String]
        public var choices: [String]
        public var multiSelect: Bool
        public var isClosed: Bool

        public init(question: String, chosen: [String], choices: [String] = [], multiSelect: Bool = false, isClosed: Bool = false) {
            self.question = question
            self.chosen = chosen
            self.choices = choices
            self.multiSelect = multiSelect
            self.isClosed = isClosed
        }

        public var isSkipped: Bool { chosen.isEmpty && !isClosed }

        public var selectedIndices: Set<Int> {
            Set(choices.indices.filter { chosen.contains(choices[$0]) })
        }

        public var typedText: String {
            chosen.filter { !choices.contains($0) }.joined(separator: ", ")
        }
    }

    public var entries: [Entry]

    public init(entries: [Entry]) {
        self.entries = entries
    }

    public init(records: [ClarifyRecord]) {
        entries = records.map { record in
            let picks: [String]
            if case .answered(let answered) = record.answer { picks = answered.filter { !$0.isEmpty } } else { picks = [] }
            return Entry(
                question: record.question, chosen: picks, choices: record.choices, multiSelect: record.multiSelect,
                isClosed: record.answer == .closed
            )
        }
    }

    public init?(form: ClarifyForm) {
        guard form.canSubmit else { return nil }
        entries = form.questions.indices.map { index in
            let question = form.questions[index]
            return Entry(
                question: question.question, chosen: form.chosenRows(at: index) ?? [],
                choices: question.choices, multiSelect: question.multiSelect
            )
        }
    }

    public init(question: String, option: OwnerOption, choices: [String] = []) {
        entries = [Entry(question: question, chosen: [option.label], choices: choices)]
    }

    public init(question: String, answer: String?, choices: [String] = [], multiSelect: Bool = false) {
        entries = [Entry(
            question: question, chosen: answer.flatMap { $0.isEmpty ? nil : [$0] } ?? [],
            choices: choices, multiSelect: multiSelect
        )]
    }

    public var isSingle: Bool { entries.count == 1 }
}

extension ClarifyForm {
    public func chosenRows(at index: Int) -> [String]? {
        guard let answer = answer(at: index) else { return nil }
        if case .skipped = answer { return [] }
        let question = questions[index]
        let draft = drafts[index]
        let typed = draft.typed.trimmingCharacters(in: .whitespacesAndNewlines)
        let labels = draft.picked.sorted().compactMap { question.choices.indices.contains($0) ? question.choices[$0] : nil }
        if question.multiSelect { return typed.isEmpty ? labels : labels + [typed] }
        return typed.isEmpty ? Array(labels.prefix(1)) : [typed]
    }
}
