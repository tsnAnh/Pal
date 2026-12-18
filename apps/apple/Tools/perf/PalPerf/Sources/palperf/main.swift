import Darwin
import Foundation
@testable import PalChat
import PalProtocol

struct StageStats: Encodable {
    var medianMs: Double
    var minMs: Double
    var maxMs: Double
    var samplesMs: [Double]

    init(_ samples: [Double]) {
        let ordered = samples.sorted()
        medianMs = ordered.count % 2 == 1 ? ordered[ordered.count / 2] : (ordered[ordered.count / 2 - 1] + ordered[ordered.count / 2]) / 2
        minMs = ordered.first ?? 0
        maxMs = ordered.last ?? 0
        samplesMs = samples
    }
}

struct Report: Encodable {
    var label: String
    var iterations: Int
    var frameBytes: Int
    var timelineEntries: Int
    var transcriptItems: Int
    var timelineRows: Int
    var inlineImages: Int
    var olderFrameBytes: Int
    var olderEntries: Int
    var olderRows: Int
    var peakResidentMB: Double
    var stages: [String: StageStats]
    var stageOrder: [String]
    var openPathMs: StageStats
    var olderPathMs: StageStats
}

func elapsedMs(_ duration: Duration) -> Double {
    Double(duration.components.seconds) * 1000 + Double(duration.components.attoseconds) / 1e15
}

func timed<T>(_ body: () throws -> T) rethrows -> (T, Double) {
    let clock = ContinuousClock()
    let start = clock.now
    let value = try body()
    return (value, elapsedMs(clock.now - start))
}

struct Rebuilt {
    var rows: Int
    var images: Int
}

func rebuild(_ source: [TranscriptItem]) -> Rebuilt {
    let items = source.filter { item in
        if case .tool(let call) = item.content { return call.imageGeneration != nil }
        return true
    }
    _ = Set(source.map(\.id))
    let entries = ChatTimeline.entries(items: items, date: { $0.timestamp }, lastSeen: nil)
    var rows = 0
    var images = 0
    for entry in entries {
        switch entry.item.content {
        case .user(let text, _):
            guard entry.item.inbound.isPerson else { rows += 1; continue }
            let content = MessageImages.extract(from: text, role: .user)
            images += content.images.count
            rows += 1
        case .assistant(let text, _, let streaming):
            if streaming { continue }
            let content = MessageImages.extract(from: text, role: .assistant)
            images += content.images.count
            if content.text.isEmpty, content.images.isEmpty { continue }
            rows += 1
        default:
            rows += 1
        }
    }
    return Rebuilt(rows: rows, images: images)
}

func peakResidentMB() -> Double {
    var usage = rusage()
    getrusage(RUSAGE_SELF, &usage)
    return Double(usage.ru_maxrss) / 1_048_576
}

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(2)
}

let arguments = CommandLine.arguments
guard arguments.count >= 5, let iterations = Int(arguments[4]), iterations > 0 else {
    fail("usage: palperf <label> <resume-frame-file> <older-page-frame-file> <iterations>")
}
let label = arguments[1]
guard let resumeText = try? String(contentsOfFile: arguments[2], encoding: .utf8) else { fail("cannot read \(arguments[2])") }
guard let olderText = try? String(contentsOfFile: arguments[3], encoding: .utf8) else { fail("cannot read \(arguments[3])") }

func response(_ data: Data) throws -> JSONValue {
    guard case .response(let reply) = try RPCCodec.decode(data), let result = reply.result else { fail("frame is not a response") }
    return result
}

let resumeOrder = ["utf8Data", "rpcFrameDecode", "resumeDecode", "timelineAdopt", "timelineRows", "rebuildLive"]
let olderOrder = ["olderUtf8Data", "olderRpcFrameDecode", "olderPageDecode", "olderPrepend", "olderRows", "olderRebuild"]
let order = resumeOrder + olderOrder
var samples: [String: [Double]] = Dictionary(uniqueKeysWithValues: order.map { ($0, []) })
var openPath: [Double] = []
var olderPath: [Double] = []
var timelineEntries = 0
var transcriptItems = 0
var timelineRows = 0
var inlineImages = 0
var olderEntries = 0
var olderRows = 0

for iteration in 0...iterations {
    var record: [String: Double] = [:]
    let (data, utf8Ms) = timed { Data(resumeText.utf8) }
    record["utf8Data"] = utf8Ms
    let (result, frameMs) = try timed { try response(data) }
    record["rpcFrameDecode"] = frameMs
    let (resumed, resumeMs) = try timed { try result.decoded(as: TimelineResume.self) }
    record["resumeDecode"] = resumeMs
    guard let page = resumed.timeline else { fail("resume frame carries no timeline page; the gateway did not take the timeline path") }
    var timeline = Timeline()
    let (_, adoptMs) = timed {
        timeline.adoptLive(resumed.snapshot)
        _ = timeline.mergeNewest(page)
    }
    record["timelineAdopt"] = adoptMs
    let (rows, rowsMs) = timed { timeline.rows(links: []) }
    record["timelineRows"] = rowsMs
    let (built, rebuildMs) = timed { rebuild(rows.map(\.item)) }
    record["rebuildLive"] = rebuildMs

    let (olderData, olderUtf8Ms) = timed { Data(olderText.utf8) }
    record["olderUtf8Data"] = olderUtf8Ms
    let (olderResult, olderFrameMs) = try timed { try response(olderData) }
    record["olderRpcFrameDecode"] = olderFrameMs
    let (olderPage, olderDecodeMs) = try timed { try olderResult.decoded(as: TimelinePageWire.self) }
    record["olderPageDecode"] = olderDecodeMs
    guard let cursor = timeline.beginLoadingOlder(now: Date()) else { fail("the first page has no older cursor") }
    let (prepended, prependMs) = timed { timeline.prepend(olderPage, requested: cursor) }
    guard prepended else { fail("the older page did not prepend; its cursor does not follow the first page") }
    record["olderPrepend"] = prependMs
    let (olderAllRows, olderRowsMs) = timed { timeline.rows(links: []) }
    record["olderRows"] = olderRowsMs
    let (olderBuilt, olderRebuildMs) = timed { rebuild(olderAllRows.map(\.item)) }
    record["olderRebuild"] = olderRebuildMs

    timelineEntries = page.entries.count
    transcriptItems = rows.count
    timelineRows = built.rows
    inlineImages = built.images
    olderEntries = olderPage.entries.count
    olderRows = olderBuilt.rows

    if iteration == 0 { continue }
    for key in order { samples[key]?.append(record[key] ?? 0) }
    openPath.append(resumeOrder.reduce(0) { $0 + (record[$1] ?? 0) })
    olderPath.append(olderOrder.reduce(0) { $0 + (record[$1] ?? 0) })
}

let report = Report(
    label: label,
    iterations: iterations,
    frameBytes: resumeText.utf8.count,
    timelineEntries: timelineEntries,
    transcriptItems: transcriptItems,
    timelineRows: timelineRows,
    inlineImages: inlineImages,
    olderFrameBytes: olderText.utf8.count,
    olderEntries: olderEntries,
    olderRows: olderRows,
    peakResidentMB: peakResidentMB(),
    stages: samples.mapValues { StageStats($0) },
    stageOrder: order,
    openPathMs: StageStats(openPath),
    olderPathMs: StageStats(olderPath)
)
let encoder = JSONEncoder()
encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
print(String(decoding: try encoder.encode(report), as: UTF8.self))
