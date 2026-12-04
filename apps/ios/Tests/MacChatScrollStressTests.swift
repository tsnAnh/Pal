#if os(macOS)
import AppKit
import Foundation
import PalChat
import Testing

@testable import Pal

@MainActor
private final class ScrollStressStage {
    let model: ChatModel
    let host: MacChatBenchHost
    let probe: OpenJumpProbe
    let draft: MacChatBenchDraft
    let scroll: ChatScrollController
    var world: RebuildWorld
    private var version: UInt64 = 10
    private var trail: [String] = []

    init(streaming: Bool) async throws {
        let environment = try MacChatBenchSession.environment()
        let draft = MacChatBenchDraft()
        var world = OpenJumpFixture.world(100..<160, running: streaming)
        if streaming {
            world.rows.append((UInt64(1_160), rebuildAssistant("a-stream", "[160] Looking into it now.", streaming: true, at: rebuildAt(160 * 90))))
        }
        let scroll = ChatScrollController()
        self.draft = draft
        self.scroll = scroll
        self.world = world
        model = environment.model
        host = MacChatBenchHost(root: environment.surface(draft: draft, scroll: scroll), size: MacChatBench.pane)
        probe = OpenJumpProbe(host: host)
        try await Task.sleep(for: .milliseconds(20))
        probe.phase = "open"
        probe.muted = true
        model.applyPhase(.live(lastSequence: 1, replayEpoch: "e"))
        model.apply(world.snapshot(version: version))
        try await step(60)
        probe.muted = false
    }

    func step(_ frames: Int = 1) async throws {
        for _ in 0..<frames {
            try await probe.step()
            let distance = (scroll.machine.distanceFromBottom ?? -1) / 10
            trail.append("\(probe.phase) \(scroll.machine.state.name) anchor=\(scroll.sizeAnchor == .top ? "top" : "bottom") "
                + "user=\(scroll.machine.isUserScrolling) hold=\(scroll.aboveHold != nil) older=\(scroll.olderIsLoading) "
                + "distance~\(Int(distance.rounded()) * 10)")
        }
    }

    var scrollTrail: String {
        var runs: [(range: ClosedRange<Int>, text: String)] = []
        for (index, text) in trail.enumerated() {
            if let last = runs.last, last.text == text {
                runs[runs.count - 1].range = last.range.lowerBound...(index + 1)
            } else {
                runs.append(((index + 1)...(index + 1), text))
            }
        }
        return runs.map { "TRAIL frames \($0.range.lowerBound)-\($0.range.upperBound) \($0.text)" }.joined(separator: "\n")
    }

    var failure: Comment { Comment(rawValue: probe.summary + "\n" + scrollTrail) }

    func push() {
        version += 1
        model.apply(world.snapshot(version: version))
    }

    private static let chunk = 300.0

    func flingUp(steps: Int, olderPageAt landing: Int, points: Double = 50) async throws -> [String] {
        probe.muted = true
        var jumps: [String] = []
        for index in 0..<steps {
            if index == landing {
                world = OpenJumpFixture.world(70..<160)
                push()
            }
            let before = probe.sample()
            host.liveScroll(NSScrollView.willStartLiveScrollNotification)
            host.scroll(by: points)
            try await step()
            let after = probe.sample()
            let viewport = CGRect(origin: .zero, size: host.view.bounds.size)
            let moved = after.rows.compactMap { tag, rect -> (tag: Int, by: Double)? in
                guard let was = before.rows[tag], viewport.intersects(rect), viewport.intersects(was) else { return nil }
                return (tag, rect.midY - was.midY)
            }
            let strayed = moved.filter { abs($0.by - points) > Self.chunk }
            guard moved.isEmpty || !strayed.isEmpty, index >= landing, index < landing + 4 else { continue }
            let what = moved.isEmpty ? "no row stayed in view" : strayed.map { "row \($0.tag) moved \(Int($0.by))pt" }.joined(separator: ", ")
            jumps.append("step \(index) after the older page: \(what) (document \(Int(after.document - before.document))pt)")
        }
        host.liveScroll(NSScrollView.didEndLiveScrollNotification)
        try await step(30)
        return jumps
    }

    func readHistory(points: Double = 1500) async throws {
        probe.muted = true
        for _ in 0..<Int(points / 50) {
            host.liveScroll(NSScrollView.willStartLiveScrollNotification)
            host.scroll(by: 50)
            try await step()
        }
        host.liveScroll(NSScrollView.didEndLiveScrollNotification)
        try await step(30)
        probe.muted = false
        try await step(2)
    }
}

@MainActor
@Suite("Mac chat scroll stress (trace only)", .serialized)
struct MacChatScrollStressTests {
    @Test("reading history while the newest reply streams and then finishes keeps the visible rows still")
    func streamingWhileReading() async throws {
        let stage = try await ScrollStressStage(streaming: true)
        defer { stage.host.close() }
        try await stage.readHistory()
        stage.probe.phase = "stream-while-reading"
        var text = "[160] Looking into it now."
        for index in 0..<120 {
            text += MacChatBenchFixture.streamDelta(at: index)
            let grown = text
            stage.world.editLast { $0.content = .assistant(text: grown, reasoning: "", isStreaming: true) }
            stage.push()
            try await stage.step()
        }
        stage.probe.phase = "stream-finishes"
        let finished = text
        stage.world.editLast { $0.content = .assistant(text: finished, reasoning: "", isStreaming: false) }
        stage.world.isRunning = false
        stage.push()
        try await stage.step(60)
        #expect(stage.probe.events.isEmpty, stage.failure)
    }

    @Test("reading history while the composer grows to eight lines and shrinks keeps the visible rows still")
    func composerGrowsWhileReading() async throws {
        let stage = try await ScrollStressStage(streaming: false)
        defer { stage.host.close() }
        try await stage.readHistory()
        stage.probe.phase = "composer-grows"
        for lines in 1...8 {
            stage.draft.text = Array(repeating: "draft line", count: lines).joined(separator: "\n")
            try await stage.step(6)
        }
        stage.probe.phase = "composer-shrinks"
        stage.draft.text = ""
        try await stage.step(60)
        #expect(stage.probe.events.isEmpty, stage.failure)
    }

    @Test("an older page that lands while the reader flings up leaves the rows under the reader where the fling puts them")
    func olderPageLandsMidFling() async throws {
        let stage = try await ScrollStressStage(streaming: false)
        defer { stage.host.close() }
        let jumps = try await stage.flingUp(steps: 24, olderPageAt: 14)
        #expect(jumps.isEmpty, Comment(rawValue: jumps.joined(separator: "\n") + "\n" + stage.scrollTrail))
    }
}
#endif
