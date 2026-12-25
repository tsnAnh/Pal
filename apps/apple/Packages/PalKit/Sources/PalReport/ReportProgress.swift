import Foundation

public struct ReportProgress: Sendable, Equatable {
    public enum Step: Sendable, Equatable, CaseIterable {
        case received
        case reproduced
        case fixing
        case newBuildOnDevice
    }

    public enum Status: Sendable, Equatable {
        case done
        case current
        case pending
    }

    public struct Line: Sendable, Equatable {
        public var step: Step
        public var status: Status
        public var at: Date?
        public var note: String?

        public init(step: Step, status: Status, at: Date?, note: String?) {
            self.step = step
            self.status = status
            self.at = at
            self.note = note
        }
    }

    public var steps: [Line]
    public var fixedOnDevice: Bool
    public var workaround: String?
    public var expired: Bool

    public static func derive(from report: StoredReport, runningBuild: String, updateStaged: Bool) -> ReportProgress {
        let reached = reachedIndex(report)
        let buildArrived = ReportBuildNumber.isNewer(runningBuild, than: report.build) || updateStaged
        let fixed = report.status?.state == .newBuild && buildArrived
        let lines = Step.allCases.enumerated().map { index, step in
            Line(step: step, status: status(index: index, reached: reached, fixed: fixed), at: date(step, report), note: note(step, report))
        }
        return ReportProgress(steps: lines, fixedOnDevice: fixed, workaround: report.status?.workaround, expired: report.expired)
    }

    private static func reachedIndex(_ report: StoredReport) -> Int? {
        if let state = report.status?.state { return ReportState.allCases.firstIndex(of: state) }
        return report.delivery.isSent ? 0 : nil
    }

    private static func status(index: Int, reached: Int?, fixed: Bool) -> Status {
        guard let reached, index <= reached else { return .pending }
        guard index == reached else { return .done }
        switch Step.allCases[index] {
        case .received, .reproduced: return .done
        case .fixing: return .current
        case .newBuildOnDevice: return fixed ? .done : .current
        }
    }

    private static func date(_ step: Step, _ report: StoredReport) -> Date? {
        switch step {
        case .received: report.status?.receivedAt
        case .reproduced: report.firstSeen[ReportState.reproduced.rawValue]
        case .fixing: report.firstSeen[ReportState.fixing.rawValue]
        case .newBuildOnDevice: report.firstSeen[ReportState.newBuild.rawValue]
        }
    }

    private static func note(_ step: Step, _ report: StoredReport) -> String? {
        guard step == .reproduced, let joined = report.status?.joined, joined > 0 else { return nil }
        return "Merged with \(joined) earlier \(joined == 1 ? "report" : "reports")"
    }
}
