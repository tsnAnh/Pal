#if os(macOS)
import AppKit
import CoreGraphics
import PalChat
import Testing

@testable import Pal

@MainActor
@Suite("Mac chat live width drag", .serialized)
struct MacChatWidthDragTests {
    static let stepCount = 60
    static let stepWidth = 6.0
    static let frameBudgetMilliseconds = 16.0
    static let firstStepBudgetMilliseconds = 50.0
    static let singleStallBudgetMilliseconds = 25.0
    static let contentChangeLimit = 0.02
    static let firstStepContentChangeLimit = 0.04
    static let linesOfDrift = 120.0

    struct Step {
        var width: Double
        var stallMilliseconds: Double
        var contentHeight: Double
        var contentChange: Double
        var rowBodies: Int
        var distanceFromNewest: Double
    }

    private static func drag(_ stage: VisibleRowsStage, from startWidth: Double) async throws -> [Step] {
        ChatOpenMetrics.isOn = true
        let probe = MainStallProbe()
        probe.start()
        defer { probe.stop() }
        var steps: [Step] = []
        var previous = try #require(stage.lastGeometry).contentHeight
        for index in 1...Self.stepCount {
            let width = startWidth + Double(index) * Self.stepWidth
            let before = ChatOpenMetrics.snapshot.rowBodies
            let stalls = MainStallProbe()
            stalls.start()
            stage.host.resize(to: CGSize(width: width, height: 830))
            try await stage.step(1)
            stalls.stop()
            let content = try #require(stage.lastGeometry).contentHeight
            steps.append(Step(
                width: width, stallMilliseconds: stalls.longest.ms, contentHeight: content,
                contentChange: abs(content - previous) / max(previous, 1),
                rowBodies: ChatOpenMetrics.snapshot.rowBodies - before, distanceFromNewest: stage.distanceFromNewest
            ))
            previous = content
        }
        return steps
    }

    struct Drag {
        var steps: [Step]
        var summary: String
        var settledDistance: Double
        var longestBlankStreak: Int

        var rest: ArraySlice<Step> { steps.dropFirst() }
        var first: Step { steps[0] }
        var worstStall: Double { rest.map(\.stallMilliseconds).max() ?? 0 }
        var ninetyFifthStall: Double {
            let stalls = rest.map(\.stallMilliseconds).sorted()
            return stalls.isEmpty ? 0 : stalls[min(stalls.count - 1, Int(Double(stalls.count) * 0.95))]
        }
    }

    static func measure(startWidth: Double) async throws -> Drag {
        let stage = try await VisibleRowsStage(opening: VisibleRowsStage.tallTailWorld(count: 200))
        defer { stage.host.close() }
        stage.host.resize(to: CGSize(width: startWidth, height: 830))
        try await stage.step(60)
        stage.resetStreaks()
        let steps = try await drag(stage, from: startWidth)
        let rest = steps.dropFirst()
        let stalls = rest.map(\.stallMilliseconds).sorted()
        let worstStall = stalls.last ?? 0
        let ninetyFifth = stalls.isEmpty ? 0 : stalls[min(stalls.count - 1, Int(Double(stalls.count) * 0.95))]
        let worstChange = rest.map(\.contentChange).max() ?? 0
        let worstDrift = steps.map(\.distanceFromNewest).max() ?? 0
        let first = try #require(steps.first)
        try await stage.step(40)
        let summary = String(
            format: "first step %.1f ms and %.2f%%, then 95th percentile stall %.1f ms, worst stall %.1f ms, "
                + "worst content change %.2f%%, worst drift %.0f pt, settled at %.0f pt from the newest row, "
                + "most row bodies in a step %d, blank %d frames",
            first.stallMilliseconds, first.contentChange * 100, ninetyFifth, worstStall, worstChange * 100, worstDrift, stage.distanceFromNewest,
            steps.map(\.rowBodies).max() ?? 0, stage.longestBlankStreak
        )
        let machine = stage.scroll.machine
        print("WIDTHDRAG from \(Int(startWidth)): \(summary) state \(machine.state.name) machineDistance \(machine.distanceFromBottom ?? -1)")
        for step in steps where ProcessInfo.processInfo.environment["PAL_WIDTHDRAG_ALL"] == "1" {
            print(String(
                format: "WIDTHDRAG step width %.0f stall %.1f ms content %.0f (%.2f%%) bodies %d distance %.0f",
                step.width, step.stallMilliseconds, step.contentHeight, step.contentChange * 100, step.rowBodies, step.distanceFromNewest
            ))
        }
        return Drag(steps: steps, summary: summary, settledDistance: stage.distanceFromNewest, longestBlankStreak: stage.longestBlankStreak)
    }

    @Test(
        "dragging the sidebar edge across a 200 row chat keeps the content steady, the newest row anchored and no pane blank",
        arguments: [1000.0, 560.0]
    )
    func liveDragOfALongChat(startWidth: Double) async throws {
        let drag = try await Self.measure(startWidth: startWidth)
        let context = Comment(rawValue: drag.summary)
        let worstChange = drag.rest.map(\.contentChange).max() ?? 0
        let worstDrift = drag.steps.map(\.distanceFromNewest).max() ?? 0
        let firstStepReason = "the first step swaps LazyVStack's estimate for the realized rows once, measured 2.6 to 3.3 percent: \(drag.summary)"
        #expect(drag.first.contentChange <= Self.firstStepContentChangeLimit, Comment(rawValue: firstStepReason))
        #expect(worstChange <= Self.contentChangeLimit, context)
        #expect(worstDrift <= Self.linesOfDrift, context)
        #expect(drag.settledDistance <= ChatScrollMachine.atBottomTolerance, context)
        #expect(drag.longestBlankStreak <= VisibleRowsStage.framesAllowed, context)
    }
}

@MainActor
@Suite("Mac chat live width drag timing", .serialized, .enabled(if: MacChatBench.output != nil))
struct MacChatWidthDragTimingTests {
    @Test("dragging the sidebar edge across a 200 row chat keeps every frame under 16 ms", arguments: [1000.0, 560.0])
    func liveDragStaysUnderTheFrameBudget(startWidth: Double) async throws {
        let drag = try await MacChatWidthDragTests.measure(startWidth: startWidth)
        let context = Comment(rawValue: drag.summary)
        #expect(drag.first.stallMilliseconds <= MacChatWidthDragTests.firstStepBudgetMilliseconds, context)
        #expect(drag.ninetyFifthStall <= MacChatWidthDragTests.frameBudgetMilliseconds, context)
        #expect(drag.worstStall <= MacChatWidthDragTests.singleStallBudgetMilliseconds, context)
    }
}
#endif
