import Foundation
import Observation
import PalChat

@testable import Pal

@MainActor
final class HarnessStage {
    let model: ChatModel
    let host: HarnessHost
    let size: CGSize
    private(set) var world: RebuildWorld
    private var version: UInt64 = 1 << 40
    private let sandbox: URL
    private var closed = false

    let usesAccessibility: Bool

    init(world: RebuildWorld, size: CGSize = HarnessHost.defaultSize, usesAccessibility: Bool = false) async throws {
        self.usesAccessibility = usesAccessibility
        let sandbox = FileManager.default.temporaryDirectory.appending(path: "chat-list-harness-\(UUID().uuidString)", directoryHint: .isDirectory)
        self.sandbox = sandbox
        self.world = world
        self.size = size
        let model = try rebuildChatModel(makeLinks: { connection in
            BotLinks(
                connection: connection, drafts: DraftStore(directory: sandbox.appending(path: "drafts")),
                connector: HarnessIdleConnector(), outboxRoot: sandbox.appending(path: "outbox")
            )
        })
        self.model = model
        host = try await HarnessHost(root: HarnessEnvironment(model: model).root(), size: size)
        host.setAccessibility(usesAccessibility)
        try await Task.sleep(for: .milliseconds(60))
        holdLive()
    }

    private func holdLive() {
        guard !closed else { return }
        if model.connection != .live { model.applyPhase(.live(lastSequence: 1, replayEpoch: "e")) }
        withObservationTracking { _ = model.connection } onChange: { [weak self] in
            Task { @MainActor in self?.holdLive() }
        }
    }

    func push() {
        version += 1
        model.apply(world.snapshot(version: version))
    }

    func mutate(_ change: (inout RebuildWorld) -> Void) {
        change(&world)
        push()
    }

    func frame() async throws -> HarnessSample {
        try await Task.sleep(for: .seconds(HarnessHost.framePeriod))
        return host.sample()
    }

    func frames(_ count: Int) async throws {
        for _ in 0..<count { _ = try await frame() }
    }

    @discardableResult
    func quiesce(minFrames: Int = 30, stableFrames: Int = 30, maxFrames: Int = 900) async throws -> HarnessSample {
        var stable = 0
        var previous: [Double] = []
        var last = HarnessSample()
        for index in 1...maxFrames {
            last = try await frame()
            stable = last.signature == previous ? stable + 1 : 0
            previous = last.signature
            if index >= minFrames, stable >= stableFrames { break }
        }
        return last
    }

    @discardableResult
    func readUp(points: Double, step: Double = 50) async throws -> HarnessSample {
        host.beginUserScroll()
        var remaining = points
        while remaining > 0 {
            host.scrollTowardOlder(by: min(step, remaining))
            remaining -= step
            _ = try await frame()
        }
        host.endUserScroll()
        try await frames(40)
        return try await quiesce()
    }

    func readUpToFullRow(points: Double) async throws -> HarnessSample {
        var sample = try await readUp(points: points)
        for _ in 0..<Int(size.height / 50) where sample.topmostFullyVisible == nil {
            sample = try await readUp(points: 50)
        }
        return sample
    }

    func close() {
        guard !closed else { return }
        closed = true
        model.stop()
        host.close()
        try? FileManager.default.removeItem(at: sandbox)
    }
}

struct HarnessRecord {
    var frame: Int
    var event: String
    var anchorDrift: Double?
    var rawTail: Double?
    var tailKey: String?
    var tailGap: Double?
    var blank: Double
    var visible: [Int]
    var offset: Double
    var content: Double
    var distance: Double
    var hasContent: Bool
    var atRest = false
}

struct HarnessCriteria {
    var anchorDrift = false
    var tailAtRest = false
    var blankLimit: Double?
    var limit = 0.5
    var referencePixel: Double?

    func tailFailure(offsetGap: Double, renderedGap: Double) -> String? {
        if offsetGap > limit { return "scroll offset at rest \(offsetGap) pt from the newest edge" }
        // A live row and an independently laid out reference can round in opposite directions.
        let renderedLimit = max(limit, referencePixel ?? 0)
        if renderedGap > renderedLimit { return "tail gap at rest \(renderedGap) pt over \(renderedLimit) pt" }
        return nil
    }
}

