import Foundation
import PalBotProfile
import PalProtocol
import PalTransport
import Testing

private func row(_ id: String, _ status: String = "pending", _ extra: [String: JSONValue] = [:]) -> JSONValue {
    let base: [String: JSONValue] = [
        "id": .string(id), "title": "Morning brief", "when": "Every day at 8:00 AM", "task": "Read the news", "sends_to": "This chat",
        "status": .string(status), "source": "bot", "session_id": "s1",
    ]
    return .object(base.merging(extra) { $1 })
}

private func page(_ rows: [JSONValue], enabled: Bool = true) -> JSONValue {
    ["offers": .array(rows), "enabled": .bool(enabled)]
}

private func answer(_ ok: Bool, _ status: String?, reason: String? = nil, job: String? = nil) -> JSONValue {
    .object([
        "ok": .bool(ok), "status": status.map(JSONValue.string) ?? .null, "reason": reason.map(JSONValue.string) ?? .null,
        "job_id": job.map(JSONValue.string) ?? .null, "first_run_at": job == nil ? .null : "2027-01-02T08:00:00+07:00",
    ])
}

private func refuse(_ code: Int) -> ScriptedBots.Handler {
    { _ in throw GatewayTransportError.rpc(RPCError(code: code, message: "refused")) }
}

@MainActor
private func model(_ bots: ScriptedBots, cache: SurfaceCache? = nil) -> RoutineOffersModel {
    let client = RoutineOfferClient(service: RoutineOfferService(gateway: bots.gateway), profile: "scout")
    return RoutineOffersModel(botName: "scout", client: client, cache: cache)
}

private func changed(_ id: String, _ status: RoutineOfferStatus) -> RoutineOffersChangedPayload {
    RoutineOffersChangedPayload(profile: "scout", offers: [.init(id: id, status: status)])
}

@Suite("Routine offer service")
struct RoutineOfferServiceTests {
    struct ReplyCase: Sendable {
        let choice: RoutineOfferChoice
        let wire: JSONValue
        let expected: RoutineOfferReply
    }

    static let replyCases = [
        ReplyCase(choice: .add, wire: answer(false, "expired", reason: "expired"), expected: .failed(.timePassed)),
        ReplyCase(choice: .add, wire: answer(false, "dismissed", reason: "already_dismissed"), expected: .declined),
        ReplyCase(choice: .add, wire: answer(false, "pending", reason: "invalid_job"), expected: .failed(.impossible)),
        ReplyCase(choice: .add, wire: answer(false, nil, reason: "not_found"), expected: .ended),
        ReplyCase(choice: .add, wire: answer(false, nil, reason: "busy"), expected: .failed(.busy)),
        ReplyCase(choice: .add, wire: answer(false, nil, reason: "unavailable"), expected: .failed(.busy)),
        ReplyCase(choice: .add, wire: answer(false, nil, reason: "a_new_reason"), expected: .failed(.busy)),
        ReplyCase(choice: .decline, wire: answer(true, "dismissed"), expected: .declined),
        ReplyCase(choice: .decline, wire: answer(false, nil, reason: "busy"), expected: .failed(.notDeclined)),
    ]

    struct AddedCase: Sendable {
        let ok: Bool
        let reason: String?
        let isScheduled: Bool
    }

    static let addedCases = [
        AddedCase(ok: true, reason: nil, isScheduled: true),
        AddedCase(ok: false, reason: "already_accepted", isScheduled: true),
        AddedCase(ok: false, reason: "not_scheduled", isScheduled: false),
    ]

