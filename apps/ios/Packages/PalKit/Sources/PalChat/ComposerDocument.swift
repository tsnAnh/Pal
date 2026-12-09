import Foundation

public struct ComposerReference: Sendable, Hashable {
    public let raw: String
    public let path: String
    public let name: String
    public let kind: FileMentionKind

    public init(raw: String, path: String, kind: FileMentionKind) {
        self.raw = raw
        self.path = path
        self.kind = kind
        name = MessageFiles.fileName(of: path)
    }
}

public struct ComposerDocument: Sendable, Equatable {
    public enum Piece: Sendable, Equatable {
        case text(String)
        case reference(ComposerReference)
    }

    public private(set) var pieces: [Piece]

    public init(pieces: [Piece]) {
        var merged: [Piece] = []
        for piece in pieces {
            if case .text(let text) = piece {
                if text.isEmpty { continue }
                if case .text(let previous)? = merged.last {
                    merged[merged.count - 1] = .text(previous + text)
                    continue
                }
            }
            merged.append(piece)
        }
        self.pieces = merged
    }

    public init(draft: String) {
        var pieces: [Piece] = []
        var cursor = draft.startIndex
        for mention in FileMentions.find(in: draft) where Self.isFinished(mention, in: draft) {
            pieces.append(.text(String(draft[cursor..<mention.range.lowerBound])))
            pieces.append(.reference(ComposerReference(raw: String(draft[mention.range]), path: mention.path, kind: mention.kind)))
            cursor = mention.range.upperBound
        }
        pieces.append(.text(String(draft[cursor...])))
        self.init(pieces: pieces)
    }

    public var draft: String {
        pieces.reduce(into: "") { result, piece in
            switch piece {
            case .text(let text): result += text
            case .reference(let reference): result += reference.raw
            }
        }
    }

    public var references: [ComposerReference] {
        pieces.compactMap { if case .reference(let reference) = $0 { reference } else { nil } }
    }

    public var displayLength: Int {
        pieces.reduce(0) { total, piece in
            switch piece {
            case .text(let text): total + text.utf16.count
            case .reference: total + 1
            }
        }
    }

    public func displayOffset(forRaw raw: Int) -> Int {
        var rawStart = 0
        var displayStart = 0
        for piece in pieces {
            switch piece {
            case .text(let text):
                let length = text.utf16.count
                if raw <= rawStart + length { return displayStart + max(0, raw - rawStart) }
                rawStart += length
                displayStart += length
            case .reference(let reference):
                let length = reference.raw.utf16.count
                if raw <= rawStart { return displayStart }
                if raw < rawStart + length { return raw - rawStart < length - (raw - rawStart) ? displayStart : displayStart + 1 }
                rawStart += length
                displayStart += 1
            }
        }
        return displayStart
    }

    public func rawOffset(forDisplay display: Int) -> Int {
        var rawStart = 0
        var displayStart = 0
        for piece in pieces {
            switch piece {
            case .text(let text):
                let length = text.utf16.count
                if display <= displayStart + length { return rawStart + max(0, display - displayStart) }
                rawStart += length
                displayStart += length
            case .reference(let reference):
                if display <= displayStart { return rawStart }
                rawStart += reference.raw.utf16.count
                displayStart += 1
            }
        }
        return rawStart
    }

    private static func isFinished(_ mention: FileMention, in draft: String) -> Bool {
        guard let end = draft[mention.range.upperBound...].firstIndex(where: \.isWhitespace) else { return false }
        return end < draft.endIndex
    }
}
