#if os(macOS)
import AppKit
import Foundation
import Testing

@testable import Pal

@MainActor
@Suite("Mac chat scroll livelock", .serialized)
struct MacChatScrollLivelockTests {
    private static let sessions = 4
    private static let rounds = 150
    private static let shortPane = CGSize(width: 900, height: 520)

    @Test("a composer that grows in a short pane while the chat chases the newest edge never stalls the main thread", arguments: [false, true])
    func growingComposerWhileChasingTheNewestEdge(animated: Bool) async throws {
        _ = MacChatBench.activity
        let watchdog = MacChatBenchWatchdog.shared
        for _ in 0..<Self.sessions {
            let session = MacChatBenchSession(environment: try MacChatBenchSession.environment(), streamingTail: false)
            defer { session.close() }
            try await expectRestAtNewest(session, "open")
            var generator = RebuildSplitMix(state: 99)
            session.host.resize(to: Self.shortPane)
            for _ in 0..<10 { try await session.host.drawFrame() }
            for round in 0..<Self.rounds {
                watchdog.arm("composer growth round \(round)")
                session.host.liveScroll(NSScrollView.willStartLiveScrollNotification)
                session.host.scroll(by: Double(100 + generator.next() % 900))
                session.host.liveScroll(NSScrollView.didEndLiveScrollNotification)
                for _ in 0..<Int(generator.next() % 3) { try await session.host.drawFrame() }
                session.scroll.jumpToBottom(animated: animated)
                let lines = 1 + Int(generator.next() % 9)
                session.draft.text = Array(repeating: "draft line", count: lines).joined(separator: "\n")
                for _ in 0..<Int(generator.next() % 4) { try await session.host.drawFrame() }
                watchdog.disarm()
            }
            try await expectRestAtNewest(session, "after the last round")
        }
    }

    private func expectRestAtNewest(_ session: MacChatBenchSession, _ moment: String) async throws {
        MacChatBenchWatchdog.shared.arm(moment)
        defer { MacChatBenchWatchdog.shared.disarm() }
        let frames = try await session.host.framesToRestAtNewest(maxFrames: MacChatBench.settleFrames)
        let rest = "\(moment): \(session.scroll.machine.state.name), \(session.scroll.machine.distanceFromBottom ?? -1) pt from the newest row"
        #expect(frames < MacChatBench.settleFrames, Comment(rawValue: rest))
    }
}
#endif
