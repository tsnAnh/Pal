import Foundation
@testable import SplitAccessEdit

struct Fixture {
    var files: [String: String]
    var modules: ModuleMap

    init(files: [String: String], modules: [String: String], appModule: String = "Pal") {
        self.files = files
        self.modules = ModuleMap(appModule: appModule, modules: modules)
    }

    func reference(
        from file: String, symbol: String, kind: String = "instanceMethod",
        defFile: String, at needle: String, nth: Int = 1, container: String = "", line: Int = 1
    ) -> Reference {
        let position = Fixture.locate(needle, in: files[defFile] ?? "", nth: nth)
        return Reference(
            file: file, line: line, column: 1, symbol: symbol, usr: "usr-\(symbol)", kind: kind,
            defFile: defFile, defLine: position.line, defColumn: position.column, defContainer: container
        )
    }

    func widen(_ references: [Reference]) -> WidenResult {
        Widener(modules: modules).run(sources: DictionarySources(files), references: references)
    }

    func result(_ references: [Reference], file: String) -> String {
        widen(references).contents[file] ?? files[file] ?? ""
    }

    static func locate(_ needle: String, in text: String, nth: Int = 1) -> (line: Int, column: Int) {
        var searchStart = text.startIndex
        var found: Range<String.Index>?
        for _ in 0..<nth {
            guard let range = text.range(of: needle, range: searchStart..<text.endIndex) else { break }
            found = range
            searchStart = range.upperBound
        }
        guard let found else { return (0, 0) }
        let prefix = text[..<found.lowerBound]
        let line = prefix.filter { $0 == "\n" }.count + 1
        let lineStart = prefix.lastIndex(of: "\n").map { prefix.index(after: $0) } ?? text.startIndex
        return (line, text[lineStart..<found.lowerBound].utf8.count + 1)
    }
}
