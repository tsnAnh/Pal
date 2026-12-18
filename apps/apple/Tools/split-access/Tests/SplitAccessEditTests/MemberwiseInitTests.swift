import Testing
@testable import SplitAccessEdit

struct MemberwiseInitTests {
    private func initCall(_ source: String, type: String = "Card") -> (box: Fixture, reference: Reference) {
        let box = Fixture(
            files: ["App/Chat/Card.swift": source, "App/Shell/Use.swift": "import SwiftUI\n"],
            modules: ["App/Chat/Card.swift": "ChatFeature"]
        )
        let reference = box.reference(
            from: "App/Shell/Use.swift", symbol: "init()", kind: "constructor", defFile: "App/Chat/Card.swift",
            at: type, container: type
        )
        return (box, reference)
    }

    private func generated(_ source: String) -> String {
        let call = initCall(source)
        return call.box.result([call.reference], file: "App/Chat/Card.swift")
    }

    @Test func plainLetAndVarWithDefaults() {
        let output = generated("struct Card {\n    let id: Int\n    var title = \"\"\n    let kind = 3\n    var note: String?\n}\n")
        let expected = """
        package struct Card {
            let id: Int
            var title = ""
            let kind = 3
            var note: String?

            package init(id: Int, title: String = "", note: String? = nil) {
                self.id = id
                self.title = title
                self.note = note
            }
        }

        """
        #expect(output == expected)
    }

    @Test func bindingAndBindableParameters() {
        let output = generated("struct Card {\n    @Binding var isOn: Bool\n    @Bindable var model: Model\n}\n")
        let expected = """
        package struct Card {
            @Binding var isOn: Bool
            @Bindable var model: Model

            package init(isOn: Binding<Bool>, model: Model) {
                self._isOn = isOn
                self._model = Bindable(wrappedValue: model)
            }
        }

        """
        #expect(output == expected)
    }

    @Test func closureParametersAreEscaping() {
        let output = generated("struct Card {\n    var onTap: () -> Void\n    var maybe: (() -> Void)?\n}\n")
        #expect(output.contains("package init(onTap: @escaping () -> Void, maybe: (() -> Void)? = nil) {"))
    }

    @Test func staticAndComputedPropertiesAreSkipped() {
        let body = "    static let shared = 1\n    var a: Int\n    var doubled: Int { a * 2 }\n    var seen = false { didSet {} }\n"
        let output = generated("struct Card {\n\(body)}\n")
        #expect(output.contains("package init(a: Int, seen: Bool = false) {"))
    }

    @Test func typesAreInferredFromSimpleDefaults() {
        let output = generated("struct Card {\n    var count = 0\n    var ratio = 1.5\n    var model = Model()\n    var ids = Set<Int>()\n}\n")
        #expect(output.contains("package init(count: Int = 0, ratio: Double = 1.5, model: Model = Model(), ids: Set<Int> = Set<Int>()) {"))
    }

    @Test func longSignaturesWrapOneParameterPerLine() {
        let output = generated("""
        struct Card {
            let firstLongName: SomeVeryLongTypeName
            let secondLongName: AnotherVeryLongTypeName
            let third: YetAnotherLongTypeName
        }

        """)
        let expected = """
            package init(
                firstLongName: SomeVeryLongTypeName,
                secondLongName: AnotherVeryLongTypeName,
                third: YetAnotherLongTypeName
            ) {

        """
        #expect(output.contains(expected))
    }

    @Test func emptyStructGetsAnEmptyInit() {
        #expect(generated("struct Card {}\n") == "package struct Card {\n    package init() {}\n}\n")
    }

    @Test func classWithDefaultsGetsPackageInit() {
        let output = generated("final class Card {\n    var count = 0\n}\n")
        #expect(output == "package final class Card {\n    var count = 0\n\n    package init() {}\n}\n")
    }

    @Test func unsupportedWrapperFailsWithTheStructLocation() {
        let call = initCall("\nstruct Card {\n    @State private var open = false\n    let id: Int\n}\n")
        let outcome = call.box.widen([call.reference])
        #expect(outcome.summary.inits.isEmpty)
        #expect(outcome.summary.problems.count == 1)
        #expect(outcome.summary.problems[0].hasPrefix("App/Chat/Card.swift:2: "))
        #expect(outcome.summary.problems[0].contains("@State"))
        #expect(outcome.contents["App/Chat/Card.swift"]?.contains("package struct Card") == true)
        #expect(outcome.contents["App/Chat/Card.swift"]?.contains("package init") == false)
    }

    @Test func lazyPropertyAndUntypedPropertyFail() {
        for body in ["lazy var cache = [Int]()", "var items = makeItems()"] {
            let call = initCall("struct Card {\n    \(body)\n}\n")
            let outcome = call.box.widen([call.reference])
            #expect(outcome.summary.problems.count == 1, "\(body)")
            #expect(outcome.summary.inits.isEmpty, "\(body)")
        }
    }

    @Test func existingExplicitInitIsLeftAlone() {
        let source = "package struct Card {\n    let id: Int\n\n    package init(id: Int) {\n        self.id = id\n    }\n}\n"
        let call = initCall(source)
        let outcome = call.box.widen([call.reference])
        #expect(outcome.contents["App/Chat/Card.swift"] == nil)
        #expect(outcome.summary.inits.isEmpty)
    }

    @Test func initSummaryNamesTheTypeLocation() {
        let call = initCall("\n\nstruct Card {\n    let id: Int\n}\n")
        let outcome = call.box.widen([call.reference])
        #expect(outcome.summary.inits == [InitEntry(file: "App/Chat/Card.swift", line: 3, type: "Card")])
    }
}
