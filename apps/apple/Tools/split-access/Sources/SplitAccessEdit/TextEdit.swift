struct TextEdit: Hashable {
    var start: Int
    var end: Int
    var text: String

    static func insert(_ text: String, at offset: Int) -> TextEdit {
        TextEdit(start: offset, end: offset, text: text)
    }
}

enum TextEditor {
    static func apply(_ edits: [TextEdit], to source: String) -> String {
        var seen = Set<TextEdit>()
        let unique = edits.filter { seen.insert($0).inserted }
        var bytes = Array(source.utf8)
        let ordered = unique.enumerated().sorted { ($0.element.start, $0.offset) > ($1.element.start, $1.offset) }
        for entry in ordered {
            bytes.replaceSubrange(entry.element.start..<entry.element.end, with: Array(entry.element.text.utf8))
        }
        return String(bytes: bytes, encoding: .utf8) ?? source
    }
}
