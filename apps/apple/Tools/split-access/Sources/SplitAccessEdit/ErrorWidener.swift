public struct ErrorWidener {
    public let appRoot: String

    public init(appRoot: String) {
        self.appRoot = appRoot
    }

    public func run(sources: SourceReader, logs: [String]) -> ErrorWidenResult {
        let book = PlanBook(sources: sources)
        for diagnostic in BuildLogParser.parse(logs, appRoot: appRoot) {
            guard let plan = book.plan(for: diagnostic.file) else { continue }
            guard let site = plan.model.site(line: diagnostic.line, column: diagnostic.column) else {
                if plan.model.isAlreadyWidened(line: diagnostic.line) { continue }
                plan.problem(line: diagnostic.line, "no declaration starts at column \(diagnostic.column)")
                continue
            }
            let resolution: Resolution = diagnostic.isInitializer && site.canHoldImplicitInit
                ? .implicitInit(site) : .declaration(site)
            plan.apply(resolution, reason: "the build reports it as inaccessible")
        }
        book.synthesizeInits()
        let summary = ErrorWidenSummary(
            widened: Array(Set(book.widened)).sorted(),
            inits: Array(Set(book.inits)).sorted(),
            problems: Array(Set(book.collectProblems())).sorted()
        )
        return ErrorWidenResult(contents: book.contents(), summary: summary)
    }
}
