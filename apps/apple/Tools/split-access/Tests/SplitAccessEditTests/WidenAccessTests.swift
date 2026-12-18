import Testing
@testable import SplitAccessEdit

struct WidenAccessTests {
    private func fixture(_ source: String) -> Fixture {
        Fixture(
            files: ["App/Chat/Model.swift": source, "App/Shell/Use.swift": "import SwiftUI\n"],
            modules: ["App/Chat/Model.swift": "ChatFeature"]
        )
    }

    private func widened(_ source: String, symbol: String, kind: String = "instanceMethod", at needle: String, nth: Int = 1) -> String {
        let box = fixture(source)
        let reference = box.reference(
            from: "App/Shell/Use.swift", symbol: symbol, kind: kind, defFile: "App/Chat/Model.swift", at: needle, nth: nth
        )
        return box.result([reference], file: "App/Chat/Model.swift")
    }

    @Test func packageGoesAfterAttributesOnTheSameLine() {
        let output = widened("@MainActor final class Model {}\n", symbol: "Model", kind: "class", at: "Model")
        #expect(output == "@MainActor package final class Model {}\n")
    }

    @Test func packageGoesAfterAttributesOnTheirOwnLine() {
        let output = widened("@MainActor\n@Observable\nfinal class Model {}\n", symbol: "Model", kind: "class", at: "Model")
        #expect(output == "@MainActor\n@Observable\npackage final class Model {}\n")
    }

    @Test func plainDeclarationGetsPackageFirst() {
        let output = widened("struct Row {\n    static func make() {}\n}\n", symbol: "make()", kind: "staticMethod", at: "make")
        #expect(output == "package struct Row {\n    package static func make() {}\n}\n")
    }

