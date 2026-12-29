import Foundation
import PalProtocol
import Synchronization
import Testing

@testable import PalReport

struct ReportOutboxStatusTests {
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

    @Test func changesAnnounceEveryMutation() async throws {
        try await withDirectory { directory in
            let box = outbox(directory, ReportFakeGateway())
            var iterator = box.changes().makeAsyncIterator()
            try await box.enqueue(report())
            let signal: Void? = await iterator.next()
            #expect(signal != nil)
        }
    }

    @Test func aRefreshThatArrivesDuringAPollWaitsAndThenReadsTheNewStatus() async throws {
        try await withDirectory { directory in
            let asked = AsyncStream.makeStream(of: Void.self)
            let answer = AsyncStream.makeStream(of: Void.self)
            let polls = Mutex(0)
            let box = ReportOutbox(directory: directory, accountID: "account-one") { method, _ in
                if method == OutgoingReport.sendMethod { return ["report": 7] }
                let poll = polls.withLock { count in
                    count += 1
                    return count
                }
                if poll == 1 {
                    asked.continuation.yield()
                    for await _ in answer.stream { break }
                }
                return ["report": 7, "state": .string(poll == 1 ? "fixing" : "new_build"), "joined": 0, "received_at": 1_800_000_000]
            }
            try await box.enqueue(report())
            await box.flush()

            let first = Task { await box.refreshStatuses() }
            for await _ in asked.stream { break }
            let second = Task {
                await box.refreshStatuses()
                return await box.reports().first?.status?.state
            }
            try await Task.sleep(for: .milliseconds(50))
            answer.continuation.yield()

            #expect(await second.value == .newBuild)
            await first.value
        }
    }

    @Test func statusRefreshRecordsWhenThisDeviceFirstSawEachStateAndStopsAtNewBuild() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            let clock = ReportClock()
            let box = outbox(directory, gateway, clock: clock)
            try await box.enqueue(report())
            gateway.set(.accept(7))
            await box.flush()
            let start = clock.now

            gateway.set(.status(state: "received", joined: 0, receivedAt: 1_800_000_050))
            await box.refreshStatuses()
            clock.advance(60)
            gateway.set(.status(state: "fixing", joined: 2, receivedAt: 1_800_000_050))
            await box.refreshStatuses()
            clock.advance(60)
            await box.refreshStatuses()

            let stored = try #require(await box.reports().first)
            #expect(stored.status?.state == .fixing)
            #expect(stored.status?.joined == 2)
            #expect(stored.status?.receivedAt == Date(timeIntervalSince1970: 1_800_000_050))
            #expect(stored.firstSeen["received"] == start)
            #expect(stored.firstSeen["fixing"] == start.addingTimeInterval(60))

            gateway.set(.status(state: "new_build", joined: 2, receivedAt: 1_800_000_050))
            await box.refreshStatuses()
            let calls = gateway.calls("diag.problem.status").count
            await box.refreshStatuses()
            #expect(gateway.calls("diag.problem.status").count == calls)
            #expect(gateway.calls("diag.problem.status").first == ["report": 7])
        }
    }

    @Test func anUnknownReportNumberIsMarkedExpired() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            gateway.set(.accept(7))
            let box = outbox(directory, gateway)
            try await box.enqueue(report())
            await box.flush()
            gateway.set(.notFound)
            await box.refreshStatuses()
            #expect(await box.reports().first?.expired == true)
            let calls = gateway.calls("diag.problem.status").count
            await box.refreshStatuses()
            #expect(gateway.calls("diag.problem.status").count == calls)
        }
    }

    @Test func unsentReportsAreNotPolledAndAnOfflinePollKeepsTheStatus() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            let box = outbox(directory, gateway)
            try await box.enqueue(report())
            await box.refreshStatuses()
            #expect(gateway.calls("diag.problem.status").isEmpty)
            gateway.set(.accept(7))
            await box.flush()
            gateway.set(.offline)
            await box.refreshStatuses()
            #expect(await box.reports().first?.expired == false)
            #expect(await box.reports().first?.status == nil)
        }
    }

    @Test func pruneKeepsTwentySentReportsAndThirtyDays() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            gateway.set(.accept(1))
            let clock = ReportClock()
            let box = outbox(directory, gateway, clock: clock)
            var keys: [String] = []
            for index in 0..<24 {
                let item = report(createdAt: clock.now.addingTimeInterval(Double(index)))
                keys.append(item.key)
                try await box.enqueue(item)
                await box.flush()
            }
            await box.prune()
            let kept = await box.reports().map(\.key)
            #expect(kept.count == 20)
            #expect(Set(kept) == Set(keys.suffix(20)))

            clock.advance(31 * 86_400)
            await box.prune()
            #expect(await box.reports().isEmpty)
            #expect(try FileManager.default.contentsOfDirectory(atPath: directory.path).isEmpty)
        }
    }

    @Test func pruneNeverDropsAReportThatIsNotSentYet() async throws {
        try await withDirectory { directory in
            let clock = ReportClock()
            let box = outbox(directory, ReportFakeGateway(), clock: clock)
            try await box.enqueue(report())
            clock.advance(90 * 86_400)
            await box.prune()
            #expect(await box.reports().count == 1)
        }
    }

    @Test func aSendInterruptedAfterTheServerAnsweredIsNotLostAcrossRelaunch() async throws {
        try await withDirectory { directory in
            let gateway = ReportFakeGateway()
            gateway.set(.accept(3))
            let first = outbox(directory, gateway)
            try await first.enqueue(report())
            await first.flush()
            let second = outbox(directory, gateway)
            #expect(await second.reports().first?.delivery == .sent(number: 3))
            await second.flush()
            #expect(gateway.calls("diag.problem.send").count == 1)
        }
    }
}
