import Foundation
import PalBlackBox
import PalDiagnostics
import Testing

private final class FakeReportSource: CrashReportSource {
    var reports: [PendingCrashReport]
    private(set) var discarded: [Int64] = []

    init(_ reports: [PendingCrashReport]) { self.reports = reports }

    func pending() -> [PendingCrashReport] { reports }
    func discard(_ ids: [Int64]) { discarded += ids }
}

private enum Fixture {
    static let token = "sk-live-FAKE-TOKEN-8842"
    static let line = "made-up private chat line 7731"

    static func image(_ name: String, base: UInt64) -> [String: Any] {
        ["name": name, "image_addr": base, "uuid": "AAAAAAAA-0000-0000-0000-000000000001", "image_size": 4096]
    }

    static func frame(_ address: UInt64, base: UInt64, name: String, symbol: String?) -> [String: Any] {
        var frame: [String: Any] = ["instruction_addr": address, "object_addr": base, "object_name": name]
        if let symbol { frame["symbol_name"] = symbol }
        return frame
    }

    static func report(
        error: [String: Any], at timestamp: String = "2026-01-02T03:04:05.250000Z", extra: [String: Any] = [:]
    ) -> [String: Any] {
        let main = (0..<130).map { frame(0x1000 + UInt64($0), base: 0x1000, name: "Pal", symbol: "$s3Pal4MainV\($0)") }
        let worker = (0..<40).map { frame(0x2000 + UInt64($0), base: 0x2000, name: "libsystem_kernel.dylib", symbol: nil) }
        var report: [String: Any] = [
            "report": ["id": "r1", "timestamp": timestamp, "type": "standard"],
            "crash": [
                "error": error,
                "threads": [
                    ["index": 1, "crashed": false, "name": "com.example.worker", "backtrace": ["contents": worker]],
                    ["index": 0, "crashed": true, "backtrace": ["contents": main]],
                ],
            ],
            "binary_images": [
                image("/private/var/containers/Bundle/Application/ABC/Pal.app/Pal", base: 0x1000),
                image("/usr/lib/system/libsystem_kernel.dylib", base: 0x2000),
            ],
            "system": [
                "CFBundleShortVersionString": "1.0", "CFBundleVersion": "260101.1200", "system_name": "iOS",
                "system_version": "26.1", "machine": "iPhone17,1",
                "application_stats": ["application_in_foreground": true, "active_time_since_launch": 12.5, "background_time_since_launch": 1.5],
                "app_memory": ["memory_footprint": 123_456_789],
                "device_app_hash": "DEVICE-HASH-DO-NOT-KEEP",
            ],
            "user": ["session": Fixture.token],
        ]
        report.merge(extra) { _, new in new }
        return report
    }

    static var nsException: [String: Any] { [
        "type": "nsexception", "signal": ["name": "SIGABRT", "signal": 6], "mach": ["exception_name": "EXC_CRASH"],
        "nsexception": ["name": "NSRangeException"],
        "reason": "*** -[__NSArrayI objectAtIndex:]: index 5 beyond bounds [0 .. 2] for \"\(line)\" with token \(token)",
    ] }

    static func hang(startNanos: UInt64 = 1_000_000_000, endNanos: UInt64, recovered: Bool?) -> [String: Any] {
        var hang: [String: Any] = ["hang_start_nanos": startNanos, "hang_end_nanos": endNanos]
        if let recovered { hang["hang_recovered"] = recovered }
        return ["type": "hang", "hang": hang]
    }
}

struct BlackBoxCrashFormatTests {
    @Test func aVersionOneFileWithoutACrashStillDecodes() throws {
        let json = """
        {"version":1,"platform":"iOS","capturedAt":1800000000,"durationMs":5000,
         "limits":{"windowMs":120000,"maxEvents":1500,"maxEncodedBytes":262144,"maxMemoryBytes":1048576,
                   "maxPlainCharacters":4000,"eventBudgetMicros":2000,"strikesToPause":3,"pauseMs":10000},
         "stats":{"evicted":0,"overruns":0,"pauses":0,"skipped":0},
         "entries":[{"t":100,"event":{"tap":{"input":"composer"}}}],
         "marks":[{"kind":"inputTapNoFocus","at":100,"key":"composer"}]}
        """
        let snapshot = try BlackBoxSnapshot.decode(Data(json.utf8))
        #expect(snapshot.version == 1)
        #expect(snapshot.crash == nil)
        #expect(snapshot.entries.count == 1)
    }

