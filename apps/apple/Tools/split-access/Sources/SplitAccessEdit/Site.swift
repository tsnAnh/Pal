import SwiftSyntax

enum AccessLevel: String {
    case `private`
    case `fileprivate`
    case `internal`
    case package
    case `public`
    case open

    var isHidden: Bool { self == .private || self == .fileprivate }
    var isWideEnough: Bool { self == .package || self == .public || self == .open }
}

enum SiteKind {
    case type
    case protocolType
    case extensionType
    case member
    case enumCase
}

struct Site {
    let id: Int
    let parent: Int?
    let kind: SiteKind
    let keyword: String
    let name: String
    let indexName: String
    let line: Int
    let column: Int
    let explicitAccess: AccessLevel?
    let anchorOffset: Int
    let internalRange: Range<Int>?
    let declOffset: Int
    let node: DeclSyntax

    var hasLabels: Bool { indexName != name }
    var isModifiable: Bool { kind != .enumCase && kind != .extensionType }
    var canHoldImplicitInit: Bool { kind == .type && ["struct", "class", "actor"].contains(keyword) }
    var display: String { keyword == "init" ? indexName : "\(keyword) \(indexName)" }
}

struct NameToken {
    let token: TokenSyntax
    let indexName: String
}

extension String {
    var baseName: String {
        guard let paren = firstIndex(of: "(") else { return self }
        return String(self[..<paren])
    }
}
