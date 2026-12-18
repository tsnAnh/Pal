import SwiftSyntax

enum StoredProperties {
    private static let neutralAttributes: Set<String> = [
        "MainActor", "ObservationIgnored", "available", "objc", "nonobjc", "preconcurrency", "Sendable",
    ]

    static func collect(from members: MemberBlockItemListSyntax) throws -> [StoredProperty] {
        try members.compactMap { $0.decl.as(VariableDeclSyntax.self) }.flatMap(properties)
    }

    private static func properties(of decl: VariableDeclSyntax) throws -> [StoredProperty] {
        let modifiers = Set(decl.modifiers.map { $0.name.text })
        if !modifiers.isDisjoint(with: ["static", "class"]) { return [] }
        let wrapper = try wrapperKind(of: decl)
        let bindings = decl.bindings.filter { !isComputed($0) }
        if !bindings.isEmpty, modifiers.contains("lazy") { throw fail("lazy property") }
        return try bindings.map { try property($0, in: decl, wrapper: wrapper) }
    }

    private static func property(
        _ binding: PatternBindingSyntax, in decl: VariableDeclSyntax, wrapper: StoredProperty.Wrapper
    ) throws -> StoredProperty {
        guard let name = binding.pattern.as(IdentifierPatternSyntax.self)?.identifier.text else {
            throw fail("stored property pattern is not a plain name")
        }
        let isLet = decl.bindingSpecifier.text == "let"
        let value = binding.initializer?.value
        if wrapper != .plain, value != nil { throw fail("wrapped property \(name) has a default value") }
        let type = try typeText(of: binding, value: value, decl: decl, name: name)
        let fallback = (!isLet && value == nil && isOptional(binding.typeAnnotation?.type)) ? "nil" : nil
        return StoredProperty(
            name: name, type: type, defaultValue: value?.trimmedDescription ?? fallback, wrapper: wrapper, isLet: isLet,
            escaping: isFunctionType(binding.typeAnnotation?.type)
        )
    }

    private static func typeText(
        of binding: PatternBindingSyntax, value: ExprSyntax?, decl: VariableDeclSyntax, name: String
    ) throws -> String {
        if let annotation = binding.typeAnnotation { return annotation.type.trimmedDescription }
        if decl.bindingSpecifier.text == "let", value != nil { return "" }
        if let value, let inferred = infer(value) { return inferred }
        throw fail("stored property \(name) needs an explicit type")
    }

    private static func wrapperKind(of decl: VariableDeclSyntax) throws -> StoredProperty.Wrapper {
        let names = decl.attributes.compactMap { $0.as(AttributeSyntax.self)?.attributeName.trimmedDescription }
        let wrappers = names.filter { !neutralAttributes.contains($0) }
        guard wrappers.count <= 1 else { throw fail("several property wrappers") }
        switch wrappers.first {
        case nil: return .plain
        case "Binding": return .binding
        case "Bindable": return .bindable
        case let other?: throw fail("unsupported property wrapper @\(other)")
        }
    }

    private static func isComputed(_ binding: PatternBindingSyntax) -> Bool {
        guard let block = binding.accessorBlock else { return false }
        switch block.accessors {
        case .getter: return true
        case .accessors(let list): return !list.allSatisfy { ["willSet", "didSet"].contains($0.accessorSpecifier.text) }
        }
    }

    private static func isFunctionType(_ type: TypeSyntax?) -> Bool {
        guard let type else { return false }
        return type.is(FunctionTypeSyntax.self) || type.as(AttributedTypeSyntax.self)?.baseType.is(FunctionTypeSyntax.self) == true
    }

    private static func isOptional(_ type: TypeSyntax?) -> Bool {
        guard let type else { return false }
        return type.is(OptionalTypeSyntax.self) || type.is(ImplicitlyUnwrappedOptionalTypeSyntax.self)
            || type.as(IdentifierTypeSyntax.self)?.name.text == "Optional"
    }

    private static func infer(_ value: ExprSyntax) -> String? {
        if value.is(IntegerLiteralExprSyntax.self) { return "Int" }
        if value.is(FloatLiteralExprSyntax.self) { return "Double" }
        if value.is(BooleanLiteralExprSyntax.self) { return "Bool" }
        if value.is(StringLiteralExprSyntax.self) { return "String" }
        guard let call = value.as(FunctionCallExprSyntax.self), call.arguments.isEmpty else { return nil }
        let callee = call.calledExpression
        if let reference = callee.as(DeclReferenceExprSyntax.self), reference.baseName.text.first?.isUppercase == true {
            return reference.baseName.text
        }
        return callee.is(GenericSpecializationExprSyntax.self) ? callee.trimmedDescription : nil
    }

    private static func fail(_ reason: String) -> InitFailure {
        InitFailure(message: reason)
    }
}
