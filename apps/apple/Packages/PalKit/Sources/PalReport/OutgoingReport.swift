import Foundation
import PalProtocol

typealias JSONObject = [String: JSONValue]

public struct OutgoingReport: Codable, Equatable, Sendable {
    public var key: String
    public var createdAt: Date
    public var accountID: String
    public var sentence: String
    public var device: String
    public var appVersion: String
    public var build: String
    public var blackBoxBody: String
    public var chat: String?
    public var screenshot: Data?
    public var problem: ReportProblemKey?

    public init(
        key: String, createdAt: Date, accountID: String, sentence: String, device: String, appVersion: String, build: String,
        blackBoxBody: String, chat: String?, screenshot: Data?, problem: ReportProblemKey?
    ) {
        self.key = key
        self.createdAt = createdAt
        self.accountID = accountID
        self.sentence = sentence
        self.device = device
        self.appVersion = appVersion
        self.build = build
        self.blackBoxBody = blackBoxBody
        self.chat = chat
        self.screenshot = screenshot
        self.problem = problem
    }

    public static let sendMethod = "diag.problem.send"

    public func params() -> JSONValue {
        var blackBox: JSONObject = ["version": 1, "body": .string(blackBoxBody)]
        if let chat { blackBox["chat"] = .string(chat) }
        var object: JSONObject = [
            "key": .string(key),
            "sentence": .string(sentence.cappedScalars(ReportLimits.sentenceScalars)),
            "device": .string(device.cappedScalars(ReportLimits.deviceScalars)),
            "app_version": .string(versionLabel),
            "black_box": .object(blackBox),
            "include_chat": .bool(chat != nil),
        ]
        if let screenshot { object["screenshot"] = .string(screenshot.base64EncodedString()) }
        if let problem { object["problem"] = .object(problem.json) }
        return .object(object)
    }

    private var versionLabel: String {
        (build.isEmpty ? appVersion : "\(appVersion) (\(build))").cappedScalars(ReportLimits.appVersionScalars)
    }
}
