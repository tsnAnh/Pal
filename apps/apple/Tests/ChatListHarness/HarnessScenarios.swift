import Foundation
import PalProtocol

@testable import Pal
@testable import PalChat

@MainActor
enum HarnessScenarios {
    private static let jumpButton = "scrollToBottomButton"
    private static let keyboardHeight = 336.0
    private static let keyboardFrames = 8

    private static func open(
        _ name: String, world: RebuildWorld, accessibility: Bool = false
    ) async throws -> HarnessRun {
        let stage = try await HarnessStage(world: world, usesAccessibility: accessibility)
        let run = HarnessRun(scenario: name, stage: stage)
        stage.push()
        let rest = try await stage.quiesce(minFrames: 240)
        if rest.distanceFromBottom > 0.5 { run.failures.append("opened \(rest.distanceFromBottom) pt above the newest row") }
        return run
    }

    private static func reading(
        _ name: String, world: RebuildWorld, viewports: Double = 1.5, accessibility: Bool = false
    ) async throws -> HarnessRun {
        let run = try await open(name, world: world, accessibility: accessibility)
        var away = try await run.stage.readUp(points: viewports * run.stage.size.height)
        for _ in 0..<Int(run.stage.size.height / 50) where away.topmostFullyVisible == nil {
            away = try await run.stage.readUp(points: 50)
        }
        if away.distanceFromBottom < run.stage.size.height / 2 {
            run.failures.append("the list pulled the reader back to \(Int(away.distanceFromBottom)) pt from the newest row before any event")
        }
        run.event = "reading"
        try await run.step()
        run.pickAnchor()
        return run
    }

    private static func finishFollowing(_ run: HarnessRun) async throws -> HarnessResultLine {
        let referencePixel = run.stage.host.backingPixel
        run.stage.close()
        try await run.resolveReferences()
        return HarnessOutput.finish(run, HarnessCriteria(tailAtRest: true, referencePixel: referencePixel))
    }

    private static func finishReading(_ run: HarnessRun) -> HarnessResultLine {
        run.stage.close()
        return HarnessOutput.finish(run, HarnessCriteria(anchorDrift: true))
    }

    private static func openScenario(_ name: String, world: RebuildWorld) async throws -> HarnessResultLine {
        let stage = try await HarnessStage(world: world)
        defer { stage.close() }
        let run = HarnessRun(scenario: name, stage: stage)
        let newest = world.rows.last.flatMap { HarnessFixture.tag(of: $0.item) }
        run.trackTail(newest: newest)
        run.requiresNewestVisible = false
        run.event = "apply \(world.rows.count) rows"
        stage.push()
        try await run.settle()
        if ProcessInfo.processInfo.environment["HARNESS_DEBUG"] != nil { stage.host.debugDump(); stage.host.debugShot(name) }
        let finalGap = run.records.last?.rawTail
        let finalDistance = run.sample.distanceFromBottom
        if finalDistance > 0.5 { run.failures.append("rest is \(finalDistance) pt above the newest row") }
        if finalGap == nil { run.failures.append("newest row never became visible") }
        run.assignTail { record in
            if record.atRest { return record.distance }
            guard let raw = record.rawTail, let finalGap else { return nil }
            return raw - finalGap
        }
        let moves = run.records.filter { !$0.atRest }.compactMap(\.tailGap)
        if let move = moves.map(abs).max(), move > 0.5 { run.failures.append("newest row moved \(move) pt after it first appeared") }
        run.notes.append("tailGap at rest is the scroll offset's distance from the newest edge; transient is the newest row's movement after first paint")
        return HarnessOutput.finish(run, HarnessCriteria(tailAtRest: true, blankLimit: 80))
    }

    static func openLongChat() async throws -> HarnessResultLine {
        try await openScenario("S1.openLongChat", world: HarnessFixture.world(count: 300))
    }

    static func openTallTail() async throws -> HarnessResultLine {
        try await openScenario("S11.openTallTail", world: HarnessFixture.tallTailWorld())
    }

