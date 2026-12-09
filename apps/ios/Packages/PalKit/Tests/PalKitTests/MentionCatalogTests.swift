@testable import PalChat
import Testing

@Suite("Mention catalog")
struct MentionCatalogTests {
    private let ana = MentionCandidate(id: "ana-bot", displayName: "Ana", handle: "zeta-handle")
    private let bob = MentionCandidate(id: "bob-bot", displayName: "Bob Builder", handle: "builder")
    private let cat = MentionCandidate(id: "cat-bot", displayName: "Café", handle: "anagram")

    private func trigger(_ draft: String, mentions: [ComposerMention] = []) -> String? {
        MentionCatalog.trigger(in: draft, mentions: mentions)?.query
    }

    @Test("opens at the start, mid-text, after whitespace or newline and right after a mention")
    func opens() {
        #expect(trigger("@") == "")
        #expect(trigger("@an") == "an")
        #expect(trigger("hi @an") == "an")
        #expect(trigger("hi\n@an") == "an")
        let mention = ComposerMention(botID: "ana-bot", name: "Ana", offset: 0)
        #expect(trigger("Ana@b", mentions: [mention]) == "b")
        let draft = "hello @an world"
        let cursor = draft.index(draft.startIndex, offsetBy: 9)
        let found = MentionCatalog.trigger(in: draft, cursor: cursor)
        #expect(found?.query == "an")
        #expect(draft[found!.range] == "@an")
    }

    @Test("stays closed after a character, with whitespace, or for file references")
    func closed() {
        #expect(trigger("a@b") == nil)
        #expect(trigger("ana@x.com") == nil)
        #expect(trigger("@an x") == nil)
        #expect(trigger("@file:foo") == nil)
        #expect(trigger("@src/foo") == nil)
        #expect(trigger("hi") == nil)
        #expect(trigger("@a@b") == nil)
    }

    @Test("filters by display name or handle, folding case and diacritics, ranked name before handle")
    func filtering() {
        let all = [ana, bob, cat]
        #expect(MentionCatalog.candidates(all, excluding: [], query: "").map(\.id) == ["ana-bot", "bob-bot", "cat-bot"])
        #expect(MentionCatalog.candidates(all, excluding: [], query: "cafe").map(\.id) == ["cat-bot"])
        #expect(MentionCatalog.candidates(all, excluding: [], query: "BUILD").map(\.id) == ["bob-bot"])
        #expect(MentionCatalog.candidates(all, excluding: [], query: "zeta").map(\.id) == ["ana-bot"])
        #expect(MentionCatalog.candidates(all, excluding: [], query: "ana").map(\.id) == ["ana-bot", "cat-bot"])
        #expect(MentionCatalog.candidates(all, excluding: [], query: "uil").map(\.id) == ["bob-bot"])
        #expect(MentionCatalog.candidates(all, excluding: ["ana-bot"], query: "ana").map(\.id) == ["cat-bot"])
    }

    @Test("ranks prefix, then word start, then substring, then handle, keeping input order within a rank")
    func ranking() {
        let sub = MentionCandidate(id: "1", displayName: "Xana", handle: "h1")
        let word = MentionCandidate(id: "2", displayName: "Big Ana", handle: "h2")
        let prefix = MentionCandidate(id: "3", displayName: "Anabel", handle: "h3")
        let handle = MentionCandidate(id: "4", displayName: "Zed", handle: "ana-z")
        let other = MentionCandidate(id: "5", displayName: "Anaconda", handle: "h5")
        let ids = MentionCatalog.candidates([sub, word, prefix, handle, other], excluding: [], query: "ana").map(\.id)
        #expect(ids == ["3", "5", "2", "1", "4"])
    }

    @Test("picking keeps the surrounding text and never writes the handle")
    func pick() throws {
        let draft = "hi @an there"
        let cursor = draft.index(draft.startIndex, offsetBy: 6)
        let found = try #require(MentionCatalog.trigger(in: draft, cursor: cursor))
        let edit = MentionCatalog.pick(ana, over: found, in: draft, mentions: [])
        #expect(edit.draft == "hi Ana there")
        #expect(edit.cursor == 7)
        #expect(edit.mentions == [ComposerMention(botID: "ana-bot", name: "Ana", offset: 3)])
        #expect(!edit.draft.contains(ana.handle))
    }

