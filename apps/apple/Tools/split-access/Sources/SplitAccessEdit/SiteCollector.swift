import SwiftSyntax

final class SiteCollector: SyntaxVisitor {
    private let converter: SourceLocationConverter
    private(set) var sites: [Site] = []
    private var stack: [Int?] = []

    init(converter: SourceLocationConverter) {
        self.converter = converter
        super.init(viewMode: .sourceAccurate)
    }

    override func visit(_ node: StructDeclSyntax) -> SyntaxVisitorContinueKind {
        push(node, kind: .type, keyword: "struct", names: [plain(node.name)], descend: true)
    }

    override func visit(_ node: ClassDeclSyntax) -> SyntaxVisitorContinueKind {
        push(node, kind: .type, keyword: "class", names: [plain(node.name)], descend: true)
    }

    override func visit(_ node: ActorDeclSyntax) -> SyntaxVisitorContinueKind {
        push(node, kind: .type, keyword: "actor", names: [plain(node.name)], descend: true)
    }

    override func visit(_ node: EnumDeclSyntax) -> SyntaxVisitorContinueKind {
        push(node, kind: .type, keyword: "enum", names: [plain(node.name)], descend: true)
    }

    override func visit(_ node: ProtocolDeclSyntax) -> SyntaxVisitorContinueKind {
        push(node, kind: .protocolType, keyword: "protocol", names: [plain(node.name)], descend: true)
    }

    override func visit(_ node: ExtensionDeclSyntax) -> SyntaxVisitorContinueKind {
        let token = extendedNameToken(node.extendedType) ?? node.extensionKeyword
        return push(node, kind: .extensionType, keyword: "extension", names: [plain(token)], descend: true)
    }

    override func visit(_ node: TypeAliasDeclSyntax) -> SyntaxVisitorContinueKind {
        push(node, kind: .member, keyword: "typealias", names: [plain(node.name)], descend: false)
    }

    override func visit(_ node: FunctionDeclSyntax) -> SyntaxVisitorContinueKind {
        let index = labelled(node.name.text, node.signature.parameterClause)
        let name = NameToken(token: node.name, indexName: index)
        return push(node, kind: .member, keyword: "func", names: [name], descend: false)
    }

    override func visit(_ node: InitializerDeclSyntax) -> SyntaxVisitorContinueKind {
        let name = NameToken(token: node.initKeyword, indexName: labelled("init", node.signature.parameterClause))
        return push(node, kind: .member, keyword: "init", names: [name], descend: false)
    }

    override func visit(_ node: SubscriptDeclSyntax) -> SyntaxVisitorContinueKind {
        let labels = node.parameterClause.parameters.map { ($0.secondName == nil ? "_" : $0.firstName.text) + ":" }
        let name = NameToken(token: node.subscriptKeyword, indexName: "subscript(" + labels.joined() + ")")
        return push(node, kind: .member, keyword: "subscript", names: [name], descend: false)
    }

    override func visit(_ node: VariableDeclSyntax) -> SyntaxVisitorContinueKind {
        let names = node.bindings.flatMap { PatternNames.tokens(in: $0.pattern) }.map(plain)
        return push(node, kind: .member, keyword: node.bindingSpecifier.text, names: names, descend: false)
    }

    override func visit(_ node: EnumCaseDeclSyntax) -> SyntaxVisitorContinueKind {
        let names = node.elements.map(\.name).map(plain)
        return push(node, kind: .enumCase, keyword: "case", names: names, descend: false)
    }

    override func visitPost(_ node: StructDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: ClassDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: ActorDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: EnumDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: ProtocolDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: ExtensionDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: TypeAliasDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: FunctionDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: InitializerDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: SubscriptDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: VariableDeclSyntax) { stack.removeLast() }
    override func visitPost(_ node: EnumCaseDeclSyntax) { stack.removeLast() }

    private func plain(_ token: TokenSyntax) -> NameToken {
        NameToken(token: token, indexName: token.text)
    }

    private func labelled(_ base: String, _ clause: FunctionParameterClauseSyntax) -> String {
        base + "(" + clause.parameters.map { $0.firstName.text + ":" }.joined() + ")"
    }

    private func extendedNameToken(_ type: TypeSyntax) -> TokenSyntax? {
        if let member = type.as(MemberTypeSyntax.self) { return member.name }
        return type.as(IdentifierTypeSyntax.self)?.name
    }

    private func push<D: DeclSyntaxProtocol & WithAttributesSyntax & WithModifiersSyntax>(
        _ node: D, kind: SiteKind, keyword: String, names: [NameToken], descend: Bool
    ) -> SyntaxVisitorContinueKind {
        let parent = stack.last ?? nil
        let access = AccessReading(attributes: node.attributes, modifiers: node.modifiers, fallback: node)
        var lastID: Int?
        for name in names {
            let location = converter.location(for: name.token.positionAfterSkippingLeadingTrivia)
            let site = Site(
                id: sites.count, parent: parent, kind: kind, keyword: keyword, name: name.token.text,
                indexName: name.indexName, line: location.line, column: location.column,
                explicitAccess: access.level, anchorOffset: access.anchorOffset, internalRange: access.internalRange,
                declOffset: node.positionAfterSkippingLeadingTrivia.utf8Offset, node: DeclSyntax(node)
            )
            sites.append(site)
            lastID = site.id
        }
        stack.append(lastID)
        return descend ? .visitChildren : .skipChildren
    }
}

enum PatternNames {
    static func tokens(in pattern: PatternSyntax) -> [TokenSyntax] {
        if let identifier = pattern.as(IdentifierPatternSyntax.self) { return [identifier.identifier] }
        if let tuple = pattern.as(TuplePatternSyntax.self) { return tuple.elements.flatMap { tokens(in: $0.pattern) } }
        if let binding = pattern.as(ValueBindingPatternSyntax.self) { return tokens(in: binding.pattern) }
        return []
    }
}

struct AccessReading {
    let level: AccessLevel?
    let anchorOffset: Int
    let internalRange: Range<Int>?

    init(attributes: AttributeListSyntax, modifiers: DeclModifierListSyntax, fallback: some SyntaxProtocol) {
        let access = modifiers.first { $0.detail == nil && AccessLevel(rawValue: $0.name.text) != nil }
        level = access.flatMap { AccessLevel(rawValue: $0.name.text) }
        internalRange = access.flatMap { $0.name.text == "internal" ? Self.range(of: $0.name) : nil }
        anchorOffset = Self.anchor(attributes: attributes, fallback: fallback)
    }

    private static func range(of token: TokenSyntax) -> Range<Int> {
        token.positionAfterSkippingLeadingTrivia.utf8Offset..<token.endPositionBeforeTrailingTrivia.utf8Offset
    }

    private static func anchor(attributes: AttributeListSyntax, fallback: some SyntaxProtocol) -> Int {
        let after = attributes.last?.lastToken(viewMode: .sourceAccurate)?.nextToken(viewMode: .sourceAccurate)
        if let after { return after.positionAfterSkippingLeadingTrivia.utf8Offset }
        return fallback.positionAfterSkippingLeadingTrivia.utf8Offset
    }
}
