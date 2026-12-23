import Foundation

public struct MaskedText: Sendable, Equatable, Codable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public let length: Int
    public let plain: String?

    public init(_ text: String, plainLimit: Int) {
        length = text.count
        plain = length <= plainLimit ? text : nil
    }

    public init(length: Int) {
        self.length = length
        plain = nil
    }

    public init(from decoder: any Decoder) throws {
        length = try decoder.container(keyedBy: CodingKeys.self).decode(Int.self, forKey: .length)
        plain = nil
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(length, forKey: .length)
    }

    public static func == (lhs: MaskedText, rhs: MaskedText) -> Bool { lhs.length == rhs.length }

    public func sameText(as other: MaskedText) -> Bool {
        guard length == other.length else { return false }
        guard let plain, let otherPlain = other.plain else { return true }
        return plain == otherPlain
    }

    public var description: String { "text(\(length))" }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(self, children: ["length": length], displayStyle: .struct) }

    private enum CodingKeys: String, CodingKey { case length }
}