@MainActor
final class HarnessRun {
    let scenario: String
    let stage: HarnessStage
    var event = "start"
    var anchor: (tag: Int, minY: Double)?
    var tracksTail = false
    var requiresNewestVisible = true
    var countsBlank = true
    private(set) var records: [HarnessRecord] = []
    private(set) var references: [String: RebuildWorld] = [:]
    var failures: [String] = []
    var notes: [String] = []
    private var frameIndex = 0
    private var newestTag: Int?
    private var lastSample = HarnessSample()

    init(scenario: String, stage: HarnessStage) {
        self.scenario = scenario
        self.stage = stage
    }

    var sample: HarnessSample { lastSample }

    func pickAnchor() {
        guard let pick = lastSample.topmostFullyVisible else {
            failures.append("no fully visible tagged row to anchor on")
            return
        }
        anchor = (pick.tag, pick.span.minY)
    }

    func trackTail(newest: Int? = nil) {
        tracksTail = true
        newestTag = newest
    }

    @discardableResult
    func step(_ frames: Int = 1) async throws -> HarnessSample {
        for _ in 0..<frames {
            lastSample = try await stage.frame()
            record(lastSample)
        }
        return lastSample
    }

    func settle(minFrames: Int = 30, stableFrames: Int = 30, maxFrames: Int = 900) async throws {
        var stable = 0
        var previous: [Double] = []
        for index in 1...maxFrames {
            let current = try await step()
            stable = current.signature == previous ? stable + 1 : 0
            previous = current.signature
            if index >= minFrames, stable >= stableFrames {
                for position in max(0, records.count - 10)..<records.count { records[position].atRest = true }
                return
            }
        }
        failures.append("did not come to rest within \(maxFrames) frames after \(event)")
    }

    private func record(_ sample: HarnessSample) {
        frameIndex += 1
        var drift: Double?
        if let anchor {
            drift = sample.rows[anchor.tag].map { $0.minY - anchor.minY } ?? .infinity
        }
        var raw: Double?
        var key: String?
        if tracksTail {
            let tag = newestTag ?? sample.visibleTags.max()
            raw = tag.flatMap { sample.bottomGap(ofNewest: $0) } ?? (requiresNewestVisible ? .infinity : nil)
            key = HarnessFixture.tailKey(stage.world)
            if references[key!] == nil { references[key!] = HarnessFixture.tailSlice(stage.world) }
        }
        records.append(HarnessRecord(
            frame: frameIndex, event: event, anchorDrift: drift, rawTail: raw, tailKey: key, tailGap: nil,
            blank: sample.blank, visible: sample.visibleTags, offset: sample.offset, content: sample.content,
            distance: sample.distanceFromBottom, hasContent: sample.hasContent
        ))
    }

    func resolveReferences() async throws {
        var resolved: [String: Double] = [:]
        for (key, world) in references.sorted(by: { $0.key < $1.key }) {
            let reference = try await HarnessStage(world: world, size: stage.size, usesAccessibility: stage.usesAccessibility)
            defer { reference.close() }
            reference.push()
            let rest = try await reference.quiesce()
            guard let tag = rest.visibleTags.max(), let gap = rest.bottomGap(ofNewest: tag) else {
                failures.append("reference open for \(key) never showed the newest row")
                continue
            }
            resolved[key] = gap
        }
        for index in records.indices {
            guard let raw = records[index].rawTail, let key = records[index].tailKey, let base = resolved[key] else { continue }
            records[index].tailGap = raw.isInfinite ? raw : raw - base
        }
    }

    func assignTail(_ value: (HarnessRecord) -> Double?) {
        for index in records.indices { records[index].tailGap = value(records[index]) }
    }
}

