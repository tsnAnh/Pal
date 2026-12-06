@testable import PalChat
import PalProtocol
import Testing

private func skill(_ command: String, _ description: String = "", usage: Int = 0, bundled: Bool = false) -> SlashItem {
    SlashItem(command: command, description: description, usage: usage, isBundled: bundled)
}

@Suite("Slash menu skills")
struct SlashMenuSkillTests {
    private let catalog: JSONValue = [
        "categories": [
            ["name": "Session", "pairs": [["/new", "Start a new session"], ["/model", "Switch the model"]]],
            ["name": "User commands", "pairs": [["/deploy", "Ship it"]]],
            ["name": "Plugin commands", "pairs": [["/kanban", "Open the board"]]],
        ],
        "pairs": [
            ["/new", "Start a new session"], ["/model", "Switch the model"], ["/deploy", "Ship it"], ["/kanban", "Open the board"],
            ["/plan", "Break a task into steps"], ["/github:pr-review", "Review a pull request"],
            ["/github:issue-triage", "Sort new issues"], ["/google_meet:join", "Join a call"],
        ],
        "skills": [
            "/plan": ["usage": 41, "origin": "bundled"],
            "/github:pr-review": ["usage": 27, "origin": "hub"],
            "/github:issue-triage": ["usage": 12, "origin": "hub"],
            "/google_meet:join": ["usage": 9, "origin": "hub"],
        ],
    ]

    private var items: [SlashItem] { SlashCatalog.parse(catalog) }

    @Test("no registry, user or plugin command is ever listed, whatever is typed")
    func neverACommand() {
        let commands: Set<String> = ["/new", "/model", "/deploy", "/kanban"]
        let everyQuery = ["", "/", "skill:", "skill:model", "new", "deploy", "kanban", "board", "ship", "session", "a", "e"]
        #expect(items.count == 4)
        for query in everyQuery {
            let shown = Set(SlashCatalog.filter(items, query: query).map(\.command))
            #expect(shown.isDisjoint(with: commands), "query \"\(query)\" listed a command")
        }
    }

    @Test("a plugin skill is listed and inserted as /skill:<plugin>:<name>")
    func pluginForm() throws {
        let review = try #require(items.first { $0.command == "/github:pr-review" })
        let plan = try #require(items.first { $0.command == "/plan" })
        #expect(review.label == "/skill:github:pr-review")
        #expect(review.plugin == "github")
        #expect(review.source == .plugin)
        #expect(plan.label == "/skill:plan")
        #expect(plan.plugin == nil)
        #expect(plan.source == .builtIn)
        #expect(SlashCatalog.insertion(for: review) == "/skill:github:pr-review ")
        #expect(SlashCatalog.insertion(for: plan) == "/skill:plan ")
        #expect(SlashCatalog.query(in: SlashCatalog.insertion(for: review)) == nil)
    }

    @Test("a hub or local skill carries no source tag")
    func untaggedSkill() {
        #expect(skill("/mine", bundled: false).source == nil)
    }

    @Test("the skill: prefix, whole or partial, is not part of a name")
    func prefixIsNotAName() {
        #expect(SlashCatalog.filter(items, query: "skill:").map(\.command) == ["/plan", "/github:pr-review", "/github:issue-triage", "/google_meet:join"])
        #expect(SlashCatalog.filter(items, query: "ski").map(\.command) == SlashCatalog.filter(items, query: "").map(\.command))
        #expect(SlashCatalog.filter(items, query: "skill:plan").map(\.command) == ["/plan"])
        #expect(SlashCatalog.filter(items, query: "SKILL:PLAN").map(\.command) == ["/plan"])
    }

    @Test("a plugin prefix narrows the list to that plugin")
    func pluginNarrowing() {
        #expect(SlashCatalog.filter(items, query: "skill:github:").map(\.command) == ["/github:pr-review", "/github:issue-triage"])
        #expect(SlashCatalog.filter(items, query: "skill:github:iss").map(\.command) == ["/github:issue-triage"])
        #expect(SlashCatalog.filter(items, query: "skill:zzz").isEmpty)
    }

    @Test("Tab completes one more part of the name")
    func tabCompletion() throws {
        let review = try #require(items.first { $0.command == "/github:pr-review" })
        let plan = try #require(items.first { $0.command == "/plan" })
        #expect(SlashCatalog.completion(for: review, query: "") == "/skill:github:")
        #expect(SlashCatalog.completion(for: review, query: "skill:gi") == "/skill:github:")
        #expect(SlashCatalog.completion(for: review, query: "skill:github:") == "/skill:github:pr-review")
        #expect(SlashCatalog.completion(for: review, query: "skill:github:pr") == "/skill:github:pr-review")
        #expect(SlashCatalog.completion(for: plan, query: "") == "/skill:plan")
        #expect(SlashCatalog.query(in: "/skill:github:") == "skill:github:")
    }
}