    @Test func aRecordingWithoutACrashEncodesNoCrashKey() throws {
        let run = BlackBoxScenario()
        run.box.tap(input: "composer")
        let json = try #require(String(data: try run.box.snapshot().encoded(), encoding: .utf8))
        #expect(!json.contains("\"crash\""))
    }

    @Test func aCrashRoundTripsThroughTheFile() throws {
        let crash = try #require(BlackBoxCrash(report: Fixture.report(error: Fixture.nsException)))
        let snapshot = BlackBoxSnapshot(
            platform: "iOS", capturedAt: Date(timeIntervalSince1970: 1_800_000_000), durationMs: 10, limits: .standard,
            stats: BlackBoxStats(), entries: [], crash: crash
        )
        let decoded = try BlackBoxSnapshot.decode(try snapshot.encoded())
        #expect(decoded.crash == crash)
        #expect(decoded.version == 1)
    }

    @Test func aFutureCrashKindAndAnUnreadableCrashDoNotMakeTheRecordingUnreadable() throws {
        let base = try JSONSerialization.jsonObject(with: BlackBoxScenario().box.snapshot().encoded()) as? [String: Any] ?? [:]
        var future = base
        future["crash"] = ["kind": "somethingNew", "occurredAt": 1_800_000_000, "cause": [:], "environment": [:], "threadCount": 0, "threads": [], "images": []]
        let decodedFuture = try BlackBoxSnapshot.decode(JSONSerialization.data(withJSONObject: future))
        #expect(decodedFuture.crash?.kind == .unknown)
        var broken = base
        broken["crash"] = ["kind": 7]
        let decodedBroken = try BlackBoxSnapshot.decode(JSONSerialization.data(withJSONObject: broken))
        #expect(decodedBroken.crash == nil)
    }

    @Test func aNewerVersionIsStillRefused() throws {
        var object = try #require(JSONSerialization.jsonObject(with: BlackBoxScenario().box.snapshot().encoded()) as? [String: Any])
        object["version"] = BlackBoxSnapshot.currentVersion + 1
        #expect(throws: BlackBoxSnapshot.DecodeError.unsupportedVersion(BlackBoxSnapshot.currentVersion + 1)) {
            try BlackBoxSnapshot.decode(JSONSerialization.data(withJSONObject: object))
        }
    }
}

struct BlackBoxCrashReportTests {
    @Test func aCrashKeepsTheCauseTheCrashedThreadAndOnlyTheImagesItNames() throws {
        let crash = try #require(BlackBoxCrash(report: Fixture.report(error: Fixture.nsException)))
        #expect(crash.kind == .crash)
        #expect(crash.cause.signal == "SIGABRT")
        #expect(crash.cause.machException == "EXC_CRASH")
        #expect(crash.cause.exceptionName == "NSRangeException")
        #expect(crash.environment.appBuild == "260101.1200")
        #expect(crash.environment.secondsSinceLaunch == 14)
        #expect(crash.threadCount == 2)
        #expect(crash.threads.first?.crashed == true)
        #expect(crash.threads.first?.frames.count == BlackBoxCrash.crashedFrameLimit)
        #expect(crash.threads.first?.framesOmitted == 2)
        #expect(crash.threads.last?.frames.count == BlackBoxCrash.otherFrameLimit)
        #expect(crash.images.map(\.name) == ["Pal", "libsystem_kernel.dylib"])
        #expect(crash.occurredAt == Date(timeIntervalSince1970: 1_767_323_045.25))
    }

    @Test func everyFrameInAnImageKeepsTheImageUUIDAndItsOffsetSoADebugSymbolFileCanNameIt() throws {
        let crash = try #require(BlackBoxCrash(report: Fixture.report(error: Fixture.nsException)))
        let frames = try #require(crash.threads.first?.frames)
        for (index, frame) in frames.enumerated() {
            let image = try #require(frame.image.map { crash.images[$0] })
            #expect(image.uuid == "AAAAAAAA-0000-0000-0000-000000000001")
            #expect(frame.offset == "0x" + String(index, radix: 16))
            #expect(frame.symbol?.hasPrefix("$s3Pal4MainV") == true)
        }
        let unnamed = try #require(crash.threads.last?.frames.first)
        #expect(unnamed.symbol == nil)
        #expect(unnamed.offset == "0x0")
    }

