import Foundation
import PalBotProfile
import PalProtocol
import PalTransport
import Testing

private func run(_ result: String, _ name: String = "build") -> JSONValue {
    ["run_id": 1, "name": .string(name), "step": "Run tests", "result": .string(result), "log_ref": .null]
}

private func checks(_ results: [String], access: String = "granted", complete: Bool = true) -> JSONValue {
    [
        "repo": "sample-shop/storefront", "head_sha": "a1b2c3d", "access": .string(access), "complete": .bool(complete),
        "runs": .array(results.map { run($0) }),
    ]
}

private func item(_ number: Int, _ state: String = "open", access: String = "granted", _ checkSet: JSONValue = checks(["passed"])) -> JSONValue {
    [
        "url": .string("https://git.example.test/sample-shop/storefront/pull/\(number)"), "access": .string(access),
        "repo": "sample-shop/storefront", "number": .int(number), "title": "Round the cart tax", "state": .string(state),
        "author": "sample-author", "head_branch": "fix/tax", "base_branch": "main", "additions": 12, "deletions": 3, "changed_files": 2,
        "merged_at": "2027-01-01T08:00:00+07:00", "closed_at": .null, "checks": checkSet,
    ]
}

private func listing(_ items: [JSONValue], live: Bool = true) -> JSONValue {
    ["items": .array(items), "fetched_at": "2027-01-02T09:42:00.500000+07:00", "live": .bool(live)]
}

private func refuse(_ code: Int, _ message: String = "refused") -> ScriptedBots.Handler {
    { _ in throw GatewayTransportError.rpc(RPCError(code: code, message: message)) }
}

private let listMethod = "pr.status.list"

@MainActor
private func model(_ bots: ScriptedBots) -> PullRequestStatusModel {
    let client = PullRequestStatusClient(service: PullRequestStatusService(gateway: bots.gateway), profile: "scout")
    let model = PullRequestStatusModel(profile: "scout", client: client)
    model.follow(sessionID: "s1")
    return model
}

private func standings(_ items: [JSONValue]) async throws -> [PullRequestStanding] {
    let bots = ScriptedBots()
    bots.script(listMethod, listing(items))
    let service = PullRequestStatusService(gateway: bots.gateway)
    guard case .page(let page) = try await service.list(profile: "scout", sessionID: "s1") else {
        Issue.record("no page")
        return []
    }
    return page.requests.map { PullRequestRow($0).standing }
}

@Suite("Pull request status rules")
struct PullRequestStatusRuleTests {
    struct Sentence: Sendable {
        let wire: JSONValue
        let expected: PullRequestStanding
        let group: PullRequestGroup
    }

    static let sentences = [
        Sentence(wire: item(1, "open", checks(["failed", "failed", "running"])), expected: .failed(2), group: .needsYou),
        Sentence(wire: item(2, "open", checks(["passed", "unknown"])), expected: .unknown, group: .needsYou),
        Sentence(wire: item(3, "open", checks(["passed"], complete: false)), expected: .unknown, group: .needsYou),
        Sentence(wire: item(4, "open", .null), expected: .unknown, group: .needsYou),
        Sentence(wire: item(5, "open", checks([], access: "denied")), expected: .hidden, group: .needsYou),
        Sentence(wire: item(6, "open", checks(["passed"], access: "by_moonlight")), expected: .hidden, group: .needsYou),
        Sentence(wire: item(7, "open", checks(["passed", "skipped", "neutral"])), expected: .passed(done: 3, total: 3), group: .needsYou),
        Sentence(wire: item(8, "open", checks([])), expected: .noChecks, group: .needsYou),
        Sentence(wire: item(9, "open", checks(["passed", "running", "skipped"])), expected: .running(done: 2, total: 3), group: .running),
        Sentence(wire: item(10, "draft", checks(["running"])), expected: .draft, group: .running),
        Sentence(wire: item(11, "draft", checks(["failed"])), expected: .failed(1), group: .needsYou),
        Sentence(wire: item(12, "open", checks(["waiting_on_moon"])), expected: .unknown, group: .needsYou),
        Sentence(wire: item(13, "parked", checks(["passed"])), expected: .unknown, group: .needsYou),
        Sentence(wire: item(14, "closed", .null), expected: .closed, group: .done),
        Sentence(wire: item(15, "open", access: "sideways", checks(["passed"])), expected: .revoked, group: .needsYou),
    ]

