import Testing
@testable import SplitAccessEdit

struct ImportTests {
    private let modules = [
        "App/Chat/Model.swift": "ChatFeature",
        "App/Setup/Flow.swift": "SetupFeature",
        "App/Chat/View.swift": "ChatFeature",
    ]

    private func fixture(_ extra: [String: String]) -> Fixture {
        var files = [
            "App/Chat/Model.swift": "struct Model {}\n",
            "App/Setup/Flow.swift": "struct Flow {}\n",
            "App/Shell/Use.swift": "import SwiftUI\nimport PalDesign\n\nstruct Use {}\n",
            "App/Chat/View.swift": "import SwiftUI\n\nstruct ChatView {}\n",
        ]
        files.merge(extra) { _, new in new }
        return Fixture(files: files, modules: modules)
    }

    @Test func importIsAddedAfterTheLastImport() {
        let box = fixture([:])
        let references = [
            box.reference(from: "App/Shell/Use.swift", symbol: "Model", kind: "struct", defFile: "App/Chat/Model.swift", at: "Model"),
            box.reference(from: "App/Shell/Use.swift", symbol: "Flow", kind: "struct", defFile: "App/Setup/Flow.swift", at: "Flow"),
        ]
        let outcome = box.widen(references)
        #expect(outcome.contents["App/Shell/Use.swift"]
            == "import SwiftUI\nimport PalDesign\nimport ChatFeature\nimport SetupFeature\n\nstruct Use {}\n")
        #expect(outcome.summary.importsAdded.map(\.module) == ["ChatFeature", "SetupFeature"])
    }

    @Test func importIsNotDuplicated() {
        let box = fixture(["App/Shell/Use.swift": "import ChatFeature\nimport SwiftUI\n"])
        let reference = box.reference(from: "App/Shell/Use.swift", symbol: "Model", kind: "struct", defFile: "App/Chat/Model.swift", at: "Model")
        let outcome = box.widen([reference])
        #expect(outcome.contents["App/Shell/Use.swift"] == nil)
        #expect(outcome.summary.importsAdded.isEmpty)
    }

    @Test func staleImportOfAManagedModuleIsRemoved() {
        let box = fixture(["App/Shell/Use.swift": "import SwiftUI\nimport ChatFeature\nimport PalDesign\n\nstruct Use {}\n"])
        let outcome = box.widen([])
        #expect(outcome.contents["App/Shell/Use.swift"] == "import SwiftUI\nimport PalDesign\n\nstruct Use {}\n")
        #expect(outcome.summary.importsRemoved == [ImportEntry(file: "App/Shell/Use.swift", module: "ChatFeature")])
    }

    @Test func importOfAStillReferencedModuleStays() {
        let box = fixture(["App/Shell/Use.swift": "import ChatFeature\n"])
        let reference = box.reference(from: "App/Shell/Use.swift", symbol: "Model", kind: "struct", defFile: "App/Chat/Model.swift", at: "Model")
        #expect(box.widen([reference]).summary.importsRemoved.isEmpty)
    }

    @Test func appModuleIsNeverImportedAndReferencesToItAreReported() {
        let box = fixture(["App/Shell/Root.swift": "struct Root {}\n"])
        let reference = box.reference(
            from: "App/Chat/View.swift", symbol: "Root", kind: "struct", defFile: "App/Shell/Root.swift", at: "Root", line: 5
        )
        let outcome = box.widen([reference])
        #expect(outcome.contents["App/Chat/View.swift"] == nil)
        #expect(outcome.summary.problems.count == 1)
        #expect(outcome.summary.problems[0].hasPrefix("App/Chat/View.swift:5: "))
    }

    @Test func fileWithoutImportsGetsOneAtTheTop() {
        let box = fixture(["App/Shell/Use.swift": "// header\n\nstruct Use {}\n"])
        let reference = box.reference(from: "App/Shell/Use.swift", symbol: "Model", kind: "struct", defFile: "App/Chat/Model.swift", at: "Model")
        #expect(box.result([reference], file: "App/Shell/Use.swift") == "// header\n\nimport ChatFeature\n\nstruct Use {}\n")
    }

    @Test func testableImportIsReplacedPerReferencedModule() {
        let box = fixture(["Tests/UseTests.swift": "import Testing\n@testable import Pal\n\nstruct UseTests {}\n"])
        let references = [
            box.reference(from: "Tests/UseTests.swift", symbol: "Model", kind: "struct", defFile: "App/Chat/Model.swift", at: "Model"),
            box.reference(from: "Tests/UseTests.swift", symbol: "Flow", kind: "struct", defFile: "App/Setup/Flow.swift", at: "Flow"),
        ]
        let outcome = box.widen(references)
        #expect(outcome.contents["Tests/UseTests.swift"]
            == "import Testing\n@testable import ChatFeature\n@testable import SetupFeature\n\nstruct UseTests {}\n")
        #expect(outcome.summary.importsRemoved == [ImportEntry(file: "Tests/UseTests.swift", module: "Pal")])
    }

    @Test func testableAppImportStaysWhenAppSymbolsAreStillUsed() {
        let box = fixture(["App/Shell/Root.swift": "struct Root {}\n", "Tests/UseTests.swift": "@testable import Pal\n"])
        let references = [
            box.reference(from: "Tests/UseTests.swift", symbol: "Model", kind: "struct", defFile: "App/Chat/Model.swift", at: "Model"),
            box.reference(from: "Tests/UseTests.swift", symbol: "Root", kind: "struct", defFile: "App/Shell/Root.swift", at: "Root"),
        ]
        let outcome = box.widen(references)
        #expect(outcome.contents["Tests/UseTests.swift"] == "@testable import Pal\n@testable import ChatFeature\n")
        #expect(outcome.summary.importsRemoved.isEmpty)
    }

    @Test func testFileWithOnlyAppReferencesIsUntouched() {
        let box = fixture(["App/Shell/Root.swift": "struct Root {}\n", "Tests/UseTests.swift": "@testable import Pal\n"])
        let reference = box.reference(from: "Tests/UseTests.swift", symbol: "Root", kind: "struct", defFile: "App/Shell/Root.swift", at: "Root")
        #expect(box.widen([reference]).contents.isEmpty)
    }
}