    @Test func noTokenChatTextPathOrDeviceHashReachesTheEncodedCrash() throws {
        let crash = try #require(BlackBoxCrash(report: Fixture.report(error: Fixture.nsException)))
        let json = try #require(String(data: JSONEncoder().encode(crash), encoding: .utf8))
        for secret in [Fixture.token, "8842", Fixture.line, "7731", "DEVICE-HASH", "/private/var", "Bundle/Application", "Pal.app"] {
            #expect(!json.contains(secret))
        }
        #expect(crash.cause.reason?.contains("index 5 beyond bounds") == true)
        #expect(crash.cause.reasonLength == (Fixture.nsException["reason"] as? String)?.count)
    }

    @Test func aReasonFromAnExceptionOutsideTheReadableListKeepsOnlyItsLength() throws {
        var error = Fixture.nsException
        error["nsexception"] = ["name": "MyAppSpecificException"]
        let crash = try #require(BlackBoxCrash(report: Fixture.report(error: error)))
        #expect(crash.cause.reason == nil)
        #expect(crash.cause.reasonLength != nil)
    }

    @Test func aSwiftRuntimeMessageIsReadFromTheCrashInfoOfTheImages() throws {
        var report = Fixture.report(error: ["type": "mach", "mach": ["exception_name": "EXC_BREAKPOINT"], "signal": ["name": "SIGTRAP"]])
        var images = report["binary_images"] as? [[String: Any]] ?? []
        images[0]["crash_info_message"] = "Swift/ContiguousArrayBuffer.swift:695: Fatal error: Index out of range\n"
        report["binary_images"] = images
        let crash = try #require(BlackBoxCrash(report: report))
        #expect(crash.cause.reason == "Swift/ContiguousArrayBuffer.swift:695: Fatal error: Index out of range")
    }

    @Test func aFreezeKeepsItsLengthAndWhetherItRecovered() throws {
        let killed = try #require(BlackBoxCrash(report: Fixture.report(error: Fixture.hang(endNanos: 7_000_000_000, recovered: nil))))
        #expect(killed.kind == .freeze)
        #expect(killed.freezeMs == 6_000)
        #expect(killed.recovered == false)
        let recovered = try #require(BlackBoxCrash(report: Fixture.report(error: Fixture.hang(endNanos: 4_000_000_000, recovered: true))))
        #expect(recovered.recovered == true)
        #expect(recovered.freezeMs == 3_000)
    }

    @Test func aShortStallIsNotAFreeze() {
        #expect(BlackBoxCrash(report: Fixture.report(error: Fixture.hang(endNanos: 1_600_000_000, recovered: true))) == nil)
    }

    @Test func onlyMemoryAndSimilarTerminationsAreReported() throws {
        func termination(_ reason: String) -> [String: Any] {
            Fixture.report(error: ["type": "termination", "termination_reason": reason])
        }
        #expect(BlackBoxCrash(report: termination("unexplained")) == nil)
        #expect(BlackBoxCrash(report: termination("os_upgrade")) == nil)
        #expect(BlackBoxCrash(report: termination("reboot")) == nil)
        let memory = try #require(BlackBoxCrash(report: termination("memory_limit")))
        #expect(memory.kind == .termination)
        #expect(memory.cause.termination == "memory_limit")
    }

    @Test func aMalformedReportYieldsNoCrashAndNeverTraps() {
        #expect(BlackBoxCrash(report: [:]) == nil)
        #expect(BlackBoxCrash(report: ["crash": "nope"]) == nil)
        #expect(BlackBoxCrash(report: ["crash": ["error": 5]]) == nil)
        let sparse = BlackBoxCrash(report: ["crash": ["error": ["type": "mach"], "threads": [["backtrace": 4]]], "binary_images": "x", "system": []])
        #expect(sparse?.kind == .crash)
        #expect(sparse?.threads.first?.frames == [])
    }

