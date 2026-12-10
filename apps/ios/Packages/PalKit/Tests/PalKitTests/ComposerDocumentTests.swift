@testable import PalChat
import Testing

@Suite("Composer document")
struct ComposerDocumentTests {
    @Test("the draft survives the round trip byte for byte", arguments: [
        "", "plain text", "read @file:src/main.swift next", "@file:`docs/My Notes.md` and @folder:src/Views/ ok",
        "ask @file:a.csv, then @file:b.png) now", "ends with @file:a.csv", "emoji 😀 @file:x.txt 😀 tail", "line\n@file:a.txt\nline",
    ])
    func roundTrip(draft: String) {
        #expect(ComposerDocument(draft: draft).draft == draft)
    }

    @Test("only a reference followed by whitespace becomes an attachment")
    func finishedOnly() {
        #expect(ComposerDocument(draft: "see @file:a/b.txt ").references.map(\.path) == ["a/b.txt"])
        #expect(ComposerDocument(draft: "see @file:a/b.txt").references.isEmpty)
        #expect(ComposerDocument(draft: "see @file:a/b.").references.isEmpty)
        #expect(ComposerDocument(draft: "see @file:a/b.txt, ok").references.map(\.path) == ["a/b.txt"])
    }

    @Test("a reference shows as one display character and keeps its raw text")
    func oneCharacter() {
        let document = ComposerDocument(draft: "x @file:`a b/c.txt` y")
        #expect(document.displayLength == "x  y".utf16.count + 1)
        #expect(document.references.first?.raw == "@file:`a b/c.txt`")
        #expect(document.references.first?.name == "c.txt")
    }

    @Test("offsets map between the raw draft and the display text")
    func offsets() {
        let draft = "ab @file:x/c.txt cd"
        let document = ComposerDocument(draft: draft)
        let rawAfterReference = ("ab @file:x/c.txt" as String).utf16.count
        #expect(document.displayOffset(forRaw: 3) == 3)
        #expect(document.displayOffset(forRaw: rawAfterReference) == 4)
        #expect(document.displayOffset(forRaw: draft.utf16.count) == document.displayLength)
        #expect(document.rawOffset(forDisplay: 3) == 3)
        #expect(document.rawOffset(forDisplay: 4) == rawAfterReference)
        #expect(document.rawOffset(forDisplay: document.displayLength) == draft.utf16.count)
        for display in 0...document.displayLength {
            #expect(document.displayOffset(forRaw: document.rawOffset(forDisplay: display)) == display)
        }
    }

    @Test("removing a reference piece removes its whole raw text")
    func removal() {
        let document = ComposerDocument(draft: "a @file:x.txt b")
        let kept = document.pieces.filter { if case .reference = $0 { false } else { true } }
        #expect(ComposerDocument(pieces: kept).draft == "a  b")
    }

    @Test("a tagged bot is one display character and the draft keeps its name")
    func botMention() {
        let mention = ComposerMention(botID: "atlas-bot", name: "Atlas", offset: 3)
        let document = ComposerDocument(draft: "so Atlas hi", mentions: [mention])
        #expect(document.pieces.contains(.bot(ComposerBotMention(botID: "atlas-bot", name: "Atlas"))))
        #expect(document.draft == "so Atlas hi")
        #expect(document.mentions == [mention])
        #expect(document.displayLength == "so  hi".utf16.count + 1)
        #expect(document.displayOffset(forRaw: 8) == 4)
        #expect(document.rawOffset(forDisplay: 4) == 8)
    }

    @Test("a record whose text no longer matches the draft renders as plain text")
    func staleRecord() {
        let stale = ComposerMention(botID: "atlas-bot", name: "Atlas", offset: 0)
        #expect(ComposerDocument(draft: "Atlus hi", mentions: [stale]).mentions.isEmpty)
        #expect(ComposerDocument(draft: "At", mentions: [stale]).mentions.isEmpty)
    }

    @Test("bot and file mentions sit in one line")
    func botAndFile() {
        let mention = ComposerMention(botID: "atlas-bot", name: "Atlas", offset: 0)
        let document = ComposerDocument(draft: "Atlas read @file:a/b.txt now", mentions: [mention])
        #expect(document.mentions == [mention])
        #expect(document.references.map(\.path) == ["a/b.txt"])
        #expect(document.draft == "Atlas read @file:a/b.txt now")
    }
}
