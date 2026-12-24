import Foundation
import PalProtocol
import Testing

@testable import PalReport

struct ReportOutboxTests {
    private func report(
        key: String = ReportBuilder.newKey(), account: String = "account-one", chat: String? = nil,
        createdAt: Date = Date(timeIntervalSince1970: 1_800_000_000)
    ) -> OutgoingReport {
        OutboxHarness.report(key: key, account: account, chat: chat, createdAt: createdAt)
    }

    private func outbox(
        _ directory: URL, _ gateway: ReportFakeGateway, account: String = "account-one", clock: ReportClock = ReportClock()
    ) -> ReportOutbox {
        OutboxHarness.outbox(directory, gateway, account: account, clock: clock)
    }

    private func withDirectory(_ body: (URL) async throws -> Void) async throws {
        try await OutboxHarness.withDirectory(body)
    }

    @Test func anOfflineReportIsKeptAndAFreshOutboxSendsItWithTheSameKey() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            let original = report()
            let first = outbox(directory, gateway)
            try await first.enqueue(original)
            await first.flush()
            #expect(await first.reports().first?.delivery == .waiting)

            let second = outbox(directory, gateway)
            #expect(await second.reports().map(\.key) == [original.key])
            #expect(await second.reports().first?.delivery == .waiting)
            gateway.set(.accept(41))
            await second.flush()
            #expect(await second.reports().first?.delivery == .sent(number: 41))
            let sent = gateway.calls("diag.problem.send")
            #expect(sent.last?["key"]?.stringValue == original.key)
            #expect(sent.last?["black_box"]?["body"]?.stringValue == "HEAVY-BODY-MARKER")
            #expect(sent.last == original.params())
        }
    }

    @Test func afterTheServerAcceptsItTheHeavyPayloadIsGoneFromDisk() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            let box = outbox(directory, gateway)
            try await box.enqueue(report(chat: ReportFixtures.chatLine))
            #expect(ReportFixtures.allFileText(in: directory).contains("HEAVY-BODY-MARKER"))
            #expect(ReportFixtures.allFileText(in: directory).contains(ReportFixtures.chatLine))
            gateway.set(.accept(5))
            await box.flush()
            let text = ReportFixtures.allFileText(in: directory)
            #expect(!text.contains("HEAVY-BODY-MARKER"))
            #expect(!text.contains(ReportFixtures.chatLine))
            let stored = try #require(await box.reports().first)
            #expect(stored.delivery == .sent(number: 5))
            #expect(stored.sentence == "the list went blank")
            let files = try FileManager.default.subpathsOfDirectory(atPath: directory.path)
            #expect(!files.contains { $0.hasSuffix("screenshot.bin") })
        }
    }

    @Test func withChatOffNeitherThePlainTextNorTheTokenReachesTheDisk() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            let box = outbox(directory, gateway)
            try await box.enqueue(ReportFixtures.make())
            let text = ReportFixtures.allFileText(in: directory)
            #expect(!text.contains(ReportFixtures.token))
            #expect(!text.contains(ReportFixtures.chatLine))
            #expect(!text.isEmpty)
        }
    }

    @Test func aServerRefusalFailsTheReportKeepsItAndRetryResendsIt() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            gateway.set(.refuse("invalid_params"))
            let box = outbox(directory, gateway)
            let original = report()
            try await box.enqueue(original)
            await box.flush()
            #expect(await box.reports().first?.delivery == .failed(reason: "invalid_params"))
            #expect(ReportFixtures.allFileText(in: directory).contains("HEAVY-BODY-MARKER"))
            await box.flush()
            #expect(gateway.calls("diag.problem.send").count == 1)

            gateway.set(.accept(12))
            await box.retry(original.key)
            #expect(await box.reports().first?.delivery == .sent(number: 12))
            #expect(gateway.calls("diag.problem.send").count == 2)
        }
    }

    @Test func retryLeavesAWaitingOrSentReportAlone() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            gateway.set(.accept(3))
            let box = outbox(directory, gateway)
            let original = report()
            try await box.enqueue(original)
            await box.flush()
            await box.retry(original.key)
            await box.retry("missing-key-000000000")
            #expect(gateway.calls("diag.problem.send").count == 1)
        }
    }

    @Test func concurrentFlushesSendTheReportOnce() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            gateway.set(.accept(9), delayMs: 80)
            let box = outbox(directory, gateway)
            try await box.enqueue(report())
            async let first: Void = box.flush()
            async let second: Void = box.flush()
            async let third: Void = box.flush()
            _ = await (first, second, third)
            #expect(gateway.calls("diag.problem.send").count == 1)
            #expect(await box.reports().first?.delivery == .sent(number: 9))
        }
    }

    @Test func theEleventhUnsentReportIsRefusedButRequeueingAKnownKeyIsFine() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            let box = outbox(directory, gateway)
            let reports = (0..<10).map { _ in report() }
            for item in reports { try await box.enqueue(item) }
            await #expect(throws: ReportOutbox.EnqueueError.tooManyUnsent) { try await box.enqueue(report()) }
            try await box.enqueue(reports[0])
            #expect(await box.reports().count == 10)
            gateway.set(.accept(1))
            await box.flush()
            try await box.enqueue(report())
            #expect(await box.reports().count == 11)
        }
    }

    @Test func aReportForAnotherAccountIsNeitherListedNorSent() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            gateway.set(.accept(2))
            let mine = outbox(directory, gateway, account: "account-one")
            try await mine.enqueue(report(account: "account-one"))
            let other = outbox(directory, gateway, account: "account-two")
            #expect(await other.reports().isEmpty)
            await other.flush()
            #expect(gateway.calls("diag.problem.send").isEmpty)
            await #expect(throws: ReportOutbox.EnqueueError.wrongAccount) { try await other.enqueue(report(account: "account-one")) }
            #expect(await mine.reports().count == 1)
        }
    }

    @Test func aKeyThatCouldEscapeTheFolderIsRefused() async throws {
        try await withDirectory { directory in
            let box = outbox(directory, ReportFakeGateway())
            await #expect(throws: ReportOutbox.EnqueueError.invalidReport) { try await box.enqueue(report(key: "../escape-00000000000")) }
            await #expect(throws: ReportOutbox.EnqueueError.invalidReport) { try await box.enqueue(report(key: "short")) }
        }
    }

    @Test func corruptFilesAreIgnoredAndRemoved() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            let box = outbox(directory, gateway)
            let good = report()
            try await box.enqueue(good)
            let broken = directory.appendingPathComponent("broken-key-00000000000")
            try FileManager.default.createDirectory(at: broken, withIntermediateDirectories: true)
            try Data("{not json".utf8).write(to: broken.appendingPathComponent("report.json"))
            let missing = directory.appendingPathComponent("missing-payload-0000")
            try FileManager.default.createDirectory(at: missing, withIntermediateDirectories: true)
            let fresh = outbox(directory, gateway)
            #expect(await fresh.reports().map(\.key) == [good.key])
            #expect(!FileManager.default.fileExists(atPath: broken.path))
            #expect(!FileManager.default.fileExists(atPath: missing.path))
        }
    }

    @Test func theStoredReportIsExcludedFromBackup() async throws {
        try await withDirectory { directory in
            let box = outbox(directory, ReportFakeGateway())
            let item = report()
            try await box.enqueue(item)
            let folder = directory.appendingPathComponent(item.key)
            #expect(try folder.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup == true)
            #expect(try directory.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup == true)
        }
    }

    @Test func reportsComeNewestFirst() async throws {
        try await withDirectory { directory in
            let box = outbox(directory, ReportFakeGateway())
            let old = report(createdAt: Date(timeIntervalSince1970: 1_700_000_000))
            let new = report(createdAt: Date(timeIntervalSince1970: 1_800_000_000))
            try await box.enqueue(old)
            try await box.enqueue(new)
            #expect(await box.reports().map(\.key) == [new.key, old.key])
        }
    }

    @Test func discardRemovesTheReportAndItsFiles() async throws {
        try await withDirectory { directory in
            let box = outbox(directory, ReportFakeGateway())
            let item = report()
            try await box.enqueue(item)
            await box.discard(item.key)
            #expect(await box.reports().isEmpty)
            #expect(!FileManager.default.fileExists(atPath: directory.appendingPathComponent(item.key).path))
        }
    }

    @Test func aDiscardDuringTheSendDoesNotBringTheReportBack() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            gateway.set(.accept(4), delayMs: 100)
            let box = outbox(directory, gateway)
            let item = report()
            try await box.enqueue(item)
            async let flushed: Void = box.flush()
            try await Task.sleep(for: .milliseconds(30))
            await box.discard(item.key)
            await flushed
            #expect(await box.reports().isEmpty)
            #expect(!FileManager.default.fileExists(atPath: directory.appendingPathComponent(item.key).path))
        }
    }
}