    @Test func aLongRunOfTokenLikeCharactersAndSecretWordsAreScrubbed() {
        let scrubbed = BlackBoxCrash.scrubbed("failed with password hunter2 and key AbCdEfGhIjKlMnOpQrStUvWxYz0123 then 'quoted' words")
        #expect(scrubbed?.contains("hunter2") == false)
        #expect(scrubbed?.contains("AbCdEf") == false)
        #expect(scrubbed?.contains("quoted") == false)
        #expect((BlackBoxCrash.scrubbed(String(repeating: "x ", count: 400))?.count ?? 0) >= BlackBoxCrash.reasonLimit - 1)
    }
}

struct BlackBoxCrashIngestTests {
    private func directory() throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("blackbox-crash-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    private func recordedRun(into live: URL) async -> BlackBoxSnapshot {
        let run = BlackBoxScenario()
        run.box.tap(input: "composer")
        run.box.send(key: "sub-1", text: Fixture.line)
        let snapshot = run.box.snapshot()
        await BlackBoxStore(fileURL: live).write(snapshot)
        return snapshot
    }

    @Test func aCrashEndsUpBesideTheLastRecordingAndTheReportIsDiscarded() async throws {
        let folder = try directory()
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = folder.appendingPathComponent(BlackBoxStore.fileName)
        let recorded = await recordedRun(into: live)
        let liveBytes = try Data(contentsOf: live)
        let source = FakeReportSource([PendingCrashReport(id: 4, report: Fixture.report(error: Fixture.nsException))])

        let crash = BlackBoxCrashIngest.run(source: source, liveFile: live)

        #expect(crash?.kind == .crash)
        #expect(source.discarded == [4])
        #expect(try Data(contentsOf: live) == liveBytes)
        let saved = try #require(await BlackBoxStore(fileURL: live).loadCrashed())
        #expect(saved.crash == crash)
        #expect(saved.entries == recorded.entries)
        let onDisk = try String(contentsOf: BlackBoxStore.crashedURL(besides: live), encoding: .utf8)
        for secret in [Fixture.token, Fixture.line, "7731", "8842"] { #expect(!onDisk.contains(secret)) }
        #expect(onDisk.contains("\"length\":\(Fixture.line.count)"))
    }

    @Test func aRecordingFromAnEarlierRunIsNotPassedOffAsTheCrashedRuns() async throws {
        let folder = try directory()
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = folder.appendingPathComponent(BlackBoxStore.fileName)
        let recorded = await recordedRun(into: live)
        let started = recorded.capturedAt.timeIntervalSince1970
        func ingest(processStart: Double) -> BlackBoxSnapshot? {
            var report = Fixture.report(error: Fixture.nsException)
            var system = report["system"] as? [String: Any] ?? [:]
            system["process_start_wall_clock_ns"] = UInt64(processStart * 1_000_000_000)
            report["system"] = system
            BlackBoxCrashIngest.run(source: FakeReportSource([PendingCrashReport(id: 1, report: report)]), liveFile: live)
            return BlackBoxStore.read(BlackBoxStore.crashedURL(besides: live))
        }
        #expect(ingest(processStart: started - 60)?.entries == recorded.entries)
        #expect(ingest(processStart: started + 60)?.entries.isEmpty == true)
    }

    @Test func theNewestOfSeveralReportsWinsAndAllAreDiscarded() async throws {
        let folder = try directory()
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = folder.appendingPathComponent(BlackBoxStore.fileName)
        let older = Fixture.report(error: Fixture.hang(endNanos: 9_000_000_000, recovered: true), at: "2026-01-02T03:00:00Z")
        let newer = Fixture.report(error: Fixture.nsException, at: "2026-01-02T03:10:00Z")
        let noise = Fixture.report(error: Fixture.hang(endNanos: 1_300_000_000, recovered: true), at: "2026-01-02T03:20:00Z")
        let source = FakeReportSource([1, 2, 3].map { PendingCrashReport(id: Int64($0), report: [older, newer, noise][$0 - 1]) })

        let crash = BlackBoxCrashIngest.run(source: source, liveFile: live)

        #expect(crash?.kind == .crash)
        #expect(source.discarded.sorted() == [1, 2, 3])
    }

    @Test func reportsThatAreNotWorthKeepingWriteNothingAndAreDiscarded() async throws {
        let folder = try directory()
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = folder.appendingPathComponent(BlackBoxStore.fileName)
        let source = FakeReportSource([PendingCrashReport(id: 9, report: Fixture.report(error: Fixture.hang(endNanos: 1_400_000_000, recovered: true)))])
        #expect(BlackBoxCrashIngest.run(source: source, liveFile: live) == nil)
        #expect(source.discarded == [9])
        #expect(!FileManager.default.fileExists(atPath: BlackBoxStore.crashedURL(besides: live).path))
    }

    @Test func aMissingOrUnreadableLastRecordingStillKeepsTheCrashAndIsLeftAlone() async throws {
        let folder = try directory()
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = folder.appendingPathComponent(BlackBoxStore.fileName)
        try Data("not json".utf8).write(to: live)
        let source = FakeReportSource([PendingCrashReport(id: 1, report: Fixture.report(error: Fixture.nsException))])
        #expect(BlackBoxCrashIngest.run(source: source, liveFile: live)?.kind == .crash)
        #expect(try Data(contentsOf: live) == Data("not json".utf8))
        let saved = try #require(BlackBoxStore.read(BlackBoxStore.crashedURL(besides: live)))
        #expect(saved.entries.isEmpty)
        #expect(saved.crash != nil)
    }

    @Test func aCrashThatCannotBeSavedKeepsItsReportForTheNextLaunchAndLeavesTheRecordingReadable() async throws {
        let folder = try directory()
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = folder.appendingPathComponent(BlackBoxStore.fileName)
        _ = await recordedRun(into: live)
        try FileManager.default.createDirectory(at: BlackBoxStore.crashedURL(besides: live), withIntermediateDirectories: true)
        let source = FakeReportSource([PendingCrashReport(id: 1, report: Fixture.report(error: Fixture.nsException))])
        let log = DiagnosticRecorder()

        #expect(BlackBoxCrashIngest.run(source: source, liveFile: live, diagnostics: log.diagnostics) == nil)

        #expect(source.discarded.isEmpty)
        #expect(await BlackBoxStore(fileURL: live).load() != nil)
        #expect(log.transcript.contains("retry next launch"))
    }

    @Test func nothingPendingTouchesNothing() async throws {
        let folder = try directory()
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = folder.appendingPathComponent(BlackBoxStore.fileName)
        #expect(BlackBoxCrashIngest.run(source: FakeReportSource([]), liveFile: live) == nil)
        #expect(try FileManager.default.contentsOfDirectory(atPath: folder.path).isEmpty)
    }

    @Test func theSavedCrashCanBeClearedWithoutTouchingTheLiveRecording() async throws {
        let folder = try directory()
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = folder.appendingPathComponent(BlackBoxStore.fileName)
        _ = await recordedRun(into: live)
        BlackBoxCrashIngest.run(source: FakeReportSource([PendingCrashReport(id: 1, report: Fixture.report(error: Fixture.nsException))]), liveFile: live)
        let store = BlackBoxStore(fileURL: live)
        #expect(await store.loadCrashed() != nil)
        await store.clearCrashed()
        #expect(await store.loadCrashed() == nil)
        #expect(await store.load() != nil)
    }
}

struct BlackBoxCheckpointTests {
    private func waitUntil(_ condition: () -> Bool) async -> Bool {
        for _ in 0..<200 {
            if condition() { return true }
            try? await Task.sleep(for: .milliseconds(10))
        }
        return condition()
    }

    @Test func aRecordingIsSavedWhileTheAppKeepsRunningAndOnlyWhenSomethingChanged() async throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("checkpoint-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: url) }
        let box = BlackBox(store: BlackBoxStore(fileURL: url))
        box.startCheckpointing(every: .milliseconds(20))
        defer { box.stopCheckpointing() }

        box.tap(input: "composer")
        #expect(await waitUntil { FileManager.default.fileExists(atPath: url.path) })

        try FileManager.default.removeItem(at: url)
        try await Task.sleep(for: .milliseconds(150))
        #expect(!FileManager.default.fileExists(atPath: url.path))

        box.tap(input: "composer")
        #expect(await waitUntil { FileManager.default.fileExists(atPath: url.path) })
    }
}
