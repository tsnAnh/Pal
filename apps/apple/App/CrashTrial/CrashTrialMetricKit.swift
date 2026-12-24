#if PAL_CRASH_TRIAL
import Foundation
import MetricKit

final class CrashTrialMetricKit: NSObject, MXMetricManagerSubscriber, @unchecked Sendable {
    static let shared = CrashTrialMetricKit()

    func start() {
        MXMetricManager.shared.add(self)
        record(MXMetricManager.shared.pastDiagnosticPayloads, via: "past")
    }

    func didReceive(_ payloads: [MXDiagnosticPayload]) {
        record(payloads, via: "subscriber")
    }

    private func record(_ payloads: [MXDiagnosticPayload], via: String) {
        for payload in payloads {
            for crash in payload.crashDiagnostics ?? [] {
                var entry = Self.common(crash.callStackTree, crash.metaData, kind: "crash", via: via, payload: payload)
                entry["cause"] = crash.exceptionType != nil || crash.signal != nil
                entry["reason"] = crash.terminationReason != nil || crash.exceptionReason != nil
                CrashTrialLog.append(entry)
            }
            for hang in payload.hangDiagnostics ?? [] {
                var entry = Self.common(hang.callStackTree, hang.metaData, kind: "freeze", via: via, payload: payload)
                entry["cause"] = false
                entry["reason"] = false
                entry["freezeMs"] = Int(hang.hangDuration.converted(to: .milliseconds).value)
                CrashTrialLog.append(entry)
            }
        }
    }

    private static func common(
        _ tree: MXCallStackTree, _ meta: MXMetaData, kind: String, via: String, payload: MXDiagnosticPayload
    ) -> [String: Any] {
        let json = try? JSONSerialization.jsonObject(with: tree.jsonRepresentation()) as? [String: Any] // perf-lint: ok
        let stacks = json?["callStacks"] as? [[String: Any]] ?? []
        let attributed = stacks.first { $0["threadAttributed"] as? Bool == true }
        let frames = flatten(attributed?["callStackRootFrames"] as? [[String: Any]] ?? [])
        let allFrames = stacks.flatMap { flatten($0["callStackRootFrames"] as? [[String: Any]] ?? []) }
        return [
            "event": "report", "source": "metrickit", "via": via, "at": Date().timeIntervalSince1970, "kind": kind,
            "periodBegin": payload.timeStampBegin.timeIntervalSince1970, "periodEnd": payload.timeStampEnd.timeIntervalSince1970,
            "threads": stacks.count, "frames": frames.count,
            "symbols": frames.filter { $0["symbolName"] != nil }.count,
            "images": Set(allFrames.compactMap { $0["binaryUUID"] as? String }).count,
            "appBuild": !meta.applicationBuildVersion.isEmpty, "osVersion": !meta.osVersion.isEmpty,
            "device": !meta.deviceType.isEmpty,
        ]
    }

    private static func flatten(_ frames: [[String: Any]]) -> [[String: Any]] {
        frames.flatMap { [$0] + flatten($0["subFrames"] as? [[String: Any]] ?? []) }
    }
}
#endif
