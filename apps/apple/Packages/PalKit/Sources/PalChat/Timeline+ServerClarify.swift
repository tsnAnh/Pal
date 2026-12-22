import PalProtocol

extension Timeline {
    mutating func addServerClarify(_ prompt: PendingPrompt) {
        live.addCard(prompt)
        assignLiveKeys()
    }

    mutating func parkSettledCards(_ waiting: [String]) {
        for id in waiting where live.holdsSettledCard(id) {
            guard let key = liveKeys[id],
                  let tail = placed().last(where: { $0.id != key && !$0.item.isPendingQuestion })?.id
            else { continue }
            let parent = anchors[key]
            for (child, anchor) in anchors where anchor == key { anchors[child] = parent }
            anchors[key] = tail
        }
    }

    mutating func adoptSupersededCards() {
        for (card, answer) in live.takeSupersededCards() {
            guard let key = liveKeys.removeValue(forKey: card) else { continue }
            liveKeys[answer] = key
            liveBirth[answer] = liveBirth.removeValue(forKey: card)
        }
    }

    func settledCard(
        for item: TranscriptItem, _ unseen: Bool?, of wire: TimelineEntryWire, in wires: [TimelineEntryWire], excluding bound: Set<String>
    ) -> String? {
        guard unseen == true, case .clarifyAnswered(let record) = item.content, let callID = ClarifyRecord.callID(ofItemID: item.id)
        else { return nil }
        let outlived = wires.drop { $0.id != wire.id }.dropFirst().contains { $0.role == .user }
        return live.items.first { candidate in
            guard !bound.contains(candidate.id), case .clarify(let card) = candidate.content, card.isSettled else { return false }
            return card.isAnswered(by: [record], callID: callID) && (card.prompt.promptID == callID || !outlived)
        }?.id
    }
}

extension TranscriptItem {
    var isPendingQuestion: Bool {
        if case .clarify(let card) = content { return !card.isSettled }
        return false
    }
}
