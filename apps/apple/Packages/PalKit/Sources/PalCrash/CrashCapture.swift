import Foundation
import KSCrashRecording
import PalBlackBox
import PalDiagnostics

public enum CrashCapture {
    public static let maxPendingReports = 10

    @discardableResult
    public static func start(blackBoxFile: URL = BlackBoxStore.cachesURL(), diagnostics: Diagnostics = .osLog()) -> BlackBoxCrash? {
        let configuration = KSCrashConfiguration()
        configuration.monitors = [.machException, .signal, .cppException, .nsException, .watchdog, .termination]
        configuration.enableHangReporting = true
        configuration.reportStoreConfiguration.maxReportCount = maxPendingReports
        let store: CrashReportStore
        do {
            try KSCrash.shared.install(with: configuration)
            guard let installed = KSCrash.shared.reportStore else { return nil }
            store = installed
        } catch {
            diagnostics.warning("crash", "capture not installed: \(Diagnostics.describe(error))")
            return nil
        }
        return BlackBoxCrashIngest.run(source: KSCrashReportSource(store: store), liveFile: blackBoxFile, diagnostics: diagnostics)
    }
}

struct KSCrashReportSource: CrashReportSource {
    let store: CrashReportStore

    func pending() -> [PendingCrashReport] {
        store.reportIDs.compactMap { id in
            (store.report(for: id.int64Value)?.value).map { PendingCrashReport(id: id.int64Value, report: $0) }
        }
    }

    func discard(_ ids: [Int64]) {
        ids.forEach { store.deleteReport(with: $0) }
    }
}
