import Foundation

public struct ReportDraft: Sendable, Equatable {
    public var sentence: String
    public var includeScreenshot: Bool
    public var includeChat: Bool
    public var problem: ReportProblemKey?
    public var chatScope: String?

    public init(
        sentence: String = "", includeScreenshot: Bool = true, includeChat: Bool = false, problem: ReportProblemKey? = nil,
        chatScope: String? = nil
    ) {
        self.chatScope = chatScope
        self.sentence = sentence
        self.includeScreenshot = includeScreenshot
        self.includeChat = includeChat
        self.problem = problem
    }

    public var cleanSentence: String {
        sentence.trimmingCharacters(in: .whitespacesAndNewlines).cappedScalars(ReportLimits.sentenceScalars)
    }
}

public struct ReportContext: Sendable, Equatable {
    public var device: String
    public var appVersion: String
    public var build: String
    public var accountID: String

    public init(device: String, appVersion: String, build: String, accountID: String) {
        self.device = device
        self.appVersion = appVersion
        self.build = build
        self.accountID = accountID
    }
}
