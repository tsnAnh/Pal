@testable import PalChat
import PalProtocol
import Testing

@Suite("Slash picker")
struct SlashCatalogTests {
    private let catalog: JSONValue = [
        "categories": [
            ["name": "Session", "pairs": [["/new", "Start a new session"], ["/model", "Switch the model"]]],
            ["name": "TUI", "pairs": [["/redraw", "Force a full UI repaint"]]],
        ],
        "pairs": [
            ["/new", "Start a new session"], ["/model", "Switch the model"], ["/redraw", "Force a full UI repaint"],
            ["/work", "Fix the leak"], ["/summarize", "Summarize a page"], ["/bundled-idle", "Never run"],
        ],
        "skills": [
            "/work": ["origin": "user"],
            "/summarize": ["origin": "bundled"],
            "/bundled-idle": ["origin": "bundled"],
        ],
    ]

    private var items: [SlashItem] { SlashCatalog.parse(catalog) }

    private func query(_ draft: String, cursor offset: Int? = nil) -> String? {
        let cursor = offset.map { draft.index(draft.startIndex, offsetBy: $0) }
        return SlashCatalog.trigger(in: draft, cursor: cursor)?.query
    }

    @Test("a slash opens the picker at the start, after whitespace or mid-text; a space or a path closes it")
    func trigger() {
        #expect(query("/") == "")
        #expect(query("/mo") == "mo")
        #expect(query("hi /mo") == "mo")
        #expect(query("hi /") == "")
        #expect(query(" /mo") == "mo")
        #expect(query("line one\n/mo") == "mo")
        #expect(query("/model gpt") == nil)
        #expect(query("/usr/local") == nil)
        #expect(query("") == nil)
        #expect(query("no slash") == nil)
    }

    @Test("a slash right after a non-space character never opens it: a/b, URLs, paths")
    func notAfterText() {
        #expect(query("a/b") == nil)
        #expect(query("a/") == nil)
        #expect(query("see https://example.com/x") == nil)
        #expect(query("http://") == nil)
        #expect(query("src/main.swift") == nil)
        #expect(query("(/mo") == nil)
        #expect(query("//") == nil)
    }

    @Test("the query is the text between the slash and the cursor, wherever the cursor is")
    func cursorBound() {
        #expect(query("run /pl now", cursor: 5) == "")
        #expect(query("run /pl now", cursor: 7) == "pl")
        #expect(query("run /pl now", cursor: 8) == nil)
        #expect(query("run /plan now", cursor: 8) == "pla")
        #expect(query("run /plan now", cursor: 9) == "plan")
        #expect(query("run /plan now", cursor: 10) == nil)
        #expect(query("run /plan now", cursor: 3) == nil)
        #expect(query("/plan tail", cursor: 5) == "plan")
        #expect(query("/plan tail", cursor: 0) == nil)
    }

    @Test("only flat-list skills survive: categorised and TUI registry commands never reappear")
    func parsing() {
        #expect(items.map(\.command) == ["/bundled-idle", "/summarize", "/work"])
    }

    @Test("skills keep their bundled-origin tag")
    func metadata() {
        #expect(items.map(\.source) == [.builtIn, .builtIn, nil])
    }

    @Test("a bare slash lists every skill by name, a never-run bundled skill included")
    func browse() {
        #expect(SlashCatalog.filter(items, query: "").map(\.command) == ["/bundled-idle", "/summarize", "/work"])
    }

    @Test("typing filters skills by name then description and never returns a registry command")
    func filtering() {
        #expect(SlashCatalog.filter(items, query: "mo").isEmpty)
        #expect(SlashCatalog.filter(items, query: "/MODEL").isEmpty)
        #expect(SlashCatalog.filter(items, query: "redraw").isEmpty)
        #expect(SlashCatalog.filter(items, query: "new").isEmpty)
        #expect(SlashCatalog.filter(items, query: "leak").map(\.command) == ["/work"])
        #expect(SlashCatalog.filter(items, query: "idle").map(\.command) == ["/bundled-idle"])
        #expect(SlashCatalog.filter(items, query: "zzz").isEmpty)
        #expect(SlashCatalog.score(SlashItem(command: "/work", description: "x"), "work") == 0)
        #expect(SlashCatalog.score(SlashItem(command: "/work", description: "x"), "wor") == 1)
        #expect(SlashCatalog.score(SlashItem(command: "/work", description: "x"), "ork") == 2)
        #expect(SlashCatalog.score(SlashItem(command: "/a", description: "summary"), "sum") == 4)
    }

    @Test("a registry command repeated with different case in the flat list stays excluded")
    func caseInsensitiveDuplicate() {
        let result: JSONValue = [
            "categories": [["name": "TUI", "pairs": [["/Redraw", "Repaint"]]]],
            "pairs": [["/redraw", "Repaint"], ["/Work", "Fix the leak"]],
        ]
        #expect(SlashCatalog.parse(result).map(\.command) == ["/Work"])
    }

    @Test("picking a skill replaces only the typed /query with its /skill: form and a space")
    func insertion() throws {
        let work = try #require(SlashCatalog.filter(items, query: "wo").first)
        #expect(SlashCatalog.insertion(for: work) == "/skill:work ")
        #expect(SlashCatalog.trigger(in: SlashCatalog.insertion(for: work)) == nil)

        func pick(_ draft: String, cursor: Int) throws -> SlashEdit {
            let at = draft.index(draft.startIndex, offsetBy: cursor)
            let trigger = try #require(SlashCatalog.trigger(in: draft, cursor: at))
            return SlashCatalog.pick(work, over: trigger, in: draft)
        }

        #expect(try pick("/wo", cursor: 3) == SlashEdit(draft: "/skill:work ", cursor: 12))
        #expect(try pick("fix this /wo", cursor: 12) == SlashEdit(draft: "fix this /skill:work ", cursor: 21))
        #expect(try pick("/wo then ship", cursor: 3) == SlashEdit(draft: "/skill:work then ship", cursor: 12))
        #expect(try pick("before /wo after", cursor: 10) == SlashEdit(draft: "before /skill:work after", cursor: 19))
        #expect(try pick("a /wo\nb", cursor: 5) == SlashEdit(draft: "a /skill:work \nb", cursor: 14))
        #expect(try pick("/", cursor: 1) == SlashEdit(draft: "/skill:work ", cursor: 12))
        let after = try pick("before /wo after", cursor: 10)
        let cursor = after.draft.index(after.draft.startIndex, offsetBy: after.cursor)
        #expect(SlashCatalog.trigger(in: after.draft, cursor: cursor) == nil)
    }

    @Test("Tab completes the typed /query in place and keeps the rest of the draft")
    func completionInPlace() throws {
        let work = try #require(items.first { $0.command == "/work" })
        let draft = "a /wo b"
        let trigger = try #require(SlashCatalog.trigger(in: draft, cursor: draft.index(draft.startIndex, offsetBy: 5)))
        #expect(SlashCatalog.complete(work, over: trigger, in: draft) == SlashEdit(draft: "a /skill:work b", cursor: 13))
    }
}
