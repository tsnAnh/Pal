import Foundation

public enum FileMentionKind: Sendable, Equatable {
    case document
    case image
    case code
    case folder

    init(path: String, isFolder: Bool) {
        if isFolder {
            self = .folder
            return
        }
        let fileName = MessageFiles.fileName(of: path)
        if MessageImages.imageExtensions.contains((fileName as NSString).pathExtension.lowercased()) {
            self = .image
        } else if ChatDocumentKind(fileName: fileName) == .code {
            self = .code
        } else {
            self = .document
        }
    }
}

public struct FileMention: Sendable, Hashable {
    public let range: Range<String.Index>
    public let path: String
    public let kind: FileMentionKind

    public var name: String { MessageFiles.fileName(of: path) }
    public var reference: FileReference { FileReference(path: path, directive: "") }
}

public enum FileMentions {
    private static let scopes = ["@file:", "@folder:"]
    private static let trailingMarks: Set<Character> = [".", ",", ";", ":", "!", "?", "'", "\"", "*", "_", ")", "]", "}", ">"]
    private static let leadingBoundaries: Set<Character> = ["(", "[", "{", "<", "\"", "'"]

    public static func find(in text: String) -> [FileMention] {
        guard text.contains("@") else { return [] }
        var mentions: [FileMention] = []
        var cursor = text.startIndex
        while cursor < text.endIndex {
            guard text[cursor] == "@", startsToken(at: cursor, in: text),
                  let scope = scopes.first(where: { text[cursor...].hasPrefix($0) })
            else {
                cursor = text.index(after: cursor)
                continue
            }
            let valueStart = text.index(cursor, offsetBy: scope.count)
            guard let value = value(in: text, from: valueStart) else {
                cursor = valueStart
                continue
            }
            let isFolder = scope == "@folder:" || value.path.hasSuffix("/")
            let path = isFolder && value.path.count > 1 ? String(value.path.reversed().drop { $0 == "/" }.reversed()) : value.path
            mentions.append(FileMention(
                range: cursor..<value.end, path: path, kind: FileMentionKind(path: path, isFolder: isFolder)
            ))
            cursor = value.end
        }
        return mentions
    }

    private static func startsToken(at index: String.Index, in text: String) -> Bool {
        guard index > text.startIndex else { return true }
        let previous = text[text.index(before: index)]
        return previous.isWhitespace || leadingBoundaries.contains(previous)
    }

    private static func value(in text: String, from start: String.Index) -> (path: String, end: String.Index)? {
        guard start < text.endIndex else { return nil }
        if text[start] == "`" {
            let bodyStart = text.index(after: start)
            guard let close = text[bodyStart...].firstIndex(of: "`"), close > bodyStart else { return nil }
            return (String(text[bodyStart..<close]), text.index(after: close))
        }
        var end = start
        while end < text.endIndex, !text[end].isWhitespace { end = text.index(after: end) }
        while end > start, shouldTrim(text[text.index(before: end)], in: text[start..<end]) {
            end = text.index(before: end)
        }
        guard end > start else { return nil }
        return (String(text[start..<end]), end)
    }

    private static func shouldTrim(_ mark: Character, in token: Substring) -> Bool {
        guard trailingMarks.contains(mark) else { return false }
        guard mark == ")" else { return true }
        return token.filter { $0 == ")" }.count > token.filter { $0 == "(" }.count
    }
}
