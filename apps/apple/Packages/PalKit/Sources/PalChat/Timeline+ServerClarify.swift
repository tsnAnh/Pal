import PalProtocol

extension Timeline {
    mutating func addServerClarify(_ prompt: PendingPrompt) {
        live.addCard(prompt)
        assignLiveKeys()
    }
}

extension TranscriptItem {
    var isPendingQuestion: Bool {
        if case .clarify = content { return true }
        return false
    }
}
