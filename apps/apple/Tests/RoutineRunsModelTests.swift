import Foundation
import PalBotProfile
import PalProtocol
import Synchronization
import Testing

@testable import Pal

private enum Reply: Sendable {
    case text(String, truncated: Bool = false)
    case notKept
    case refused(BotsError)
}

private final class RunsGateway: Sendable {
    private let histories = Mutex<[Result<[RoutineRun], BotsError>]>([])
    private let outputs = Mutex<[String: Reply]>([:])
    private let asked = Mutex<[String]>([])

    var outputCalls: [String] { asked.withLock { $0 } }

    func answer(_ result: Result<[RoutineRun], BotsError>) {
        histories.withLock { $0.append(result) }
    }

    func output(_ run: String, _ reply: Reply) {
        outputs.withLock { $0[run] = reply }
    }

    func history() throws -> [RoutineRun] {
        let next: Result<[RoutineRun], BotsError>? = histories.withLock { queue in
            guard queue.count > 1 else { return queue.first }
            return queue.removeFirst()
        }
        guard let next else { throw BotsError.unavailable }
        return try next.get()
    }

    func read(_ run: String) throws -> RoutineRunOutput {
        asked.withLock { $0.append(run) }
        switch outputs.withLock({ $0[run] }) {
        case .text(let text, let truncated): return RoutineRunOutput(text: text, truncated: truncated)
        case .notKept: throw RoutineRunOutputError.notKept
        case .refused(let error): throw error
        case nil: throw BotsError.unavailable
        }
    }
}

private let routine = Routine(
    id: "r1", title: "Bản tin đơn hàng buổi sáng", scheduleText: "Every day around 7:00 AM", timeZoneID: "Asia/Tokyo", isEnabled: true
)
private let slot = Date(timeIntervalSince1970: 1_798_675_200)

private func run(_ id: String, _ outcome: RoutineRunOutcome, output: Bool = false, scheduled: Date? = slot) -> RoutineRun {
    RoutineRun(id: id, outcome: outcome, scheduledAt: scheduled, startedAt: slot.addingTimeInterval(4), duration: 42, hasOutput: output)
}

@MainActor
private func cache() -> SurfaceCache {
    let root = FileManager.default.temporaryDirectory.appending(path: "routine-runs-tests-\(UUID().uuidString)", directoryHint: .isDirectory)
    return SurfaceCache(store: CacheStore(root: root), account: { "test|me" })
}

@MainActor
private func model(_ gateway: RunsGateway, cache: SurfaceCache? = nil, viewer: String = "Asia/Ho_Chi_Minh") -> RoutineRunsModel {
    RoutineRunsModel(
        routine: routine,
        botName: "atlas",
        clock: RoutineRunClock(routineZoneID: routine.timeZoneID, viewerZone: TimeZone(identifier: viewer) ?? .gmt, locale: Locale(identifier: "vi_VN")),
        cache: cache,
        now: { slot.addingTimeInterval(3600) },
        history: { try gateway.history() },
        output: { try gateway.read($0) }
    )
}

@MainActor
@Suite("Routine run history")
struct RoutineRunsModelTests {
    @Test("the screen starts loading, then lists the runs it was given, newest first as sent")
    func loads() async {
        let gateway = RunsGateway()
        gateway.answer(.success([run("a1", .failed(reason: "Lỗi 503")), run("a2", .sent, output: true), run("a3", .silent)]))
        let runs = model(gateway)
        #expect(runs.phase == .loading)
        await runs.load()
        #expect(runs.phase == .ready)
        #expect(runs.runs.map(\.id) == ["a1", "a2", "a3"])
        #expect(runs.staleSince == nil)
    }

    @Test("a routine that never ran is ready with no runs, not an error or a silent run")
    func neverRan() async {
        let gateway = RunsGateway()
        gateway.answer(.success([]))
        let runs = model(gateway)
        await runs.load()
        #expect(runs.phase == .ready)
        #expect(runs.runs.isEmpty)
    }

