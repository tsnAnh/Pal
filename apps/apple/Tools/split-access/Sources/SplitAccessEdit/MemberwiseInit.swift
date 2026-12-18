import SwiftSyntax

struct InitFailure: Error {
    let message: String
}

struct StoredProperty {
    enum Wrapper {
        case plain
        case binding
        case bindable
    }

    let name: String
    let type: String
    let defaultValue: String?
    let wrapper: Wrapper
    let isLet: Bool
    let escaping: Bool

    var isParameter: Bool { !(isLet && defaultValue != nil) }

    var parameter: String {
        let typeText = wrapper == .binding ? "Binding<\(type)>" : type
        let prefix = wrapper == .plain && escaping ? "@escaping " : ""
        return "\(name): \(prefix)\(typeText)" + (defaultValue.map { " = \($0)" } ?? "")
    }

    var assignment: String {
        switch wrapper {
        case .plain: "self.\(name) = \(name)"
        case .binding: "self._\(name) = \(name)"
        case .bindable: "self._\(name) = Bindable(wrappedValue: \(name))"
        }
    }
}

struct GeneratedInit {
    let edit: TextEdit
}

struct MemberwiseInit {
    let model: FileModel
    let site: Site

    func generate() throws -> GeneratedInit? {
        let members = try memberBlock()
        let properties = site.keyword == "struct" ? try StoredProperties.collect(from: members.members) : []
        let parameters = properties.filter(\.isParameter)
        let labels = parameters.map { $0.name + ":" }.joined()
        if hasInit(labelled: labels, in: members.members) { return nil }
        let text = render(parameters: parameters, assignments: parameters.map(\.assignment), indent: indent(of: members))
        return GeneratedInit(edit: edit(for: members, text: text))
    }

    private func memberBlock() throws -> MemberBlockSyntax {
        let block = site.node.as(StructDeclSyntax.self)?.memberBlock
            ?? site.node.as(ClassDeclSyntax.self)?.memberBlock
            ?? site.node.as(ActorDeclSyntax.self)?.memberBlock
        guard let block else { throw InitFailure(message: "\(site.display) has no member block") }
        return block
    }

    private func hasInit(labelled labels: String, in members: MemberBlockItemListSyntax) -> Bool {
        members.contains { item in
            guard let initializer = item.decl.as(InitializerDeclSyntax.self) else { return false }
            let existing = initializer.signature.parameterClause.parameters.map { $0.firstName.text + ":" }.joined()
            return existing == labels
        }
    }

    private func indent(of block: MemberBlockSyntax) -> String {
        if let first = block.members.first {
            return model.lineIndent(at: first.positionAfterSkippingLeadingTrivia.utf8Offset)
        }
        return model.lineIndent(at: site.declOffset) + "    "
    }

    private func render(parameters: [StoredProperty], assignments: [String], indent: String) -> String {
        let flat = parameters.map(\.parameter).joined(separator: ", ")
        var lines = [String]()
        if indent.count + flat.count < 110 {
            lines.append("\(indent)package init(\(flat)) {")
        } else {
            lines.append("\(indent)package init(")
            lines += parameters.enumerated().map { index, parameter in
                "\(indent)    \(parameter.parameter)" + (index == parameters.count - 1 ? "" : ",")
            }
            lines.append("\(indent)) {")
        }
        lines += assignments.map { "\(indent)    \($0)" }
        lines.append("\(indent)}")
        return assignments.isEmpty ? lines.joined().replacingOccurrences(of: "{\(indent)}", with: "{}") : lines.joined(separator: "\n")
    }

    private func edit(for block: MemberBlockSyntax, text: String) -> TextEdit {
        if let last = block.members.last {
            return .insert("\n\n" + text, at: last.endPosition.utf8Offset)
        }
        let closing = model.lineIndent(at: site.declOffset)
        return TextEdit(
            start: block.leftBrace.endPosition.utf8Offset,
            end: block.rightBrace.positionAfterSkippingLeadingTrivia.utf8Offset,
            text: "\n" + text + "\n" + closing
        )
    }
}
