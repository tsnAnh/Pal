#if PAL_CRASH_TRIAL
import Foundation
import PalBlackBox
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

enum CrashTrial {
    enum Kind: String {
        case trap, fault, exception, freeze, hang, memory
    }

    static func handle(_ url: URL) -> Bool {
        guard url.host == "crash-trial" else { return false }
        let name = url.lastPathComponent
        if name == "report" {
            copyLogToPasteboard()
        } else if let kind = Kind(rawValue: name) {
            CrashTrialLog.append(["event": "trigger", "kind": kind.rawValue, "at": Date().timeIntervalSince1970])
            DispatchQueue.main.async { cause(kind) }
        }
        return true
    }

    static func begin(ingested crash: BlackBoxCrash?) {
        CrashTrialLog.append(["event": "launch", "at": Date().timeIntervalSince1970])
        if let crash { CrashTrialLog.append(CrashTrialLog.summary(of: crash)) }
        CrashTrialMetricKit.shared.start()
    }

    private static func cause(_ kind: Kind) {
        switch kind {
        case .trap:
            let values: [Int] = []
            _ = values[Int(Date().timeIntervalSince1970) | 1]
        case .fault:
            UnsafeMutablePointer<Int>(bitPattern: 8)?.pointee = 1
        case .exception:
            _ = NSArray().object(at: Int(Date().timeIntervalSince1970) | 5)
        case .freeze:
            Thread.sleep(forTimeInterval: 8)
        case .hang:
            Thread.sleep(forTimeInterval: 3600)
        case .memory:
            DispatchQueue.global(qos: .userInitiated).async { exhaustMemory() }
        }
    }

    private static func exhaustMemory() {
        let chunk = 16 << 20
        var held: [UnsafeMutableRawPointer] = []
        while true {
            let block = UnsafeMutableRawPointer.allocate(byteCount: chunk, alignment: 16)
            arc4random_buf(block, chunk)
            held.append(block)
            Thread.sleep(forTimeInterval: 0.02)
        }
    }

    private static func copyLogToPasteboard() {
        let text = CrashTrialLog.read()
        #if os(iOS)
        UIPasteboard.general.string = text
        #elseif os(macOS)
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        #endif
    }
}

enum CrashTrialLog {
    private static let url = (FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
        ?? FileManager.default.temporaryDirectory).appendingPathComponent("pal-crash-trial.jsonl")

    static func append(_ entry: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: entry, options: [.sortedKeys]) else { return } // perf-lint: ok
        line.append(0x0A)
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        if let handle = try? FileHandle(forWritingTo: url) {
            defer { try? handle.close() }
            _ = try? handle.seekToEnd()
            try? handle.write(contentsOf: line)
            try? handle.synchronize()
        } else {
            try? line.write(to: url)
        }
    }

    static func read() -> String {
        (try? String(contentsOf: url, encoding: .utf8)) ?? "" // perf-lint: ok
    }

    static func summary(of crash: BlackBoxCrash) -> [String: Any] {
        let crashed = crash.threads.first { $0.crashed }
        var entry: [String: Any] = [
            "event": "report", "source": "kscrash", "at": Date().timeIntervalSince1970, "kind": crash.kind.rawValue,
            "cause": crash.cause.signal != nil || crash.cause.exceptionName != nil || crash.cause.machException != nil,
            "reason": crash.cause.reason != nil || crash.cause.termination != nil,
            "threads": crash.threadCount, "frames": crashed?.frames.count ?? 0,
            "symbols": crashed?.frames.filter { $0.symbol != nil }.count ?? 0,
            "images": crash.images.count, "appBuild": crash.environment.appBuild != nil,
            "osVersion": crash.environment.osVersion != nil, "device": crash.environment.machine != nil,
        ]
        if let freezeMs = crash.freezeMs { entry["freezeMs"] = freezeMs }
        if let recovered = crash.recovered { entry["recovered"] = recovered }
        return entry
    }
}
#endif