    @Test("a first load that fails shows the error, and trying again reads the history")
    func loadError() async {
        let gateway = RunsGateway()
        gateway.answer(.failure(.unavailable))
        gateway.answer(.success([run("a1", .sent)]))
        let runs = model(gateway)
        await runs.load()
        #expect(runs.phase == .failed)
        #expect(runs.runs.isEmpty)
        await runs.load()
        #expect(runs.phase == .ready)
        #expect(runs.runs.map(\.id) == ["a1"])
    }

    @Test("losing the connection keeps the last runs and says since when they may be old")
    func stale() async {
        let gateway = RunsGateway()
        gateway.answer(.success([run("a1", .sent)]))
        gateway.answer(.failure(.unavailable))
        let runs = model(gateway)
        await runs.load()
        await runs.load()
        #expect(runs.phase == .ready)
        #expect(runs.runs.map(\.id) == ["a1"])
        #expect(runs.staleSince == slot.addingTimeInterval(3600))
    }

    @Test("opening the screen offline shows the saved runs as out of date")
    func staleFromCache() async {
        let shared = cache()
        let online = RunsGateway()
        online.answer(.success([run("a1", .silent)]))
        await model(online, cache: shared).load()

        let offline = RunsGateway()
        offline.answer(.failure(.unavailable))
        let runs = model(offline, cache: shared)
        await runs.load()
        #expect(runs.phase == .ready)
        #expect(runs.runs.map(\.id) == ["a1"])
        #expect(runs.staleSince != nil)
    }

    @Test("revoked access drops every run, result and the saved copy, and never shows them as stale")
    func revoked() async {
        let shared = cache()
        let gateway = RunsGateway()
        gateway.answer(.success([run("a1", .sent, output: true)]))
        gateway.answer(.failure(.permissionDenied))
        gateway.output("a1", .text("Đã gửi tóm tắt 14 đơn mới."))
        let runs = model(gateway, cache: shared)
        await runs.load()
        await runs.loadResult(for: run("a1", .sent, output: true))
        await runs.load()
        #expect(runs.phase == .revoked)
        #expect(runs.runs.isEmpty)
        #expect(runs.results.isEmpty)
        #expect(runs.staleSince == nil)

        let reopened = RunsGateway()
        reopened.answer(.failure(.unavailable))
        let next = model(reopened, cache: shared)
        await next.load()
        #expect(next.phase == .failed)
        #expect(next.runs.isEmpty)
    }

    @Test("access revoked while reading one run's result drops the whole history")
    func revokedOnResult() async {
        let gateway = RunsGateway()
        gateway.answer(.success([run("a1", .sent, output: true)]))
        gateway.output("a1", .refused(.permissionDenied))
        let runs = model(gateway)
        await runs.load()
        await runs.loadResult(for: run("a1", .sent, output: true))
        #expect(runs.phase == .revoked)
        #expect(runs.runs.isEmpty)
        #expect(runs.results.isEmpty)
    }

    @Test("a sent run shows its own result and says when it was shortened")
    func ownResult() async {
        let gateway = RunsGateway()
        let sent = run("a2", .sent, output: true)
        gateway.answer(.success([run("a1", .sent, output: true), sent]))
        gateway.output("a1", .text("Kết quả của lượt khác"))
        gateway.output("a2", .text("Đã gửi tóm tắt 9 đơn mới.", truncated: true))
        let runs = model(gateway)
        await runs.load()
        await runs.loadResult(for: sent)
        #expect(gateway.outputCalls == ["a2"])
        #expect(runs.results["a2"] == .text(RoutineRunOutput(text: "Đã gửi tóm tắt 9 đơn mới.", truncated: true)))
        #expect(runs.results["a1"] == nil)
    }

    @Test("a result that was never saved or was pruned says so, and a failed read can be retried")
    func missingResult() async {
        let gateway = RunsGateway()
        let unsaved = run("a1", .sent, output: false)
        let pruned = run("a2", .sent, output: true)
        let flaky = run("a3", .unclear, output: true)
        gateway.answer(.success([unsaved, pruned, flaky]))
        gateway.output("a2", .notKept)
        gateway.output("a3", .refused(.unavailable))
        let runs = model(gateway)
        await runs.load()
        await runs.loadResult(for: unsaved)
        await runs.loadResult(for: pruned)
        await runs.loadResult(for: flaky)
        #expect(runs.results["a1"] == .notKept)
        #expect(runs.results["a2"] == .notKept)
        #expect(runs.results["a3"] == .failed)
        #expect(!gateway.outputCalls.contains("a1"))

        gateway.output("a3", .text("Đã báo: máy chủ kho giả lập hoạt động trở lại."))
        await runs.loadResult(for: flaky)
        #expect(runs.results["a3"] == .text(RoutineRunOutput(text: "Đã báo: máy chủ kho giả lập hoạt động trở lại.", truncated: false)))
    }