    @Test("each state of the gateway reads as one sentence in one group", arguments: sentences)
    func sentence(_ example: Sentence) async throws {
        let found = try await standings([example.wire])
        #expect(found == [example.expected])
        #expect(found.first?.group == example.group)
    }

    @Test("a merged request keeps its date")
    func merged() async throws {
        guard case .merged(let date)? = try await standings([item(1, "merged", .null)]).first else {
            Issue.record("not merged")
            return
        }
        #expect(date != nil)
    }

    @MainActor
    @Test("rows rank failed, unknown, hidden, passed, running, draft, merged, closed")
    func ranked() async throws {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([
            item(8, "closed", .null), item(7, "merged", .null), item(6, "draft"), item(5, "open", checks(["running"])),
            item(4), item(3, "open", checks([], access: "denied")), item(2, "open", .null), item(1, "open", checks(["failed"])),
        ]))
        let status = model(bots)
        await status.load()
        let numbers = status.board.rows.compactMap { $0.request.details?.number }
        #expect(numbers == [1, 2, 3, 4, 5, 6, 7, 8])
        #expect(status.board.needsYouCount == 4)
        #expect(status.board.rows(in: .done).count == 2)
    }

    @MainActor
    @Test("a revoked item keeps nothing but its address")
    func revokedItem() async throws {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([item(1, access: "revoked")]))
        let status = model(bots)
        await status.load()
        let row = status.board.rows.first
        #expect(row?.request.details == nil)
        #expect(row?.request.url == "https://git.example.test/sample-shop/storefront/pull/1")
        #expect(row?.standing == .revoked)
    }

    @Test("only a pull request address counts as a link")
    func links() {
        #expect(PullRequestLinks.appear(in: ["see https://git.example.test/sample-shop/storefront/pull/12 please"]))
        #expect(!PullRequestLinks.appear(in: ["open /pull/12", "https://git.example.test/sample-shop/storefront/issues/12"]))
    }

    @Test("the card follows the newest bot message that links a pull request")
    func anchor() {
        let link = "see https://git.example.test/sample-shop/storefront/pull/12"
        let rows = [
            mention("first", link), mention("second", link), mention("asked", link, isFromBot: false), mention("later", "done"),
        ]
        #expect(PullRequestLinks.anchor(in: rows) == "second")
    }

    @Test("a chat whose bot never linked a pull request has no place for the card")
    func noAnchor() {
        let link = "https://git.example.test/sample-shop/storefront/pull/12"
        #expect(PullRequestLinks.anchor(in: [mention("asked", link, isFromBot: false), mention("reply", "done")]) == nil)
        #expect(PullRequestLinks.anchor(in: []) == nil)
    }

    @Test("each phase of the list reads as one card content")
    func contents() {
        #expect(content(.idle) == nil)
        #expect(content(.unsupported) == nil)
        #expect(content(.loading) == .loading)
        #expect(content(.failed) == .failed)
        #expect(content(.loaded) == .empty)
        #expect(content(.revoked) == .revoked)
    }

    private func mention(_ rowID: String, _ text: String, isFromBot: Bool = true) -> PullRequestMention {
        PullRequestMention(rowID: rowID, isFromBot: isFromBot, linksPullRequest: PullRequestLinks.appear(in: [text]))
    }

    private func content(_ phase: PullRequestStatusPhase) -> PullRequestCardContent? {
        PullRequestCardContent.resolve(phase: phase, board: PullRequestBoard())
    }
}

