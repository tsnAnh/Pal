import Foundation
import PalBotProfile
import PalProtocol
import PalTransport
import Testing

@Suite("Routine run history")
struct RoutineRunsTests {
    private func run(
        _ id: String, status: String, delivery: String? = nil, reason: String? = nil,
        scheduled: String? = nil, started: String? = "2026-12-31T07:00:04+07:00", output: Bool = false
    ) -> JSONValue {
        var row: [String: JSONValue] = ["run_id": .string(id), "status": .string(status), "has_output": .bool(output)]
        if let delivery { row["delivery"] = .string(delivery) }
        if let reason { row["reason"] = .string(reason) }
        if let scheduled { row["scheduled_at"] = .string(scheduled) }
        if let started { row["started_at"] = .string(started) }
        row["duration_seconds"] = .double(42)
        return .object(row)
    }

    @Test("each run reads as sent, silent, failed with its reason, not delivered, running, stopped or unclear")
    func outcomes() async throws {
        let bots = ScriptedBots()
        bots.script("cron.manage", ["success": true, "runs": [
            run("a", status: "succeeded", delivery: "sent", output: true),
            run("b", status: "succeeded", delivery: "silent"),
            run("c", status: "failed", reason: "Máy chủ dữ liệu thử nghiệm trả về lỗi 503."),
            run("d", status: "failed", reason: "  "),
            run("e", status: "succeeded", delivery: "not_sent"),
            run("f", status: "running"),
            run("g", status: "cancelled", reason: "cancelled on request"),
            run("h", status: "succeeded", delivery: "unconfirmed"),
            run("i", status: "succeeded"),
            run("j", status: "something-new"),
        ]])
        let runs = try await RoutineService(gateway: bots.gateway).history(routine: "r1", profile: "atlas")
        #expect(runs.map(\.outcome) == [
            .sent, .silent, .failed(reason: "Máy chủ dữ liệu thử nghiệm trả về lỗi 503."), .failed(reason: nil),
            .notDelivered, .running, .cancelled, .unclear, .unclear, .unclear,
        ])
        #expect(runs.first?.hasOutput == true)
        #expect(bots.calls.first?.params == ["action": "history", "name": "r1", "profile": "atlas"])
    }

    @Test("a run's time is its scheduled slot, or its start when nothing scheduled it")
    func runTime() async throws {
        let bots = ScriptedBots()
        bots.script("cron.manage", ["success": true, "runs": [
            run("slot", status: "succeeded", delivery: "sent", scheduled: "2026-12-31T00:00:00+00:00"),
            run("manual", status: "succeeded", delivery: "sent", started: "2026-12-30T09:15:30.250000+07:00"),
            run("unknown", status: "running", started: nil),
        ]])
        let runs = try await RoutineService(gateway: bots.gateway).history(routine: "r1", profile: "atlas")
        #expect(runs[0].time == Date(timeIntervalSince1970: 1_798_675_200))
        #expect(runs[0].scheduledAt != nil)
        #expect(runs[1].scheduledAt == nil)
        #expect(runs[1].time == runs[1].startedAt)
        #expect(runs[1].time != nil)
        #expect(runs[2].time == nil)
    }

    @Test("a routine with no runs yet is an empty history, a refused listing is an error")
    func emptyAndRefused() async throws {
        let empty = ScriptedBots()
        empty.script("cron.manage", ["success": true, "runs": []])
        #expect(try await RoutineService(gateway: empty.gateway).history(routine: "r1", profile: "atlas").isEmpty)

        let gone = ScriptedBots()
        gone.script("cron.manage", ["success": false, "error": "That routine no longer exists.", "reason": "not_found"])
        await #expect(throws: RoutineError.failed) {
            _ = try await RoutineService(gateway: gone.gateway).history(routine: "r1", profile: "atlas")
        }
    }

    @Test("a refused permission surfaces as permission denied so the app can drop what it showed")
    func revoked() async {
        let bots = ScriptedBots()
        bots.script("cron.manage") { _ in
            throw GatewayTransportError.rpc(RPCError(code: 4003, message: "permission_denied", data: ["reason": "permission_denied"]))
        }
        await #expect(throws: BotsError.permissionDenied) {
            _ = try await RoutineService(gateway: bots.gateway).history(routine: "r1", profile: "atlas")
        }
        await #expect(throws: BotsError.permissionDenied) {
            _ = try await RoutineService(gateway: bots.gateway).output(run: "a", routine: "r1", profile: "atlas")
        }
    }

    @Test("a run's result reads its own output, says when it was shortened, and when it is no longer kept")
    func output() async throws {
        let bots = ScriptedBots()
        bots.script("cron.manage", ["success": true, "run_id": "a", "output": "Đã gửi tóm tắt 14 đơn mới.", "truncated": true])
        let output = try await RoutineService(gateway: bots.gateway).output(run: "a", routine: "r1", profile: "atlas")
        #expect(output == RoutineRunOutput(text: "Đã gửi tóm tắt 14 đơn mới.", truncated: true))
        #expect(bots.calls.first?.params == ["action": "history_output", "name": "r1", "run_id": "a", "profile": "atlas"])

        let pruned = ScriptedBots()
        pruned.script("cron.manage", ["success": false, "error": "That run is no longer in the history.", "reason": "no_output"])
        await #expect(throws: RoutineRunOutputError.notKept) {
            _ = try await RoutineService(gateway: pruned.gateway).output(run: "a", routine: "r1", profile: "atlas")
        }

        let broken = ScriptedBots()
        broken.script("cron.manage", ["success": false, "error": "boom"])
        await #expect(throws: RoutineError.failed) {
            _ = try await RoutineService(gateway: broken.gateway).output(run: "a", routine: "r1", profile: "atlas")
        }
    }

    @Test("times show in the routine's zone, and the viewer's time only when the clock differs")
    func clock() throws {
        let vi = Locale(identifier: "vi_VN")
        let instant = Date(timeIntervalSince1970: 1_798_675_200)
        let tokyo = RoutineRunClock(routineZoneID: "Asia/Tokyo", viewerZone: try #require(TimeZone(identifier: "Asia/Ho_Chi_Minh")), locale: vi)
        #expect(tokyo.routineTime(instant).contains("09:00"))
        #expect(tokyo.viewerTime(instant)?.contains("07:00") == true)
        #expect(tokyo.viewerOffset(at: instant) == -7200)
        #expect(tokyo.offsetAmount(at: instant).contains("2"))

        let same = RoutineRunClock(routineZoneID: "Asia/Bangkok", viewerZone: try #require(TimeZone(identifier: "Asia/Ho_Chi_Minh")), locale: vi)
        #expect(same.viewerTime(instant) == nil)

        let unknown = RoutineRunClock(routineZoneID: "Mars/Olympus", viewerZone: try #require(TimeZone(identifier: "Asia/Ho_Chi_Minh")), locale: vi)
        #expect(unknown.viewerTime(instant) == nil)
        #expect(unknown.routineTime(instant).contains("07:00"))
    }
}