    @Test("picking at the end appends one space and two mentions coexist")
    func twoMentions() throws {
        var draft = "@an"
        var mentions: [ComposerMention] = []
        var edit = MentionCatalog.pick(ana, over: try #require(MentionCatalog.trigger(in: draft)), in: draft, mentions: mentions)
        #expect(edit.draft == "Ana ")
        #expect(edit.cursor == 4)
        draft = edit.draft + "@bo"
        mentions = edit.mentions
        edit = MentionCatalog.pick(bob, over: try #require(MentionCatalog.trigger(in: draft, mentions: mentions)), in: draft, mentions: mentions)
        #expect(edit.draft == "Ana Bob Builder ")
        #expect(edit.mentions.map(\.offset) == [0, 4])
        #expect(MentionCatalog.ids(in: edit.draft, mentions: edit.mentions) == ["ana-bot", "bob-bot"])
    }

    @Test("a following space is reused and later mentions shift")
    func reuseSpace() throws {
        let draft = "@a  Bob Builder"
        let cursor = draft.index(draft.startIndex, offsetBy: 2)
        let found = try #require(MentionCatalog.trigger(in: draft, cursor: cursor))
        let edit = MentionCatalog.pick(ana, over: found, in: draft, mentions: [ComposerMention(botID: "bob-bot", name: "Bob Builder", offset: 4)])
        #expect(edit.draft == "Ana  Bob Builder")
        #expect(edit.cursor == 4)
        #expect(edit.mentions.map(\.offset) == [0, 5])
    }

    private func mention(_ id: String, _ name: String, _ offset: Int) -> ComposerMention {
        ComposerMention(botID: id, name: name, offset: offset)
    }

    @Test("backspace on the last character removes the whole mention")
    func backspaceLast() {
        let mentions = [mention("ana-bot", "Ana", 3)]
        let edit = MentionCatalog.reconcile(old: "hi Ana yo", new: "hi An yo", mentions: mentions)
        #expect(edit.draft == "hi  yo")
        #expect(edit.cursor == 3)
        #expect(edit.mentions.isEmpty)
    }

    @Test("backspace on the space after a mention removes the whole mention")
    func backspaceTrailingSpace() {
        let mentions = [mention("ana-bot", "Ana", 3)]
        let edit = MentionCatalog.reconcile(old: "hi Ana yo", new: "hi Anayo", mentions: mentions)
        #expect(edit.draft == "hi yo")
        #expect(edit.cursor == 3)
        #expect(edit.mentions.isEmpty)
    }

    @Test("typing over the space after a mention keeps the mention")
    func replaceTrailingSpace() {
        let mentions = [mention("ana-bot", "Ana", 3)]
        let edit = MentionCatalog.reconcile(old: "hi Ana yo", new: "hi Anaxyo", mentions: mentions)
        #expect(edit.draft == "hi Anaxyo")
        #expect(edit.mentions == mentions)
    }

    @Test("deleting a middle character removes the whole mention")
    func deleteMiddle() {
        let mentions = [mention("bob-bot", "Bob Builder", 0)]
        let edit = MentionCatalog.reconcile(old: "Bob Builder x", new: "Bob Buider x", mentions: mentions)
        #expect(edit.draft == " x")
        #expect(edit.cursor == 0)
        #expect(edit.mentions.isEmpty)
    }

    @Test("typing inside a mention dissolves the record and keeps the text")
    func typeInside() {
        let mentions = [mention("ana-bot", "Ana", 0)]
        let edit = MentionCatalog.reconcile(old: "Ana x", new: "Anza x", mentions: mentions)
        #expect(edit.draft == "Anza x")
        #expect(edit.mentions.isEmpty)
        #expect(MentionCatalog.ids(in: edit.draft, mentions: mentions).isEmpty)
    }

    @Test("typing at either boundary keeps the record and shifts correctly")
    func boundaries() {
        let mentions = [mention("ana-bot", "Ana", 0)]
        let tail = MentionCatalog.reconcile(old: "Ana", new: "Ana ok", mentions: mentions)
        #expect(tail.mentions == mentions)
        #expect(tail.cursor == 6)
        let head = MentionCatalog.reconcile(old: "Ana", new: ">> Ana", mentions: mentions)
        #expect(head.mentions == [mention("ana-bot", "Ana", 3)])
    }

    @Test("offsets shift after earlier edits and survive emoji and adjacent mentions")
    func shifting() {
        let mentions = [mention("ana-bot", "Ana", 3), mention("bob-bot", "Bob", 6)]
        let grown = MentionCatalog.reconcile(old: "👍🏽x AnaBob", new: "👍🏽xyz AnaBob", mentions: mentions)
        #expect(grown.mentions.map(\.offset) == [5, 8])
        #expect(MentionCatalog.ids(in: grown.draft, mentions: grown.mentions) == ["ana-bot", "bob-bot"])
        let shrunk = MentionCatalog.reconcile(old: "👍🏽x AnaBob", new: "x AnaBob", mentions: mentions)
        #expect(shrunk.mentions.map(\.offset) == [2, 5])
        let removed = MentionCatalog.reconcile(old: "👍🏽x AnaBob", new: "👍🏽x Ana", mentions: mentions)
        #expect(removed.draft == "👍🏽x Ana")
        #expect(removed.mentions.map(\.botID) == ["ana-bot"])
    }

    @Test("deleting across two mentions removes both and the ids follow")
    func acrossMentions() {
        let mentions = [mention("ana-bot", "Ana", 0), mention("bob-bot", "Bob", 4)]
        let edit = MentionCatalog.reconcile(old: "Ana Bob z", new: "Aob z", mentions: mentions)
        #expect(edit.draft == " z")
        #expect(edit.mentions.isEmpty)
    }

    @Test("ids come back ordered, de-duplicated and only while the name still matches")
    func ids() {
        let mentions = [
            mention("bob-bot", "Bob", 4), mention("ana-bot", "Ana", 0),
            mention("ana-bot", "Ana", 8), mention("cat-bot", "Cat", 20),
        ]
        #expect(MentionCatalog.ids(in: "Ana Bob Ana", mentions: mentions) == ["ana-bot", "bob-bot"])
        #expect(MentionCatalog.ids(in: "Anx Bob Ana", mentions: mentions) == ["bob-bot", "ana-bot"])
    }
}