    private static func growStream(_ run: HarnessRun, tag: Int, steps: Int = 25, framesPerStep: Int = 2) async throws {
        for step in 1...steps {
            run.event = "stream \(step)"
            run.stage.mutate { world in
                world.editLast { $0 = HarnessFixture.assistant(tag, text: HarnessFixture.streamedText(tag: tag, step: step), streaming: true) }
            }
            try await run.step(framesPerStep)
        }
        run.event = "stream finished"
        run.stage.mutate { world in
            world.isRunning = false
            world.editLast { $0 = HarnessFixture.assistant(tag, text: HarnessFixture.streamedText(tag: tag, step: steps), streaming: false) }
        }
        try await run.step()
    }

    static func streamFollowing() async throws -> HarnessResultLine {
        let run = try await open("S2.streamFollowing", world: HarnessFixture.world(count: 120, running: true, streamingTail: true), accessibility: true)
        run.countsBlank = false
        run.notes.append("blank is not reported: the streaming row is found through accessibility, not as a text view")
        run.trackTail()
        try await growStream(run, tag: 119)
        try await run.settle()
        return try await finishFollowing(run)
    }

    private static func appendMessages(_ run: HarnessRun, count: Int, framesEach: Int) async throws {
        for index in 1...count {
            run.event = "message \(index)"
            run.stage.mutate { world in world.append(HarnessFixture.assistant(HarnessFixture.nextTag(in: world))) }
            try await run.step(framesEach)
        }
    }

    static func streamWhileReading() async throws -> HarnessResultLine {
        let run = try await reading("S3.streamWhileReading", world: HarnessFixture.world(count: 120, running: true, streamingTail: true))
        try await growStream(run, tag: 119)
        try await appendMessages(run, count: 5, framesEach: 3)
        try await run.settle()
        return finishReading(run)
    }

    static func receiveWhileReading() async throws -> HarnessResultLine {
        let run = try await reading("S4.receiveWhileReading", world: HarnessFixture.world(count: 120))
        try await appendMessages(run, count: 10, framesEach: 3)
        try await run.settle()
        let badge = try await run.stage.host.waitForLabel(of: jumpButton, containing: "10")
        if badge?.contains("10") != true { run.failures.append("expected ten new messages, jump button said \(badge ?? "<no label>")") }
        return finishReading(run)
    }

    static func sendAtBottom() async throws -> HarnessResultLine {
        let run = try await open("S5.sendAtBottom", world: HarnessFixture.world(count: 60), accessibility: true)
        run.trackTail()
        run.event = "user row pending"
        run.stage.mutate { world in
            let tag = HarnessFixture.nextTag(in: world)
            world.append(HarnessFixture.user(tag, delivery: .sending))
        }
        try await run.step(6)
        run.event = "user row sent"
        run.stage.mutate { world in
            let tag = HarnessFixture.nextTag(in: world) - 1
            world.isRunning = true
            world.editLast { $0 = HarnessFixture.user(tag, delivery: .sent) }
        }
        try await run.step(6)
        run.event = "assistant reply"
        run.stage.mutate { world in
            world.isRunning = false
            world.append(HarnessFixture.assistant(HarnessFixture.nextTag(in: world)))
        }
        try await run.step(6)
        try await run.settle()
        return try await finishFollowing(run)
    }

    private static func shrinkViewport(_ run: HarnessRun) async throws {
        let full = run.stage.size.height
        let stepSize = keyboardHeight / Double(keyboardFrames)
        run.event = "keyboard show"
        for index in 1...keyboardFrames {
            run.stage.host.setHeight(full - stepSize * Double(index))
            try await run.step()
        }
        try await run.step(20)
        try await run.settle()
        run.event = "keyboard hide"
        for index in (0..<keyboardFrames).reversed() {
            run.stage.host.setHeight(full - stepSize * Double(index))
            try await run.step()
        }
        try await run.step(20)
        try await run.settle()
    }