@Suite("Slash menu selection")
struct SlashSelectionTests {
    private let list = [skill("/a"), skill("/b"), skill("/c")]

    @Test("nothing picked highlights the first row")
    func firstByDefault() {
        #expect(SlashSelection().item(in: list)?.command == "/a")
        #expect(SlashSelection().item(in: []) == nil)
    }

    @Test("up and down move one row and stop at the ends")
    func stopsAtEnds() {
        var selection = SlashSelection()
        selection.move(-1, in: list)
        #expect(selection.item(in: list)?.command == "/a")
        selection.move(1, in: list)
        selection.move(1, in: list)
        selection.move(1, in: list)
        #expect(selection.item(in: list)?.command == "/c")
        selection.move(-1, in: list)
        #expect(selection.item(in: list)?.command == "/b")
    }

    @Test("a refresh keeps the highlight on the same skill however the list moves")
    func followsTheSkill() {
        var selection = SlashSelection()
        selection.move(1, in: list)
        let refreshed = [skill("/new"), skill("/a"), skill("/b"), skill("/c")]
        #expect(selection.item(in: refreshed)?.command == "/b")
        #expect(selection.item(in: [skill("/c"), skill("/a")])?.command == "/c")
    }

    @Test("a highlighted skill that disappears falls back to the first row")
    func removedSkill() {
        var selection = SlashSelection()
        selection.move(2, in: list)
        #expect(selection.item(in: [skill("/a"), skill("/b")])?.command == "/a")
    }

    @Test("typing resets the highlight")
    func reset() {
        var selection = SlashSelection()
        selection.move(2, in: list)
        selection.reset()
        #expect(selection.item(in: list)?.command == "/a")
    }
}

@MainActor
@Suite("Slash skill cache")
struct SlashSkillCacheTests {
    private actor Gate {
        private var open = false
        private var waiters: [CheckedContinuation<Void, Never>] = []
        private(set) var calls = 0

        func enter() async {
            calls += 1
            if open { return }
            await withCheckedContinuation { waiters.append($0) }
        }

        func release() {
            open = true
            waiters.forEach { $0.resume() }
            waiters = []
        }
    }

    private struct Offline: Error {}

    @Test("a bot with a cached list reads it synchronously, with no fetch running")
    func rendersFromCache() async {
        let cache = SlashSkillCache()
        await cache.refresh(bot: "juno") { [skill("/plan")] }
        #expect(cache.items(for: "juno").map(\.command) == ["/plan"])
        #expect(cache.items(for: "other").isEmpty)
    }

    @Test("the cached list stays readable while a refresh is still in flight")
    func readableDuringRefresh() async {
        let cache = SlashSkillCache()
        await cache.refresh(bot: "juno") { [skill("/plan")] }
        let gate = Gate()
        let refreshing = Task { await cache.refresh(bot: "juno") { await gate.enter(); return [skill("/plan"), skill("/spike")] } }
        while await gate.calls == 0 { await Task.yield() }
        #expect(cache.items(for: "juno").map(\.command) == ["/plan"])
        await gate.release()
        #expect(await refreshing.value)
        #expect(cache.items(for: "juno").map(\.command) == ["/plan", "/spike"])
    }

    @Test("a failed refresh keeps the cached list")
    func failureKeepsCache() async {
        let cache = SlashSkillCache()
        await cache.refresh(bot: "juno") { [skill("/plan")] }
        let changed = await cache.refresh(bot: "juno") { throw Offline() }
        #expect(!changed)
        #expect(cache.items(for: "juno").map(\.command) == ["/plan"])
    }

    @Test("an unchanged list reports no change")
    func unchanged() async {
        let cache = SlashSkillCache()
        #expect(await cache.refresh(bot: "juno") { [skill("/plan")] })
        #expect(await !cache.refresh(bot: "juno") { [skill("/plan")] })
    }

    @Test("refreshes made while one is in flight join it: one fetch per bot")
    func joinsInFlight() async {
        let cache = SlashSkillCache()
        let gate = Gate()
        let first = Task { await cache.refresh(bot: "juno") { await gate.enter(); return [skill("/plan")] } }
        while await gate.calls == 0 { await Task.yield() }
        let second = Task { await cache.refresh(bot: "juno") { await gate.enter(); return [skill("/other")] } }
        await Task.yield()
        await gate.release()
        _ = await (first.value, second.value)
        #expect(await gate.calls == 1)
        #expect(cache.items(for: "juno").map(\.command) == ["/plan"])
    }

    @Test("each bot keeps its own list")
    func perBot() async {
        let cache = SlashSkillCache()
        await cache.refresh(bot: "juno") { [skill("/plan")] }
        await cache.refresh(bot: "ada") { [skill("/spike")] }
        #expect(cache.items(for: "juno").map(\.command) == ["/plan"])
        #expect(cache.items(for: "ada").map(\.command) == ["/spike"])
    }
}
