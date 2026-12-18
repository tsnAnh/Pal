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

public struct ComposerBotMention: Sendable, Hashable {
    public let botID: String
    public let name: String

    public init(botID: String, name: String) {
        self.botID = botID
        self.name = name
    }
}

public struct ComposerDocument: Sendable, Equatable {
    public enum Piece: Sendable, Equatable {
        case text(String)
        case reference(ComposerReference)
        case bot(ComposerBotMention)

        public var raw: String {
            switch self {
            case .text(let text): text
            case .reference(let reference): reference.raw
            case .bot(let bot): bot.name
            }
        }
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

    public init(draft: String, mentions: [ComposerMention] = []) {
        var tokens: [(range: Range<String.Index>, piece: Piece)] = []
        for mention in FileMentions.find(in: draft) where Self.isFinished(mention, in: draft) {
            tokens.append((mention.range, .reference(ComposerReference(raw: String(draft[mention.range]), path: mention.path, kind: mention.kind))))
        }
        for mention in mentions {
            guard let range = Self.range(of: mention, in: draft), !tokens.contains(where: { $0.range.overlaps(range) }) else { continue }
            tokens.append((range, .bot(ComposerBotMention(botID: mention.botID, name: mention.name))))
        }
        tokens.sort { $0.range.lowerBound < $1.range.lowerBound }
        var pieces: [Piece] = []
        var cursor = draft.startIndex
        for token in tokens {
            pieces.append(.text(String(draft[cursor..<token.range.lowerBound])))
            pieces.append(token.piece)
            cursor = token.range.upperBound
        }
        pieces.append(.text(String(draft[cursor...])))
        self.init(pieces: pieces)
    }

    public var draft: String {
        pieces.reduce(into: "") { $0 += $1.raw }
    }

    public var mentions: [ComposerMention] {
        var offset = 0
        var found: [ComposerMention] = []
        for piece in pieces {
            if case .bot(let bot) = piece { found.append(ComposerMention(botID: bot.botID, name: bot.name, offset: offset)) }
            offset += piece.raw.count
        }
        return found
    }

    public var references: [ComposerReference] {
        pieces.compactMap { if case .reference(let reference) = $0 { reference } else { nil } }
    }

    public var displayLength: Int {
        pieces.reduce(0) { total, piece in
            switch piece {
            case .text(let text): total + text.utf16.count
            case .reference, .bot: total + 1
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
            case .reference, .bot:
                let length = piece.raw.utf16.count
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
            case .reference, .bot:
                if display <= displayStart { return rawStart }
                rawStart += piece.raw.utf16.count
                displayStart += 1
            }
        }
        return rawStart
    }

    private static func range(of mention: ComposerMention, in draft: String) -> Range<String.Index>? {
        guard !mention.name.isEmpty, mention.offset >= 0,
              let lower = draft.index(draft.startIndex, offsetBy: mention.offset, limitedBy: draft.endIndex),
              let upper = draft.index(lower, offsetBy: mention.name.count, limitedBy: draft.endIndex),
              draft[lower..<upper] == mention.name
        else { return nil }
        return lower..<upper
    }

    private static func isFinished(_ mention: FileMention, in draft: String) -> Bool {
        guard let end = draft[mention.range.upperBound...].firstIndex(where: \.isWhitespace) else { return false }
        return end < draft.endIndex
    }
}