    @Test func enclosingTypesAreWidened() {
        let source = "struct Outer {\n    struct Inner {\n        func run() {}\n    }\n}\n"
        let result = fixture(source)
        let reference = result.reference(
            from: "App/Shell/Use.swift", symbol: "run()", defFile: "App/Chat/Model.swift", at: "run"
        )
        let outcome = result.widen([reference])
        #expect(outcome.contents["App/Chat/Model.swift"]
            == "package struct Outer {\n    package struct Inner {\n        package func run() {}\n    }\n}\n")
        #expect(outcome.summary.widened.map(\.decl) == ["struct Outer", "struct Inner", "func run()"])
        #expect(outcome.summary.widened.map(\.line) == [1, 2, 3])
    }

    @Test func publicOpenAndPackageDeclarationsStayUntouched() {
        let source = "public struct A { public func f() {} }\nopen class B { open func g() {} }\npackage struct C { package func h() {} }\n"
        let box = fixture(source)
        let references = [
            box.reference(from: "App/Shell/Use.swift", symbol: "f()", defFile: "App/Chat/Model.swift", at: "f"),
            box.reference(from: "App/Shell/Use.swift", symbol: "g()", defFile: "App/Chat/Model.swift", at: "g"),
            box.reference(from: "App/Shell/Use.swift", symbol: "h()", defFile: "App/Chat/Model.swift", at: "h"),
        ]
        let outcome = box.widen(references)
        #expect(outcome.contents["App/Chat/Model.swift"] == nil)
        #expect(outcome.summary.widened.isEmpty)
    }

    @Test func explicitInternalIsReplaced() {
        let output = widened("internal func run() {}\n", symbol: "run()", at: "run")
        #expect(output == "package func run() {}\n")
    }

    @Test func privateSetKeepsItsSetterAccess() {
        let output = widened("struct S {\n    private(set) var count = 0\n}\n", symbol: "count", kind: "instanceProperty", at: "count")
        #expect(output == "package struct S {\n    package private(set) var count = 0\n}\n")
    }

    @Test func privateDeclarationIsReportedNotEdited() {
        let box = fixture("struct S {\n    private func hidden() {}\n}\n")
        let reference = box.reference(
            from: "App/Shell/Use.swift", symbol: "hidden()", defFile: "App/Chat/Model.swift", at: "hidden", line: 7
        )
        let outcome = box.widen([reference])
        #expect(outcome.summary.problems.count == 1)
        #expect(outcome.summary.problems[0].hasPrefix("App/Chat/Model.swift:2: "))
        #expect(outcome.summary.problems[0].contains("App/Shell/Use.swift:7"))
        #expect(outcome.contents["App/Chat/Model.swift"] == "package struct S {\n    private func hidden() {}\n}\n")
    }

    @Test func extensionMemberAndItsTypeInTheSameFileAreWidened() {
        let source = "struct Row {}\n\nextension Row {\n    func draw() {}\n}\n"
        let output = widened(source, symbol: "draw()", at: "draw")
        #expect(output == "package struct Row {}\n\nextension Row {\n    package func draw() {}\n}\n")
    }

    @Test func publicExtensionMembersAreAlreadyWideEnough() {
        let source = "package struct Row {}\n\npackage extension Row {\n    func draw() {}\n}\n"
        #expect(widened(source, symbol: "draw()", at: "draw") == source)
    }

    @Test func protocolRequirementWidensTheProtocolOnly() {
        let output = widened("protocol Runner {\n    func run()\n}\n", symbol: "run()", at: "run")
        #expect(output == "package protocol Runner {\n    func run()\n}\n")
    }

    @Test func enumCaseWidensTheEnum() {
        let output = widened("enum Mode {\n    case on, off\n}\n", symbol: "off", kind: "enumConstant", at: "off")
        #expect(output == "package enum Mode {\n    case on, off\n}\n")
    }

    @Test func variableWithSeveralNamesIsWidenedOnce() {
        let box = fixture("struct S {\n    var a = 1, b = 2\n}\n")
        let references = ["a", "b"].map {
            box.reference(from: "App/Shell/Use.swift", symbol: $0, kind: "instanceProperty", defFile: "App/Chat/Model.swift", at: $0, nth: 1)
        }
        #expect(box.widen(references).contents["App/Chat/Model.swift"] == "package struct S {\n    package var a = 1, b = 2\n}\n")
    }

    @Test func sameModuleReferencesChangeNothing() {
        let box = Fixture(
            files: ["App/Chat/A.swift": "struct A {}\n", "App/Chat/B.swift": "struct B {}\n"],
            modules: ["App/Chat/A.swift": "ChatFeature", "App/Chat/B.swift": "ChatFeature"]
        )
        let reference = box.reference(from: "App/Chat/B.swift", symbol: "A", kind: "struct", defFile: "App/Chat/A.swift", at: "A")
        let outcome = box.widen([reference])
        #expect(outcome.contents.isEmpty)
        #expect(outcome.summary == WidenSummary())
    }

    @Test func testFilesDoNotWidenBecauseTestableImportReachesInternal() {
        let box = Fixture(
            files: ["App/Chat/A.swift": "struct A {}\n", "Tests/ATests.swift": "@testable import Pal\n"],
            modules: ["App/Chat/A.swift": "ChatFeature"]
        )
        let reference = box.reference(from: "Tests/ATests.swift", symbol: "A", kind: "struct", defFile: "App/Chat/A.swift", at: "A")
        #expect(box.widen([reference]).contents["App/Chat/A.swift"] == nil)
    }

    @Test func staleDeclarationPositionsStillResolveByName() {
        let box = fixture("\n\nstruct S {\n    func run() {}\n    func runAgain() {}\n}\n")
        var reference = box.reference(from: "App/Shell/Use.swift", symbol: "runAgain()", defFile: "App/Chat/Model.swift", at: "runAgain")
        reference.defLine += 4
        let output = box.result([reference], file: "App/Chat/Model.swift")
        #expect(output.contains("package func runAgain()"))
        #expect(!output.contains("package func run()"))
    }

    @Test func unresolvableDeclarationIsReported() {
        let box = fixture("struct S {}\n")
        var reference = box.reference(from: "App/Shell/Use.swift", symbol: "ghost()", defFile: "App/Chat/Model.swift", at: "S")
        reference.defLine = 40
        let outcome = box.widen([reference])
        #expect(outcome.summary.problems.count == 1)
        #expect(outcome.summary.problems[0].hasPrefix("App/Chat/Model.swift:40: "))
    }
}
