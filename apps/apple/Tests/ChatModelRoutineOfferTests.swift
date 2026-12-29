import Foundation
import PalBotProfile
import PalProtocol
import Synchronization
import Testing

@testable import Pal
@testable import PalChat

final class ScriptedOffers: Sendable {
    private let page: RoutineOfferPage
    private let reply: RoutineOfferReply

    init(_ offers: [RoutineOffer], reply: RoutineOfferReply = .declined) {
        page = RoutineOfferPage(offers: offers, isEnabled: true)
        self.reply = reply
    }

    @MainActor
    func feed(bot: String = rebuildBotName) -> RoutineOfferFeed {
        let client = RoutineOfferClient(list: { [page] in page }, answer: { [reply] _, _ in reply }, setEnabled: { $0 })
        return RoutineOfferFeed(model: RoutineOffersModel(botName: bot, client: client)) { AsyncStream { $0.finish() } }
    }
}

func scriptedOffer(_ id: String, call: String? = nil) -> RoutineOffer {
    RoutineOffer(
        id: id, title: "Morning brief", when: "Every weekday at 8:00 AM", task: "Read the news", sendsTo: "This chat", toolCallID: call
    )
}

@MainActor
@Suite("A routine offer in the chat")
struct ChatModelRoutineOfferTests {
    private func snapshot(_ version: UInt64) -> TimelineSnapshot {
        var world = RebuildWorld()
        world.isRunning = false
        world.append(rebuildUser("u1", "brief me", at: rebuildAt(0)))
        world.append(rebuildAssistant("a1", "I can do this every weekday.", at: rebuildAt(20)))
        world.append(rebuildUser("u2", "thanks", at: rebuildAt(40)))
        var next = world.snapshot(version: version)
        next.offerAnchors = ["c1": next.rows[1].id]
        return next
    }

    private func chat(_ offers: ScriptedOffers) throws -> ChatModel {
        let model = try rebuildChatModel()
        model.offerFeed = offers.feed()
        model.follow(model.offerFeed)
        return model
    }

    @Test("the card sits under the reply of the turn that made it and keeps its id when it is answered")
    func placement() async throws {
        let model = try chat(ScriptedOffers([scriptedOffer("o1", call: "c1")]))
        model.apply(snapshot(1))
        let before = model.rowIDs
        await model.offerFeed.model.load()
        let placed = [before[0], before[1], "offer:o1", before[2]]
        #expect(model.rowIDs == placed)
        #expect(model.rows[2].run == ChatRowRun(gap: .sameSender))
        #expect(model.rowsNewestFirst == Array(model.rows.reversed()))

        await model.offerFeed.model.answer(.decline, "o1")
        #expect(model.rowIDs == placed)
        guard case .routineOffer(let card) = model.rows[2].kind else {
            Issue.record("the offer row is gone")
            return
        }
        #expect(card.phase == .declined)
    }

    @Test("an offer from another chat, or from history that is not loaded, shows nothing")
    func otherChat() async throws {
        let model = try chat(ScriptedOffers([scriptedOffer("o1", call: "elsewhere"), scriptedOffer("o2")]))
        model.apply(snapshot(1))
        await model.offerFeed.model.load()
        #expect(model.rows.count == 3)
    }

    @Test("details open in the row itself, so the list measures it again and a new snapshot keeps them open")
    func detailsChangeTheRow() async throws {
        let model = try chat(ScriptedOffers([scriptedOffer("o1", call: "c1")]))
        model.apply(snapshot(1))
        await model.offerFeed.model.load()
        let closed = model.rows
        model.offerFeed.model.toggleDetails("o1")
        let opened = model.rows
        #expect(opened != closed)
        #expect(opened.map(\.id) == closed.map(\.id))
        model.apply(snapshot(2))
        #expect(model.rows[2] == opened[2])
    }

    @Test("a routine added from an offer shows in Routines with no manual refresh")
    func routinesReload() async throws {
        let calls = Mutex(0)
        let connection = try rebuildRoster().connection
        let offers = ScriptedOffers([scriptedOffer("o1")], reply: .added(jobID: "o1", firstRunAt: nil, isScheduled: true))
        let routines = RoutinesModel(botName: "scout", services: BotsServices(connection: connection), offerFeed: offers.feed()) {
            calls.withLock { $0 += 1 }
            return [Routine(id: "o1", title: "Morning brief", scheduleText: nil, timeZoneID: nil, isEnabled: true)]
        }
        await routines.offers.load()
        #expect(calls.withLock { $0 } == 0)
        let card = try #require(routines.offers.openCards.first)
        await routines.answerOffer(.add, card)
        for _ in 0..<200 where routines.routines.isEmpty { try await Task.sleep(for: .milliseconds(10)) }
        #expect(routines.routines.map(\.id) == ["o1"])
        #expect(routines.offers.openCards.isEmpty)
    }

    @Test("the added line names the first run only when it is ahead")
    func addedLine() {
        let now = rebuildStart
        func line(_ first: Date?) -> String {
            RoutineOfferWording.added(RoutineOffer(id: "o1", title: "Brief", status: .accepted, firstRunAt: first), now: now)
        }
        #expect(line(nil) == "Brief added")
        #expect(line(now.addingTimeInterval(-60)) == "Brief added")
        #expect(line(now.addingTimeInterval(86_400)).hasPrefix("Brief starts tomorrow at "))
        #expect(!line(now.addingTimeInterval(5 * 86_400)).contains("tomorrow"))
    }
}
