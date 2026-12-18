import Testing
@testable import SplitAccessEdit

struct ErrorLogTests {
    private let root = "/work/apps/apple"

    private func box(_ source: String) -> DictionarySources {
        DictionarySources(["App/Chat/Model.swift": source, "App/Chat/Other.swift": "struct Other {}\n"])
    }

    private func log(line: Int, column: Int, symbol: String, note: String? = nil) -> String {
        var text = "\(root)/App/Shell/Use.swift:9:5: error: '\(symbol)' is inaccessible due to 'internal' protection level\n"
        text += "     |  ^\n"
        text += "\(root)/App/Chat/Model.swift:\(line):\(column): note: \(note ?? "'\(symbol)' declared here")\n"
        return text
    }

    @Test func inaccessibleErrorWidensTheNoteLocation() {
        let sources = box("struct Model {\n    func run() {}\n}\n")
        let result = ErrorWidener(appRoot: root).run(sources: sources, logs: [log(line: 2, column: 10, symbol: "run()")])
        #expect(result.contents["App/Chat/Model.swift"] == "package struct Model {\n    package func run() {}\n}\n")
        #expect(result.summary.widened.map(\.decl) == ["struct Model", "func run()"])
        #expect(result.summary.problems.isEmpty)
    }

    @Test func fixpointIsReachedWhenNothingIsLeftToWiden() {
        let sources = box("package struct Model {\n    package func run() {}\n}\n")
        let result = ErrorWidener(appRoot: root).run(sources: sources, logs: [log(line: 2, column: 18, symbol: "run()")])
        #expect(result.summary.widened.isEmpty)
        #expect(result.contents.isEmpty)
    }

    @Test func staleLogForAnAlreadyWidenedDeclarationIsNotAProblem() {
        let sources = box("package struct Model {\n    package func run() {}\n}\n")
        let result = ErrorWidener(appRoot: root).run(sources: sources, logs: [log(line: 2, column: 10, symbol: "run()")])
        #expect(result.summary.problems.isEmpty)
        #expect(result.contents.isEmpty)
    }

    @Test func repeatedErrorsAcrossLogsWidenOnce() {
        let sources = box("struct Model {\n    func run() {}\n}\n")
        let one = log(line: 2, column: 10, symbol: "run()")
        let result = ErrorWidener(appRoot: root).run(sources: sources, logs: [one + one, one])
        #expect(result.summary.widened.count == 2)
        #expect(result.contents["App/Chat/Model.swift"]?.components(separatedBy: "package").count == 3)
    }

    @Test func implicitInitializerErrorWritesTheInit() {
        let sources = box("struct Model {\n    let id: Int\n}\n")
        let text = "\(root)/App/Shell/Use.swift:9:5: error: 'Model' initializer is inaccessible due to 'internal' protection level\n"
            + "\(root)/App/Chat/Model.swift:1:8: note: 'init(id:)' declared here\n"
        let result = ErrorWidener(appRoot: root).run(sources: sources, logs: [text])
        #expect(result.contents["App/Chat/Model.swift"]?.contains("package init(id: Int) {") == true)
        #expect(result.summary.inits == [InitEntry(file: "App/Chat/Model.swift", line: 1, type: "Model")])
    }

    @Test func witnessErrorsWidenTheDeclarationAtTheErrorLocation() {
        let sources = box("package struct Model: Runner {\n    func run() {}\n    var name: String { \"\" }\n}\n")
        let text = """
        \(root)/App/Chat/Model.swift:2:10: error: method 'run()' must be as accessible as its enclosing type because it matches a requirement \
        in protocol 'Runner'
        \(root)/App/Chat/Model.swift:2:10: note: mark the instance method as 'package' to satisfy the requirement
        \(root)/App/Chat/Model.swift:3:9: error: property 'name' must be declared package because it matches a requirement in package protocol 'Runner'
        """
        let result = ErrorWidener(appRoot: root).run(sources: sources, logs: [text])
        #expect(result.contents["App/Chat/Model.swift"]
            == "package struct Model: Runner {\n    package func run() {}\n    package var name: String { \"\" }\n}\n")
    }

    @Test func locationsOutsideAppAreIgnored() {
        let text = "\(root)/App/Shell/Use.swift:9:5: error: 'run()' is inaccessible due to 'internal' protection level\n"
            + "\(root)/Packages/PalKit/Sources/PalChat/Model.swift:2:10: note: 'run()' declared here\n"
        let result = ErrorWidener(appRoot: root).run(sources: box("struct Model {}\n"), logs: [text])
        #expect(result.contents.isEmpty)
        #expect(result.summary.widened.isEmpty)
    }

    @Test func unrelatedErrorsAndNotesAreIgnored() {
        let text = "\(root)/App/Shell/Use.swift:9:5: error: cannot find 'x' in scope\n"
            + "\(root)/App/Chat/Model.swift:2:10: note: 'run()' declared here\n"
        let result = ErrorWidener(appRoot: root).run(sources: box("struct Model {\n    func run() {}\n}\n"), logs: [text])
        #expect(result.contents.isEmpty)
    }

    @Test func unknownLocationIsReported() {
        let sources = box("struct Model {}\n")
        let result = ErrorWidener(appRoot: root).run(sources: sources, logs: [log(line: 1, column: 99, symbol: "x")])
        #expect(result.summary.problems.count == 1)
        #expect(result.summary.problems[0].hasPrefix("App/Chat/Model.swift:1: "))
    }

    @Test func privateDeclarationInTheNoteIsReported() {
        let sources = box("struct Model {\n    private func run() {}\n}\n")
        let result = ErrorWidener(appRoot: root).run(sources: sources, logs: [log(line: 2, column: 18, symbol: "run()")])
        #expect(result.summary.problems.count == 1)
        #expect(result.summary.problems[0].hasPrefix("App/Chat/Model.swift:2: "))
    }
}