    @Test("silent, failed and running runs never fetch a result")
    func noResultFetch() async {
        let gateway = RunsGateway()
        let others = [run("q", .silent, output: true), run("f", .failed(reason: nil), output: true), run("r", .running, output: true)]
        gateway.answer(.success(others))
        let runs = model(gateway)
        await runs.load()
        for other in others { await runs.loadResult(for: other) }
        #expect(gateway.outputCalls.isEmpty)
        #expect(runs.results.isEmpty)
    }

    @Test("a result whose run left the history is dropped on reload")
    func trimmedRun() async {
        let gateway = RunsGateway()
        let old = run("a1", .sent, output: true)
        gateway.answer(.success([old]))
        gateway.answer(.success([run("a9", .silent)]))
        gateway.output("a1", .text("cũ"))
        let runs = model(gateway)
        await runs.load()
        await runs.loadResult(for: old)
        await runs.load()
        #expect(runs.run("a1") == nil)
        #expect(runs.results["a1"] == nil)
    }
}

@MainActor
@Suite("Routine run wording")
struct RoutineRunWordingTests {
    private let vi = Locale(identifier: "vi_VN")

    @Test("each state names what happened, and a failure without a reason says the reason is missing")
    func summaries() {
        #expect(RoutineRunWording.summary(.failed(reason: "Hết thời gian chờ (30 giây)")) == "Hết thời gian chờ (30 giây)")
        #expect(RoutineRunWording.summary(.failed(reason: nil)) == RoutineRunWording.missingReason)
        #expect(RoutineRunWording.failureReason(.silent) == nil)
        #expect(RoutineRunWording.failureReason(.notDelivered) == RoutineRunWording.summary(.notDelivered))
        let outcomes: [RoutineRunOutcome] = [.sent, .silent, .failed(reason: nil), .notDelivered, .running, .cancelled, .unclear]
        #expect(Set(outcomes.map(RoutineRunWording.summary)).count == outcomes.count)
        #expect(RoutineRunWording.tone(.sent) == .success)
        #expect(RoutineRunWording.tone(.notDelivered) == .danger)
        #expect(RoutineRunWording.tone(.silent) == .neutral)
    }

    @Test("the viewer's own time shows only when their clock differs from the routine's")
    func viewerTime() throws {
        let tokyo = RoutineRunClock(routineZoneID: "Asia/Tokyo", viewerZone: try #require(TimeZone(identifier: "Asia/Ho_Chi_Minh")), locale: vi)
        let home = RoutineRunClock(routineZoneID: "Asia/Tokyo", viewerZone: try #require(TimeZone(identifier: "Asia/Tokyo")), locale: vi)
        #expect(RoutineRunWording.viewerTime(run("a", .silent), clock: tokyo) != nil)
        #expect(RoutineRunWording.viewerTime(run("a", .silent), clock: home) == nil)
        #expect(RoutineRunWording.zoneLine(clock: tokyo, at: slot) != RoutineRunWording.zoneLine(clock: home, at: slot))
    }

    @Test("a run with no recorded time says the time is unknown instead of borrowing another")
    func unknownTime() throws {
        let clock = RoutineRunClock(routineZoneID: "Asia/Tokyo", viewerZone: try #require(TimeZone(identifier: "Asia/Tokyo")), locale: vi)
        let bare = RoutineRun(id: "x", outcome: .running, scheduledAt: nil, startedAt: nil, duration: nil, hasOutput: false)
        #expect(RoutineRunWording.time(bare, clock: clock) == String(localized: "Time unknown", table: "RoutineRuns"))
        #expect(RoutineRunWording.viewerTime(bare, clock: clock) == nil)
    }
}
