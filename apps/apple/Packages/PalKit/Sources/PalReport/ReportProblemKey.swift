import Foundation
import PalProtocol

public struct ReportProblemKey: Sendable, Equatable, Codable {
    public let source: String
    public let method: String
    public let reason: String
    public let code: Int?

    public init?(source: String, method: String, reason: String, code: Int?) {
        guard [source, method, reason].allSatisfy(Self.isValidPart) else { return nil }
        self.source = source
        self.method = method
        self.reason = reason
        self.code = code
    }

    static func isValidPart(_ part: String) -> Bool {
        guard (1...128).contains(part.utf8.count) else { return false }
        return part.unicodeScalars.allSatisfy { scalar in
            scalar.isASCII && (scalar.properties.isAlphabetic || ("0"..."9").contains(scalar) || "._:/-".unicodeScalars.contains(scalar))
        }
    }

    var json: JSONObject {
        var object: JSONObject = ["source": .string(source), "method": .string(method), "reason": .string(reason)]
        if let code { object["code"] = .int(code) }
        return object
    }
}
