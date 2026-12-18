import PalChat
import Testing

private struct Mix: RandomNumberGenerator {
    var state: UInt64

    mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
}

private func opened(_ count: Int, height: Double = 100) -> ChatListLayout {
    var layout = ChatListLayout()
    layout.setViewport(ChatListViewport(width: 400, height: 800, insetTop: 50, insetBottom: 90))
    layout.setRows((0..<count).map { "r\($0)" })
    for index in 0..<count { layout.setHeight(height, at: index) }
    return layout
}

private func screenTop(of id: String, in layout: ChatListLayout) -> Double? {
    layout.index(of: id).map { layout.top(of: $0) - layout.offset }
}

@Suite("Chat list layout")
struct ChatListLayoutTests {
    @Test func aNewChatFollowsItsNewestRow() {
        let layout = opened(50)
        #expect(layout.isFollowing)
        #expect(layout.offset == layout.maxOffset)
        #expect(layout.maxOffset == 50 * 100 + 90 - 800)
    }

    @Test func aShortChatSitsAboveTheComposer() {
        let layout = opened(2)
        #expect(layout.leadingSpace == 660 - 200)
        #expect(layout.top(of: 1) + layout.height(of: 1) - layout.offset == 800 - 90)
    }

    @Test func followingKeepsTheNewestRowOnTheComposerAsItGrows() {
        var layout = opened(50)
        layout.setRows((0..<51).map { "r\($0)" })
        layout.setHeight(430, at: 50)
        let newestBottom = layout.top(of: 50) + layout.height(of: 50) - layout.offset
        #expect(newestBottom == 800 - 90)
    }

    @Test func readingNeverMovesTheReadersRowWhateverChangesOffScreen() {
        var random = Mix(state: 7)
        for seed in 0..<200 {
            random.state = UInt64(seed)
            var layout = opened(120)
            layout.userScrolled(to: Double.random(in: 1000...9000, using: &random))
            layout.normalizeAnchor()
            guard case .reading(let anchor) = layout.mode else { continue }
            let pinned = screenTop(of: anchor.rowID, in: layout)
            var ids = layout.ids
            var older = 0
            for _ in 0..<30 {
                switch Int.random(in: 0..<5, using: &random) {
                case 0:
                    older += 1
                    ids.insert("o\(older)", at: 0)
                    layout.setRows(ids) { _ in Double.random(in: 20...600, using: &random) }
                case 1:
                    ids.append("n\(ids.count)")
                    layout.setRows(ids)
                case 2:
                    let index = Int.random(in: 0..<ids.count, using: &random)
                    if ids[index] != anchor.rowID { layout.setHeight(max(layout.height(of: index), Double.random(in: 20...900, using: &random)), at: index) }
                case 3:
                    var viewport = layout.viewport
                    viewport.insetBottom = Double.random(in: 90...420, using: &random)
                    layout.setViewport(viewport)
                default:
                    layout.normalizeAnchor()
                }
                #expect(abs((screenTop(of: anchor.rowID, in: layout) ?? .infinity) - (pinned ?? 0)) < 1e-6, "seed \(seed)")
            }
        }
    }

    @Test func theReadersRowLosingItsSeparatorOnAnOlderPageKeepsItsTextInPlace() {
        var layout = opened(100, height: 136)
        layout.userScrolled(to: 0)
        layout.normalizeAnchor()
        guard case .reading(let anchor) = layout.mode, let index = layout.index(of: anchor.rowID) else {
            Issue.record("not reading after scrolling to the top")
            return
        }
        let end = layout.top(of: index + 1) - layout.offset
        layout.setRows((0..<50).map { "o\($0)" } + layout.ids) { _ in 240 }
        layout.setHeight(100, at: index + 50)
        #expect(layout.top(of: index + 51) - layout.offset == end)
    }

    @Test func aRemovedAnchorHandsOverToTheNextRowInPlace() {
        var layout = opened(100)
        layout.userScrolled(to: 4_000)
        let next = layout.ids[41]
        let before = screenTop(of: next, in: layout)
        layout.setRows(layout.ids.filter { $0 != "r40" })
        #expect(screenTop(of: next, in: layout) == before)
    }

    @Test func scrollingToTheEndFollowsAgainAndClearsUnseen() {
        var layout = opened(100)
        layout.userScrolled(to: 2_000)
        layout.setRows(layout.ids + ["x1", "x2"])
        #expect(layout.unseen == 2)
        #expect(layout.showsJumpButton)
        layout.userScrolled(to: layout.maxOffset)
        #expect(layout.isFollowing)
        #expect(layout.unseen == 0)
        #expect(!layout.showsJumpButton)
    }

    @Test func onlyNewTranscriptRowsCountDespiteTrailingControls() {
        var layout = opened(100)
        let messages = layout.ids
        layout.setRows(messages + ["footer", "desk"], messageIDs: messages)
        layout.userScrolled(to: 2_000)
        let next = ["older"] + messages + ["reply"]
        layout.setRows(next + ["footer", "desk-new"], messageIDs: next)
        #expect(layout.unseen == 1)
        layout.setRows(next + ["footer", "desk-new", "another-desk"], messageIDs: next)
        #expect(layout.unseen == 1)
    }

    @Test func dismissingTheKeyboardClampsWithoutFollowingTheNextReply() {
        var layout = opened(100)
        let readingOffset = layout.maxOffset - 40
        layout.userScrolled(to: readingOffset)
        var viewport = layout.viewport
        viewport.insetBottom -= 60
        layout.setViewport(viewport)
        layout.normalizeAnchor()
        #expect(layout.offset == layout.maxOffset)
        #expect(!layout.isFollowing)

        layout.setRows(layout.ids + ["reply"])
        layout.setHeight(100, at: layout.ids.count - 1)
        #expect(!layout.isFollowing)
        #expect(layout.offset == readingOffset)
        #expect(layout.unseen == 1)
    }

    @Test func revealCentresTheRow() {
        var layout = opened(100)
        layout.reveal("r10")
        let index = layout.index(of: "r10") ?? 0
        let centre = layout.top(of: index) + layout.height(of: index) / 2 - layout.offset
        #expect(centre == 50 + 660 / 2)
    }

    @Test func emptyRowsDoNotShrinkTheEstimateForUnmeasuredOnes() {
        var layout = ChatListLayout()
        layout.setViewport(ChatListViewport(width: 400, height: 800))
        layout.setRows(["footer"])
        layout.setHeight(0, at: 0)
        layout.setRows((0..<5_000).map { "r\($0)" } + ["footer"])
        #expect(layout.indices(from: layout.offset, to: layout.offset + 800).count < 20)
    }

    @Test func nearTheTopAsksForOlderRows() {
        var layout = opened(100)
        #expect(!layout.wantsOlder)
        layout.userScrolled(to: 500)
        #expect(layout.wantsOlder)
    }
}
