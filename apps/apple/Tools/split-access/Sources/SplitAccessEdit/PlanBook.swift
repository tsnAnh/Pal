final class PlanBook {
    private let sources: SourceReader
    private var models: [String: FileModel] = [:]
    private var plans: [String: AccessPlan] = [:]
    private(set) var problems: [String] = []
    private(set) var inits: [InitEntry] = []

    init(sources: SourceReader) {
        self.sources = sources
    }

    var widened: [WidenedDecl] { plans.values.flatMap(\.widened) }

    func model(for path: String) -> FileModel? {
        if let cached = models[path] { return cached }
        guard let text = sources.text(of: path) else {
            problems.append("\(path):1: cannot read source file")
            return nil
        }
        let model = FileModel(path: path, text: text)
        models[path] = model
        return model
    }

    func plan(for path: String) -> AccessPlan? {
        if let cached = plans[path] { return cached }
        guard let model = model(for: path) else { return nil }
        let plan = AccessPlan(model: model)
        plans[path] = plan
        return plan
    }

    func synthesizeInits() {
        for (path, plan) in plans.sorted(by: { $0.key < $1.key }) {
            for id in plan.initSites {
                let site = plan.model.sites[id]
                do {
                    guard let generated = try MemberwiseInit(model: plan.model, site: site).generate() else { continue }
                    plan.addEdit(generated.edit)
                    inits.append(InitEntry(file: path, line: site.line, type: site.name))
                } catch let failure as InitFailure {
                    plan.problem(line: site.line, "cannot write package init for \(site.name): \(failure.message)")
                } catch {
                    plan.problem(line: site.line, "cannot write package init for \(site.name): \(error)")
                }
            }
        }
    }

    func collectProblems() -> [String] {
        problems + plans.values.flatMap(\.problems)
    }

    func contents(extra: [String: [TextEdit]] = [:]) -> [String: String] {
        var result = [String: String]()
        for path in Set(plans.keys).union(extra.keys).sorted() {
            guard let model = model(for: path) else { continue }
            let edits = (plans[path]?.edits ?? []) + (extra[path] ?? [])
            let updated = TextEditor.apply(edits, to: model.text)
            if updated != model.text { result[path] = updated }
        }
        return result
    }
}
