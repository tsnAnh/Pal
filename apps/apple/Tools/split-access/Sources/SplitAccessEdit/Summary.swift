import Foundation

public struct WidenedDecl: Codable, Hashable, Comparable, Sendable {
    public var file: String
    public var line: Int
    public var decl: String

    public static func < (lhs: WidenedDecl, rhs: WidenedDecl) -> Bool {
        (lhs.file, lhs.line, lhs.decl) < (rhs.file, rhs.line, rhs.decl)
    }
}

public struct InitEntry: Codable, Hashable, Comparable, Sendable {
    public var file: String
    public var line: Int
    public var type: String

    public static func < (lhs: InitEntry, rhs: InitEntry) -> Bool {
        (lhs.file, lhs.line, lhs.type) < (rhs.file, rhs.line, rhs.type)
    }
}

public struct ImportEntry: Codable, Hashable, Comparable, Sendable {
    public var file: String
    public var module: String

    public static func < (lhs: ImportEntry, rhs: ImportEntry) -> Bool {
        (lhs.file, lhs.module) < (rhs.file, rhs.module)
    }
}

public struct WidenSummary: Codable, Equatable, Sendable {
    public var widened: [WidenedDecl] = []
    public var inits: [InitEntry] = []
    public var importsAdded: [ImportEntry] = []
    public var importsRemoved: [ImportEntry] = []
    public var problems: [String] = []

    enum CodingKeys: String, CodingKey {
        case widened, inits, problems
        case importsAdded = "imports_added"
        case importsRemoved = "imports_removed"
    }

    public init() {}

    mutating func normalize() {
        widened = Array(Set(widened)).sorted()
        inits = Array(Set(inits)).sorted()
        importsAdded = Array(Set(importsAdded)).sorted()
        importsRemoved = Array(Set(importsRemoved)).sorted()
        problems = Array(Set(problems)).sorted()
    }
}

public struct ErrorWidenSummary: Codable, Equatable, Sendable {
    public var widened: [WidenedDecl]
    public var inits: [InitEntry]
    public var problems: [String]
}

public struct WidenResult: Sendable {
    public var contents: [String: String]
    public var summary: WidenSummary
}

public struct ErrorWidenResult: Sendable {
    public var contents: [String: String]
    public var summary: ErrorWidenSummary
}