    @Test("the list keeps waiting and answered offers with their turn and job, and drops a status it does not know")
    func decodes() async throws {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([
            row("o1", "pending", ["tool_call_id": "call-1"]),
            row("o2", "accepted", ["job_id": "o2", "first_run_at": "2027-01-02T08:00:00.250000+07:00"]),
            row("o3", "paused_by_moon"),
        ], enabled: false))
        let listed = try #require(try await RoutineOfferService(gateway: bots.gateway).list(profile: "scout"))
        #expect(listed.offers.map(\.id) == ["o1", "o2"])
        #expect(listed.offers.first?.toolCallID == "call-1")
        #expect(listed.offers.last?.jobID == "o2")
        #expect(listed.offers.last?.firstRunAt != nil)
        #expect(listed.isEnabled == false)
        #expect(bots.calls.first?.params == ["profile": "scout", "include_settled": true])
    }

    @Test("a gateway that does not know the method is no offers, not an error")
    func unsupported() async throws {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", refuse(-32601))
        let listed = try await RoutineOfferService(gateway: bots.gateway).list(profile: "scout")
        #expect(listed == nil)
    }

    @Test("a gateway that refuses include_settled still lists what waits, with no switch", arguments: [4000, 4001])
    func strictGateway(code: Int) async throws {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", refuse(code))
        bots.script("cron.offers.list", ["offers": [row("o1")]])
        let listed = try #require(try await RoutineOfferService(gateway: bots.gateway).list(profile: "scout"))
        #expect(listed.offers.map(\.id) == ["o1"])
        #expect(listed.isEnabled == nil)
        #expect(!listed.includesSettled)
        #expect(bots.calls.last?.params == ["profile": "scout"])
    }

    @Test("every answer of the gateway maps to one thing the person sees", arguments: replyCases)
    func replies(_ example: ReplyCase) async throws {
        let bots = ScriptedBots()
        bots.script(example.choice == .add ? "cron.offers.accept" : "cron.offers.dismiss", example.wire)
        let reply = try await RoutineOfferService(gateway: bots.gateway).answer(example.choice, offer: "o1", profile: "scout")
        #expect(reply == example.expected)
        #expect(bots.calls.first?.params == ["profile": "scout", "id": "o1"])
    }

    @Test("an add that was already made is a success that names the routine", arguments: addedCases)
    func added(_ example: AddedCase) async throws {
        let bots = ScriptedBots()
        bots.script("cron.offers.accept", answer(example.ok, "accepted", reason: example.reason, job: "o1"))
        let reply = try await RoutineOfferService(gateway: bots.gateway).answer(.add, offer: "o1", profile: "scout")
        guard case .added(let job, let first, let isScheduled) = reply else {
            Issue.record("\(reply) is not added")
            return
        }
        #expect(job == "o1")
        #expect(first != nil)
        #expect(isScheduled == example.isScheduled)
    }

    @Test("no connection offers a retry, a refusal does not blame the connection")
    func failures() async throws {
        let bots = ScriptedBots()
        bots.script("cron.offers.accept") { _ in throw GatewayTransportError.timedOut }
        bots.script("cron.offers.accept", refuse(4403))
        let service = RoutineOfferService(gateway: bots.gateway)
        let first = try await service.answer(.add, offer: "o1", profile: "scout")
        let second = try await service.answer(.add, offer: "o1", profile: "scout")
        #expect(first == .failed(.offline))
        #expect(second == .failed(.busy))
    }
}

