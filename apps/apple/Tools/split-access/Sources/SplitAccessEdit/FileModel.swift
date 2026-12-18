import SwiftParser
import SwiftSyntax

enum Resolution {
    case declaration(Site)
    case implicitInit(Site)
    case missing
}

final class FileModel {
    let path: String
    let text: String
    let bytes: [UInt8]
    let tree: SourceFileSyntax
    let sites: [Site]
    let imports: [ImportInfo]

    init(path: String, text: String) {
        self.path = path
        self.text = text
        bytes = Array(text.utf8)
        tree = Parser.parse(source: text)
        let converter = SourceLocationConverter(fileName: path, tree: tree)
        let collector = SiteCollector(converter: converter)
        collector.walk(tree)
        sites = collector.sites
        let importCollector = ImportCollector(bytes: bytes)
        importCollector.walk(tree)
        imports = importCollector.imports
    }

    func site(line: Int, column: Int) -> Site? {
        sites.first { $0.line == line && $0.column == column }
    }

    func isAlreadyWidened(line: Int) -> Bool {
        let onLine = sites.filter { $0.line == line }
        return onLine.count == 1 && onLine[0].explicitAccess?.isWideEnough == true
    }

    func resolve(_ reference: Reference) -> Resolution {
        if let exact = site(line: reference.defLine, column: reference.defColumn),
           let resolved = interpret(exact, reference) {
            return resolved
        }
        let candidates = sites.compactMap { candidate in
            interpret(candidate, reference).map { (distance: abs(candidate.line - reference.defLine), resolution: $0) }
        }
        let nearest = candidates.map(\.distance).min()
        let best = candidates.filter { $0.distance == nearest }
        return best.count == 1 ? best[0].resolution : .missing
    }

    func chain(for site: Site) -> [Site] {
        var result = [Site]()
        var current: Site? = site
        while let item = current {
            result.append(item)
            if item.kind == .extensionType, let extended = extendedType(of: item) { result += chain(for: extended) }
            current = item.parent.map { sites[$0] }
        }
        return result
    }

    func parentName(of site: Site) -> String {
        site.parent.map { sites[$0].name } ?? ""
    }

    func lineIndent(at offset: Int) -> String {
        var start = offset
        while start > 0, bytes[start - 1] != UInt8(ascii: "\n") { start -= 1 }
        var end = start
        while end < bytes.count, bytes[end] == UInt8(ascii: " ") || bytes[end] == UInt8(ascii: "\t") { end += 1 }
        return text(in: start..<end)
    }

    func text(in range: Range<Int>) -> String {
        String(bytes: bytes[range], encoding: .utf8) ?? ""
    }

    private func extendedType(of extensionSite: Site) -> Site? {
        sites.first { $0.kind == .type && $0.name == extensionSite.name && $0.parent == nil }
    }

    private func interpret(_ site: Site, _ reference: Reference) -> Resolution? {
        let container = reference.defContainer
        if reference.kind == "constructor", site.canHoldImplicitInit {
            return site.name == container ? .implicitInit(site) : nil
        }
        guard nameMatches(site, reference.symbol), site.kind != .extensionType else { return nil }
        guard container.isEmpty || parentName(of: site) == container || site.kind == .type else { return nil }
        return .declaration(site)
    }

    private func nameMatches(_ site: Site, _ symbol: String) -> Bool {
        site.hasLabels ? site.indexName == symbol : site.name == symbol.baseName
    }
}

struct ImportInfo {
    let module: String
    let isTestable: Bool
    let isTopLevel: Bool
    let lineStart: Int
    let lineEnd: Int
    let isAlone: Bool
}

final class ImportCollector: SyntaxVisitor {
    private let bytes: [UInt8]
    private(set) var imports: [ImportInfo] = []

    init(bytes: [UInt8]) {
        self.bytes = bytes
        super.init(viewMode: .sourceAccurate)
    }

    override func visit(_ node: ImportDeclSyntax) -> SyntaxVisitorContinueKind {
        guard let module = node.path.first?.name.text else { return .skipChildren }
        let start = node.positionAfterSkippingLeadingTrivia.utf8Offset
        let end = node.endPositionBeforeTrailingTrivia.utf8Offset
        let lineStart = scanBack(from: start)
        let lineEnd = scanForward(from: end)
        let prefix = bytes[lineStart..<start].allSatisfy { $0 == 32 || $0 == 9 }
        let suffix = bytes[end..<(lineEnd > end && bytes[lineEnd - 1] == 10 ? lineEnd - 1 : lineEnd)]
        imports.append(
            ImportInfo(
                module: module,
                isTestable: node.attributes.contains { $0.trimmedDescription == "@testable" },
                isTopLevel: node.parent?.parent?.parent?.is(SourceFileSyntax.self) == true,
                lineStart: lineStart, lineEnd: lineEnd,
                isAlone: prefix && suffix.allSatisfy { $0 == 32 || $0 == 9 }
            )
        )
        return .skipChildren
    }

    private func scanBack(from offset: Int) -> Int {
        var index = offset
        while index > 0, bytes[index - 1] != 10 { index -= 1 }
        return index
    }

    private func scanForward(from offset: Int) -> Int {
        var index = offset
        while index < bytes.count, bytes[index] != 10 { index += 1 }
        return index < bytes.count ? index + 1 : index
    }
}