struct HarnessFrameLine: Encodable {
    let scenario: String
    let platform: String
    let run: Int
    let frame: Int
    let event: String
    let anchorDrift: Double?
    let tailGap: Double?
    let blank: Double
    let visible: [Int]
    let offset: Double
    let content: Double
    let distance: Double
    let atRest: Bool
}

struct HarnessResultLine: Encodable {
    let scenario: String
    let platform: String
    let run: Int
    let frames: Int
    let maxAbsAnchorDrift: Double
    let maxAbsTailGapAtRest: Double
    let maxTransientTailGap: Double
    let maxBlank: Double?
    let pass: Bool
    let failures: [String]
    let notes: [String]
}

@MainActor
enum HarnessOutput {
    static var runNumber: Int {
        ProcessInfo.processInfo.environment["HARNESS_RUN"].flatMap(Int.init) ?? 0
    }

    private static let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.nonConformingFloatEncodingStrategy = .convertToString(positiveInfinity: "inf", negativeInfinity: "-inf", nan: "nan")
        encoder.outputFormatting = [.sortedKeys]
        return encoder
    }()

    private static func emit(_ prefix: String, _ value: some Encodable) {
        guard let data = try? encoder.encode(value), let json = String(data: data, encoding: .utf8) else { return }
        let line = "\(prefix) \(json)"
        print(line)
        guard let directory = ProcessInfo.processInfo.environment["HARNESS_OUT"] else { return }
        let url = URL(filePath: directory, directoryHint: .isDirectory).appending(path: "lines.log")
        let handle = (try? FileHandle(forWritingTo: url)) ?? {
            FileManager.default.createFile(atPath: url.path, contents: nil)
            return try? FileHandle(forWritingTo: url)
        }()
        _ = try? handle?.seekToEnd()
        try? handle?.write(contentsOf: Data((line + "\n").utf8))
        try? handle?.close()
    }

    static func finish(_ run: HarnessRun, _ criteria: HarnessCriteria) -> HarnessResultLine {
        let platform = HarnessHost.platform
        let number = runNumber
        for record in run.records {
            emit("HARNESS_FRAME", HarnessFrameLine(
                scenario: run.scenario, platform: platform, run: number, frame: record.frame, event: record.event,
                anchorDrift: record.anchorDrift, tailGap: record.tailGap, blank: record.blank, visible: record.visible,
                offset: record.offset, content: record.content, distance: record.distance, atRest: record.atRest
            ))
        }
        let drift = run.records.compactMap(\.anchorDrift).map(abs).max() ?? 0
        let restingFrames = run.records.filter(\.atRest)
        let rest = restingFrames.compactMap(\.tailGap).map(abs).max() ?? 0
        let offsetGap = restingFrames.map(\.distance).map(abs).max() ?? 0
        let transient = run.records.filter { !$0.atRest }.compactMap(\.tailGap).filter { $0.isFinite }.map(abs).max() ?? 0
        let firstContent = run.records.firstIndex { $0.hasContent } ?? run.records.count
        let blank = run.records.dropFirst(firstContent).map(\.blank).max() ?? 0
        let reportedBlank: Double? = run.countsBlank ? blank : nil
        var failures = run.failures
        if criteria.anchorDrift, drift > criteria.limit { failures.append("anchor drifted \(drift) pt") }
        if criteria.tailAtRest, let failure = criteria.tailFailure(offsetGap: offsetGap, renderedGap: rest) { failures.append(failure) }
        if criteria.tailAtRest, restingFrames.isEmpty { failures.append("never reached rest") }
        if run.countsBlank, let limit = criteria.blankLimit, blank > limit { failures.append("blank gap \(blank) pt over \(limit)") }
        let result = HarnessResultLine(
            scenario: run.scenario, platform: platform, run: number, frames: run.records.count,
            maxAbsAnchorDrift: drift, maxAbsTailGapAtRest: rest, maxTransientTailGap: transient, maxBlank: reportedBlank,
            pass: failures.isEmpty, failures: failures, notes: run.notes
        )
        emit("HARNESS_RESULT", result)
        return result
    }

    static func report(_ result: HarnessResultLine) {
        emit("HARNESS_RESULT", result)
    }
}