@MainActor
@Suite("Routine offers of a bot")
struct RoutineOffersModelTests {
    @Test("two taps send one answer")
    func doubleTap() async {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([row("o1")]))
        bots.script("cron.offers.accept", answer(true, "accepted", job: "o1"))
        let offers = model(bots)
        await offers.load()
        async let first: Void = offers.answer(.add, "o1")
        async let second: Void = offers.answer(.add, "o1")
        _ = await (first, second)
        await offers.answer(.decline, "o1")
        #expect(bots.calls(to: "cron.offers.accept").count == 1)
        #expect(bots.calls(to: "cron.offers.dismiss").isEmpty)
        #expect(offers.cards.map(\.phase) == [.added(isScheduled: true)])
        #expect(offers.acceptedJobs == ["o1"])
    }

    @Test("an offer made with the chat open arrives through the event, and an answer on another device settles it")
    func events() async {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([]))
        bots.script("cron.offers.list", page([row("o1")]))
        bots.script("cron.offers.list", page([row("o1", "accepted", ["job_id": "o1"])]))
        let offers = model(bots)
        let (signals, feed) = AsyncStream<RoutineOfferSignal>.makeStream()
        var seen: [[RoutineOfferCard.Phase]] = []
        offers.onChange = { seen.append(offers.cards.map(\.phase)) }
        feed.yield(.connected)
        feed.yield(.changed(changed("o1", .pending)))
        feed.yield(.changed(changed("o1", .accepted)))
        feed.finish()
        await offers.run(signals)
        #expect(seen.first == [.waiting])
        #expect(seen.last == [.added(isScheduled: true)])
        #expect(offers.acceptedJobs == ["o1"])
    }

    @Test("a list read before the answer never brings the buttons back")
    func staleList() async {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([row("o1")]))
        bots.script("cron.offers.accept", answer(true, "accepted", job: "o1"))
        let offers = model(bots)
        await offers.load()
        await offers.answer(.add, "o1")
        await offers.load()
        offers.receive(changed("o1", .pending))
        #expect(offers.cards.map(\.phase) == [.added(isScheduled: true)])
    }

    @Test("a lost answer keeps the card, and the next list shows the routine that was made")
    func lostAnswer() async {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([row("o1")]))
        bots.script("cron.offers.list", page([row("o1", "accepted", ["job_id": "o1"])]))
        bots.script("cron.offers.accept") { _ in throw GatewayTransportError.timedOut }
        let offers = model(bots)
        await offers.load()
        await offers.answer(.add, "o1")
        #expect(offers.cards.map(\.phase) == [.failed(.offline)])
        await offers.load()
        #expect(offers.cards.map(\.phase) == [.added(isScheduled: true)])
    }

    @Test("a passed time keeps its explanation when the offer expires, until it is dismissed on this device")
    func timePassed() async {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([row("o1")]))
        bots.script("cron.offers.accept", answer(false, "expired", reason: "expired"))
        let offers = model(bots)
        await offers.load()
        await offers.answer(.add, "o1")
        offers.receive(changed("o1", .expired))
        #expect(offers.cards.map(\.phase) == [.failed(.timePassed)])
        await offers.answer(.decline, "o1")
        #expect(offers.cards.map(\.phase) == [.ended])
        #expect(bots.calls(to: "cron.offers.dismiss").isEmpty)
    }

    @Test("a routine saved without its first run reads as added but not scheduled")
    func notScheduled() async {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([row("o1")]))
        bots.script("cron.offers.accept", answer(false, "accepted", reason: "not_scheduled", job: "o1"))
        let offers = model(bots)
        await offers.load()
        await offers.answer(.add, "o1")
        #expect(offers.cards.map(\.phase) == [.added(isScheduled: false)])
    }

    @Test("an older gateway shows nothing, and a failed list keeps what was shown")
    func quietFailures() async {
        let old = ScriptedBots()
        old.script("cron.offers.list", refuse(-32601))
        let none = model(old)
        await none.load()
        #expect(none.cards.isEmpty)
        #expect(none.isEnabled == nil)

        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([row("o1")]))
        bots.script("cron.offers.list") { _ in throw GatewayTransportError.timedOut }
        let offers = model(bots)
        await offers.load()
        await offers.load()
        #expect(offers.cards.map(\.id) == ["o1"])
    }

    @Test("a gateway that lists only waiting offers does not take the settled line away")
    func waitingOnlyList() async {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", refuse(4001))
        bots.script("cron.offers.list", ["offers": [row("o1")]])
        bots.script("cron.offers.list", refuse(4001))
        bots.script("cron.offers.list", ["offers": []])
        bots.script("cron.offers.dismiss", answer(true, "dismissed"))
        let offers = model(bots)
        await offers.load()
        await offers.answer(.decline, "o1")
        await offers.load()
        #expect(offers.cards.map(\.phase) == [.declined])
    }

    @Test("a relaunch shows the settled line before the gateway answers")
    func relaunch() async {
        let root = FileManager.default.temporaryDirectory.appending(path: "offers-\(UUID().uuidString)", directoryHint: .isDirectory)
        let store = CacheStore(root: root)
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([row("o1", "dismissed")]))
        await model(bots, cache: SurfaceCache(store: store) { "me" }).load()
        let relaunched = model(ScriptedBots(), cache: SurfaceCache(store: store) { "me" })
        await relaunched.restore()
        #expect(relaunched.cards.map(\.phase) == [.declined])
    }

    @Test("the switch turns back when the gateway refuses, and waiting offers stay when it is off")
    func offersSwitch() async {
        let bots = ScriptedBots()
        bots.script("cron.offers.list", page([row("o1")]))
        bots.script("cron.offers.list", page([row("o1")], enabled: false))
        bots.script("cron.offers.set_enabled", refuse(4030))
        bots.script("cron.offers.set_enabled", ["enabled": false])
        let offers = model(bots)
        await offers.load()
        let refused = await offers.setEnabled(false)
        #expect(!refused)
        #expect(offers.isEnabled == true)
        let accepted = await offers.setEnabled(false)
        #expect(accepted)
        #expect(offers.isEnabled == false)
        #expect(offers.openCards.map(\.id) == ["o1"])
    }
}
