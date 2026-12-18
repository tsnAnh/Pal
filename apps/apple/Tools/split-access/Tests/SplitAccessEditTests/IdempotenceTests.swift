import Testing
@testable import SplitAccessEdit

struct IdempotenceTests {
    private func scenario() -> (Fixture, [Reference]) {
        let model = """
        import SwiftUI

        @MainActor
        final class Model {
            var title = ""
            func run() {}
        }

        struct Card {
            let id: Int
            var note: String?
        }

        """
        let box = Fixture(
            files: [
                "App/Chat/Model.swift": model,
                "App/Shell/Use.swift": "import SwiftUI\nimport SetupFeature\n\nstruct Use {}\n",
                "Tests/ModelTests.swift": "@testable import Pal\n",
            ],
            modules: ["App/Chat/Model.swift": "ChatFeature", "App/Setup/Flow.swift": "SetupFeature"]
        )
        let references = [
            box.reference(from: "App/Shell/Use.swift", symbol: "Model", kind: "class", defFile: "App/Chat/Model.swift", at: "Model"),
            box.reference(from: "App/Shell/Use.swift", symbol: "run()", defFile: "App/Chat/Model.swift", at: "run"),
            box.reference(from: "App/Shell/Use.swift", symbol: "title", kind: "instanceProperty", defFile: "App/Chat/Model.swift", at: "title"),
            box.reference(
                from: "App/Shell/Use.swift", symbol: "init(id:note:)", kind: "constructor", defFile: "App/Chat/Model.swift",
                at: "Card", container: "Card"
            ),
            box.reference(from: "Tests/ModelTests.swift", symbol: "Model", kind: "class", defFile: "App/Chat/Model.swift", at: "Model"),
        ]
        return (box, references)
    }

    @Test func secondRunOnTheResultChangesNothing() {
        let (box, references) = scenario()
        let first = box.widen(references)
        #expect(!first.contents.isEmpty)
        var next = box
        next.files.merge(first.contents) { _, new in new }
        let second = next.widen(references)
        #expect(second.contents.isEmpty)
        #expect(second.summary == WidenSummary())
    }

    @Test func firstRunProducesTheExpectedSources() {
        let (box, references) = scenario()
        let outcome = box.widen(references)
        let expected = """
        import SwiftUI

        @MainActor
        package final class Model {
            package var title = ""
            package func run() {}
        }

        package struct Card {
            let id: Int
            var note: String?

            package init(id: Int, note: String? = nil) {
                self.id = id
                self.note = note
            }
        }

        """
        #expect(outcome.contents["App/Chat/Model.swift"] == expected)
        #expect(outcome.contents["App/Shell/Use.swift"] == "import SwiftUI\nimport ChatFeature\n\nstruct Use {}\n")
        #expect(outcome.contents["Tests/ModelTests.swift"] == "@testable import ChatFeature\n")
    }
}