@MainActor
@Suite("Pull request status of a chat")
struct PullRequestStatusModelTests {
    @Test("the first load goes from loading to loaded and asks for this session")
    func loads() async {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([item(1)]))
        let status = model(bots)
        #expect(status.phase == .idle)
        await status.load()
        #expect(status.phase == .loaded)
        #expect(status.isLive)
        #expect(status.updatedAt != nil)
        #expect(bots.calls.first?.params == ["profile": "scout", "session_id": "s1"])
    }

    @Test("an empty list is loaded and empty")
    func empty() async {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([]))
        let status = model(bots)
        await status.load()
        #expect(status.phase == .loaded)
        #expect(status.board.isEmpty)
    }

    @Test("a first load that fails can be retried")
    func retry() async {
        let bots = ScriptedBots()
        bots.script(listMethod) { _ in throw GatewayTransportError.timedOut }
        bots.script(listMethod, listing([item(1)]))
        let status = model(bots)
        await status.load()
        #expect(status.phase == .failed)
        await status.load()
        #expect(status.phase == .loaded)
    }

    @Test("a gateway that cannot keep the status live says so")
    func gatewayNotLive() async {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([item(1)], live: false))
        let status = model(bots)
        await status.load()
        #expect(!status.isLive)
    }

    @Test("a dropped stream keeps the data as stale, and reconnecting reads it again")
    func stale() async {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([item(1)]))
        let status = model(bots)
        await status.receive(.connected)
        await status.receive(.disconnected)
        #expect(!status.isLive)
        #expect(status.board.rows.count == 1)
        await status.receive(.connected)
        #expect(status.isLive)
        #expect(bots.calls(to: listMethod).count == 2)
    }

    @Test("a failed reload keeps the data and marks it stale")
    func failedReload() async {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([item(1)]))
        bots.script(listMethod) { _ in throw GatewayTransportError.timedOut }
        let status = model(bots)
        await status.load()
        await status.load()
        #expect(status.phase == .loaded)
        #expect(!status.isLive)
        #expect(status.board.rows.count == 1)
    }

    @Test("losing access to the bot clears everything", arguments: [(4403, "refused"), (4064, "refused"), (4000, "profile_mismatch")])
    func accessLost(code: Int, message: String) async {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([item(1)]))
        bots.script(listMethod, refuse(code, message))
        let status = model(bots)
        await status.load()
        await status.load()
        #expect(status.phase == .revoked)
        #expect(status.board.isEmpty)
        #expect(status.updatedAt == nil)
    }

    @Test("an older gateway, or a bot without GitHub, hides the feature", arguments: [-32601, 4180])
    func unsupported(code: Int) async {
        let bots = ScriptedBots()
        bots.script(listMethod, refuse(code))
        let status = model(bots)
        await status.load()
        #expect(status.phase == .unsupported)
    }

    @Test("only a change of this bot and this session reads the list again")
    func events() async {
        let bots = ScriptedBots()
        bots.script(listMethod, listing([item(1)]))
        let status = model(bots)
        let (signals, feed) = AsyncStream<PullRequestStatusSignal>.makeStream()
        feed.yield(.connected)
        feed.yield(.changed(PullRequestStatusChangedPayload(profile: "scout", sessionID: "other")))
        feed.yield(.changed(PullRequestStatusChangedPayload(profile: "other", sessionID: "s1")))
        feed.yield(.changed(PullRequestStatusChangedPayload(profile: "scout", sessionID: "s1")))
        feed.finish()
        await status.run(signals)
        #expect(bots.calls(to: listMethod).count == 2)
    }

    @Test("a stream that never connects still reads once")
    func neverConnected() async {
        let bots = ScriptedBots()
        bots.script(listMethod) { _ in throw GatewayTransportError.timedOut }
        let status = model(bots)
        await status.receive(.disconnected)
        await status.receive(.disconnected)
        #expect(status.phase == .failed)
        #expect(bots.calls(to: listMethod).count == 1)
    }
}
