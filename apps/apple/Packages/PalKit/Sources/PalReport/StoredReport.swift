import Foundation

public enum ReportState: String, Sendable, Codable, Equatable, CaseIterable {
    case received
    case reproduced
    case fixing
    case newBuild = "new_build"
}

public enum ReportDelivery: Sendable, Codable, Equatable {
    case waiting
    case sending
    case failed(reason: String)
    case sent(number: Int)

    public var isSent: Bool {
        if case .sent = self { return true }
        return false
    }

    public var number: Int? {
        if case .sent(let number) = self { return number }
        return nil
    }
}

public struct ReportStatus: Sendable, Codable, Equatable {
    public var state: ReportState
    public var joined: Int
    public var workaround: String?
    public var receivedAt: Date

    public init(state: ReportState, joined: Int, workaround: String?, receivedAt: Date) {
        self.state = state
        self.joined = joined
        self.workaround = workaround
        self.receivedAt = receivedAt
    }
}

public struct StoredReport: Sendable, Codable, Equatable, Identifiable {
    public var key: String
    public var createdAt: Date
    public var accountID: String
    public var sentence: String
    public var device: String
    public var appVersion: String
    public var build: String
    public var problem: ReportProblemKey?
    public var includesChat: Bool
    public var hasScreenshot: Bool
    public var delivery: ReportDelivery = .waiting
    public var sentAt: Date?
    public var status: ReportStatus?
    public var firstSeen: [String: Date] = [:]
    public var expired = false

    public var id: String { key }

    public init(
        key: String, createdAt: Date, accountID: String, sentence: String, device: String, appVersion: String, build: String,
        problem: ReportProblemKey?, includesChat: Bool, hasScreenshot: Bool
    ) {
        self.key = key
        self.createdAt = createdAt
        self.accountID = accountID
        self.sentence = sentence
        self.device = device
        self.appVersion = appVersion
        self.build = build
        self.problem = problem
        self.includesChat = includesChat
        self.hasScreenshot = hasScreenshot
    }

    init(_ report: OutgoingReport) {
        self.init(
            key: report.key, createdAt: report.createdAt, accountID: report.accountID, sentence: report.sentence, device: report.device,
            appVersion: report.appVersion, build: report.build, problem: report.problem, includesChat: report.chat != nil,
            hasScreenshot: report.screenshot != nil
        )
    }
}
