import Foundation
import PalDiagnostics

public struct PendingCrashReport {
    public var id: Int64
    public var report: [String: Any]

    public init(id: Int64, report: [String: Any]) {
        self.id = id
        self.report = report
    }
}

public protocol CrashReportSource {
    func pending() -> [PendingCrashReport]
    func discard(_ ids: [Int64])
}

public enum BlackBoxCrashIngest {
    @discardableResult
    public static func run(source: some CrashReportSource, liveFile: URL, diagnostics: Diagnostics = .silent) -> BlackBoxCrash? {
        let pending = source.pending()
        guard !pending.isEmpty else { return nil }
        let crashes = pending.compactMap { item in BlackBoxCrash(report: item.report).map { (item.id, $0) } }
        guard let newest = crashes.max(by: { $0.1.occurredAt < $1.1.occurredAt })?.1 else {
            source.discard(pending.map(\.id))
            return nil
        }
        let previousRun = BlackBoxStore.read(liveFile).flatMap { recording in
            newest.processStartedAt.map { recording.capturedAt >= $0 } == false ? nil : recording
        }
        let snapshot = BlackBoxSnapshot(
            platform: previousRun?.platform ?? BlackBox.currentPlatform, capturedAt: previousRun?.capturedAt ?? newest.occurredAt,
            durationMs: previousRun?.durationMs ?? 0, limits: previousRun?.limits ?? .standard, stats: previousRun?.stats ?? BlackBoxStats(),
            entries: previousRun?.entries ?? [], baseline: previousRun?.baseline ?? BlackBoxBaseline(), crash: newest
        )
        do {
            try BlackBoxStore.write(snapshot, to: BlackBoxStore.crashedURL(besides: liveFile))
        } catch {
            diagnostics.warning("crash", "crash not saved, will retry next launch: \(Diagnostics.describe(error))")
            return nil
        }
        source.discard(pending.map(\.id))
        diagnostics.notice("crash", "previous run ended in a \(newest.kind.rawValue); saved with its black box")
        return newest
    }
}