    static func keyboardAtBottom() async throws -> HarnessResultLine {
        let run = try await open("S6.keyboardAtBottom", world: HarnessFixture.world(count: 60))
        run.trackTail()
        run.notes.append("keyboard stand-in: the host viewport height shrinks by \(Int(keyboardHeight)) pt over \(keyboardFrames) frames, then restores")
        try await shrinkViewport(run)
        return try await finishFollowing(run)
    }

    static func keyboardWhileReading() async throws -> HarnessResultLine {
        let run = try await reading("S6b.keyboardWhileReading", world: HarnessFixture.world(count: 100))
        run.notes.append("keyboard stand-in: the host viewport height shrinks by \(Int(keyboardHeight)) pt over \(keyboardFrames) frames, then restores")
        try await shrinkViewport(run)
        return finishReading(run)
    }

    static func pageOlder() async throws -> HarnessResultLine {
        let run = try await open("S7.pageOlder", world: HarnessFixture.world(count: 80, older: .more))
        let host = run.stage.host
        host.beginUserScroll()
        var atTop = false
        for _ in 0..<600 {
            host.scrollTowardOlder(by: 150)
            let sample = try await run.stage.frame()
            if sample.visibleTags.contains(0) {
                atTop = true
                break
            }
        }
        host.endUserScroll()
        if !atTop { run.failures.append("never reached the oldest row") }
        try await run.stage.frames(40)
        try await run.stage.quiesce()
        run.event = "at top"
        try await run.step()
        run.pickAnchor()
        run.notes.append("the older-page request is not observed; the harness pushes the loading state and then the 50 older rows, as the gateway would")
        run.event = "older loading"
        run.stage.mutate { $0.older = .loading }
        try await run.step(20)
        run.event = "older rows arrive"
        run.stage.mutate { world in
            world.prepend(HarnessFixture.prependedHistory(count: 50, before: 0))
            world.older = .more
        }
        try await run.step(40)
        try await run.settle()
        return finishReading(run)
    }

    static func reconnectSnapshot() async throws -> HarnessResultLine {
        let run = try await reading("S8.reconnectSnapshot", world: HarnessFixture.world(count: 100), viewports: 3)
        run.event = "snapshot re-sent"
        run.stage.mutate { $0.isRunning = true }
        try await run.step(10)
        run.event = "snapshot with missed messages"
        run.stage.mutate { world in
            world.isRunning = false
            world.append(HarnessFixture.assistant(HarnessFixture.nextTag(in: world)))
            world.append(HarnessFixture.assistant(HarnessFixture.nextTag(in: world)))
        }
        try await run.step(10)
        try await run.settle()
        return finishReading(run)
    }

    static func jumpToBottom() async throws -> HarnessResultLine {
        let run = try await open("S10.jumpToBottom", world: HarnessFixture.world(count: 120), accessibility: true)
        let reading = try await run.stage.readUp(points: 4 * run.stage.size.height, step: 150)
        if reading.distanceFromBottom <= 2 * reading.viewport {
            run.failures.append("the jump did not start more than two viewports from the end")
        }
        var found = false
        for _ in 0..<90 {
            if run.stage.host.hasAccessibilityElement(identifier: jumpButton) {
                found = true
                break
            }
            try await run.step()
        }
        run.trackTail()
        run.event = "jump control"
        if found, run.stage.host.activate(identifier: jumpButton) {
            let reduceMotion = run.stage.host.reducesMotion
            run.notes.append(reduceMotion ? "Reduce Motion enabled: jump directly" : "Reduce Motion disabled: animate the jump")
            var sawIntermediateOffset = false
            for _ in 0..<30 {
                let distance = try await run.step().distanceFromBottom
                if distance > 0.5, distance < reading.distanceFromBottom - 0.5 { sawIntermediateOffset = true }
            }
            if sawIntermediateOffset == reduceMotion {
                run.failures.append(reduceMotion ? "the jump animated with Reduce Motion enabled" : "the jump skipped straight to the bottom without scrolling")
            }
        } else {
            run.failures.append("the jump control could not be activated")
        }
        try await run.settle()
        return try await finishFollowing(run)
    }
}
