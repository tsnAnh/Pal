import SwiftSyntax

struct ImportChanges {
    var edits: [TextEdit] = []
    var added: [String] = []
    var removed: [String] = []
}

struct ImportPlanner {
    let model: FileModel

    func appChanges(referenced: Set<String>, managed: Set<String>) -> ImportChanges {
        var changes = ImportChanges()
        let present = Set(model.imports.map(\.module))
        for info in model.imports where managed.contains(info.module) && !referenced.contains(info.module) {
            guard !info.isTestable, info.isAlone else { continue }
            changes.edits.append(TextEdit(start: info.lineStart, end: info.lineEnd, text: ""))
            changes.removed.append(info.module)
        }
        let missing = referenced.subtracting(present).sorted()
        if !missing.isEmpty {
            changes.edits.append(insertion(of: missing.map { "import \($0)\n" }.joined()))
            changes.added = missing
        }
        return changes
    }

    func testChanges(referenced: Set<String>, appModule: String) -> ImportChanges {
        var changes = ImportChanges()
        guard let original = model.imports.first(where: { $0.isTestable && $0.isTopLevel && $0.module == appModule && $0.isAlone }) else {
            return changes
        }
        let others = referenced.subtracting([appModule])
        guard !others.isEmpty else { return changes }
        let present = Set(model.imports.filter(\.isTestable).map(\.module))
        let missing = others.subtracting(present).sorted()
        let keepApp = referenced.contains(appModule)
        let lines = (keepApp ? [model.text(in: original.lineStart..<original.lineEnd)] : [])
            + missing.map { "@testable import \($0)\n" }
        changes.edits.append(TextEdit(start: original.lineStart, end: original.lineEnd, text: lines.joined()))
        changes.added = missing
        changes.removed = keepApp ? [] : [appModule]
        if keepApp, missing.isEmpty { return ImportChanges() }
        return changes
    }

    private func insertion(of text: String) -> TextEdit {
        if let last = model.imports.last(where: \.isTopLevel) {
            let needsBreak = last.lineEnd > 0 && model.bytes[last.lineEnd - 1] != 10
            return .insert((needsBreak ? "\n" : "") + text, at: last.lineEnd)
        }
        let first = model.tree.firstToken(viewMode: .sourceAccurate)?.positionAfterSkippingLeadingTrivia.utf8Offset ?? 0
        var start = first
        while start > 0, model.bytes[start - 1] != 10 { start -= 1 }
        return .insert(text + "\n", at: start)
    }
}
