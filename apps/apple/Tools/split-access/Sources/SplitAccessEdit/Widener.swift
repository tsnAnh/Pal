public struct Widener {
    public let modules: ModuleMap

    public init(modules: ModuleMap) {
        self.modules = modules
    }

    public func run(sources: SourceReader, references: [Reference]) -> WidenResult {
        let session = WidenSession(modules: modules, sources: sources)
        return session.run(references: references)
    }
}

final class WidenSession {
    private let modules: ModuleMap
    private let sources: SourceReader
    private let book: PlanBook
    private var summary = WidenSummary()
    private var appReferences: [String: Set<String>] = [:]
    private var testReferences: [String: Set<String>] = [:]

    init(modules: ModuleMap, sources: SourceReader) {
        self.modules = modules
        self.sources = sources
        book = PlanBook(sources: sources)
    }

    func run(references: [Reference]) -> WidenResult {
        for reference in references { consume(reference) }
        book.synthesizeInits()
        var extra = [String: [TextEdit]]()
        planImports(into: &extra)
        summary.widened = book.widened
        summary.inits = book.inits
        summary.problems += book.collectProblems()
        summary.normalize()
        return WidenResult(contents: book.contents(extra: extra), summary: summary)
    }

    private func consume(_ reference: Reference) {
        guard SourceFiles.isTracked(reference.file), reference.defFile.hasPrefix("App/") else { return }
        let target = modules.module(of: reference.defFile)
        if reference.file.hasPrefix("Tests/") {
            testReferences[reference.file, default: []].insert(target)
            return
        }
        let source = modules.module(of: reference.file)
        guard source != target else { return }
        if target == modules.appModule {
            summary.problems.append(
                "\(reference.file):\(reference.line): \(reference.symbol) is declared in the app module "
                    + "(\(reference.defFile):\(reference.defLine)) and cannot be used from \(source)"
            )
            return
        }
        appReferences[reference.file, default: []].insert(target)
        widen(reference, from: source)
    }

    private func widen(_ reference: Reference, from module: String) {
        guard let plan = book.plan(for: reference.defFile) else { return }
        let resolution = plan.model.resolve(reference)
        if case .missing = resolution {
            summary.problems.append(
                "\(reference.defFile):\(reference.defLine): cannot locate declaration of \(reference.symbol) "
                    + "referenced from \(reference.file):\(reference.line)"
            )
            return
        }
        plan.apply(resolution, reason: "referenced from module \(module) (\(reference.file):\(reference.line))")
    }

    private func planImports(into extra: inout [String: [TextEdit]]) {
        let managed = modules.managedModules
        for file in sources.files where SourceFiles.isTracked(file) {
            guard let text = sources.text(of: file) else { continue }
            let referenced = file.hasPrefix("Tests/") ? testReferences[file] : appReferences[file]
            let mentionsManaged = managed.contains { text.contains("import \($0)") }
            guard referenced != nil || mentionsManaged, let model = book.model(for: file) else { continue }
            let planner = ImportPlanner(model: model)
            let changes = file.hasPrefix("Tests/")
                ? planner.testChanges(referenced: referenced ?? [], appModule: modules.appModule)
                : planner.appChanges(referenced: referenced ?? [], managed: managed)
            extra[file, default: []] += changes.edits
            summary.importsAdded += changes.added.map { ImportEntry(file: file, module: $0) }
            summary.importsRemoved += changes.removed.map { ImportEntry(file: file, module: $0) }
        }
    }
}
