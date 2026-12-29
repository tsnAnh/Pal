import PalBotProfile
import PalChat

extension ChatModel {
    func makeOfferFeed() -> RoutineOfferFeed {
        let feed = RoutineOfferFeed(botName: openedBot.name, connection: roster.connection)
        follow(feed)
        return feed
    }

    func follow(_ feed: RoutineOfferFeed) {
        feed.model.onChange = { [weak self] in self?.rebuild() }
    }

    func placingOffers(in rows: [ChatRow]) -> [ChatRow] {
        guard let snapshot, !snapshot.offerAnchors.isEmpty else { return rows }
        let cards = offerFeed.model.cards
        guard !cards.isEmpty else { return rows }
        let shown = Set(rows.map(\.id))
        var following: [String: [RoutineOfferCard]] = [:]
        for card in cards {
            guard let call = card.offer.toolCallID, let key = snapshot.offerAnchors[call],
                  let anchor = nearestShownRow(to: key, in: snapshot.rows, shown: shown) else { continue }
            following[anchor, default: []].append(card)
        }
        guard !following.isEmpty else { return rows }
        return Self.inserting(following, into: rows)
    }

    private func nearestShownRow(to key: RowKey, in timeline: [ChatTimelineRow], shown: Set<String>) -> String? {
        guard let index = timeline.lastIndex(where: { $0.id == key }) else { return nil }
        return timeline[...index].reversed().lazy.map { self.rowID(for: $0) }.first(where: shown.contains)
    }

    private static func inserting(_ following: [String: [RoutineOfferCard]], into rows: [ChatRow]) -> [ChatRow] {
        var placed: [ChatRow] = []
        placed.reserveCapacity(rows.count + following.count)
        for var row in rows {
            if case .routineOffer? = placed.last?.kind { row.run = run(for: row, after: placed.last) }
            placed.append(row)
            for card in following[row.id] ?? [] {
                placed.append(ChatRow(id: "offer:\(card.id)", kind: .routineOffer(card), run: ChatRowRun(gap: .sameSender)))
            }
        }
        return placed
    }
}
