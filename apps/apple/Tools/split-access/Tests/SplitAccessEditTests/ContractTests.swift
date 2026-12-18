import Foundation
import Testing
@testable import SplitAccessEdit

struct ContractTests {
    @Test func referenceEncodesTheDocumentedKeys() throws {
        let reference = Reference(
            file: "App/A.swift", line: 3, column: 4, symbol: "A", usr: "s:A", kind: "struct",
            defFile: "App/B.swift", defLine: 1, defColumn: 8, defContainer: ""
        )
        let data = try JSONEncoder().encode(reference)
        let object = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
        #expect(Set(object.keys) == ["file", "line", "column", "symbol", "usr", "kind", "def_file", "def_line", "def_column", "def_container"])
    }

    @Test func summaryEncodesTheDocumentedKeys() throws {
        let data = try JSONEncoder().encode(WidenSummary())
        let object = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
        #expect(Set(object.keys) == ["widened", "inits", "imports_added", "imports_removed", "problems"])
    }

    @Test func modulesFileDecodesAndDefaultsToTheAppModule() throws {
        let json = #"{"app_module": "Pal", "modules": {"App/Chat/ChatView.swift": "ChatFeature"}}"#
        let map = try ModuleMap.decode(Data(json.utf8))
        #expect(map.module(of: "App/Chat/ChatView.swift") == "ChatFeature")
        #expect(map.module(of: "App/Other.swift") == "Pal")
        #expect(map.managedModules == ["ChatFeature"])
    }

    @Test func malformedModulesFileFails() {
        #expect(throws: (any Error).self) { try ModuleMap.decode(Data(#"{"modules": {}}"#.utf8)) }
    }

    @Test func textEditsApplyBackToFrontAndKeepInsertionOrder() {
        let edits = [
            TextEdit.insert("A", at: 2), TextEdit.insert("B", at: 2), TextEdit(start: 0, end: 1, text: "xx"),
        ]
        #expect(TextEditor.apply(edits, to: "abcd") == "xxbABcd")
    }
}
