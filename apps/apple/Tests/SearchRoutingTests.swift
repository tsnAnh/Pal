import PalRoster
import Testing

@testable import Pal

private let message = SearchItem.message(MessageHit(botName: "pal", botDisplayName: "Pal", sessionID: "s1", snippet: "report"))
private let group = SearchItem.groupChat(GroupHit(roomID: "room-1", name: "Weekly review", memberNames: ["Pal", "Scout"]))
private let routine = SearchItem.routine(RoutineHit(botName: "scout", botDisplayName: "Scout", jobID: "j1", name: "Weekly", schedule: "Mondays"))
private let fileHit = FileHit(botName: "pal", botDisplayName: "Pal", itemID: "f1", kind: .file, title: "report.pdf", subtitle: "PDF", assetRef: "a1")

@MainActor
@Suite("Search routing")
struct SearchRoutingTests {
    private func searching(_ router: AppRouter = AppRouter()) -> AppRouter {
        router.openSearch()
        return router
    }

    @Test func aMessageOrBotHitOpensItsBotChatAndClosesSearch() {
        let router = searching()
        router.open(message) { _ in Issue.record("a message is not a file") }
        #expect(router.path == [.chat(botName: "pal")])
        #expect(!router.isSearching)
    }

    @Test func aGroupChatHitOpensTheRoomNotABotChat() {
        let router = searching()
        router.open(group) { _ in Issue.record("a group is not a file") }
        #expect(router.path == [.room(roomID: "room-1")])
        #expect(!router.isSearching)
    }

    @Test func aRoutineHitLandsOnThatBotsRoutinesPageOverItsChat() {
        let router = searching()
        router.open(routine) { _ in Issue.record("a routine is not a file") }
        #expect(router.path == [.chat(botName: "scout"), .routines(botName: "scout")])
        #expect(!router.isSearching)
    }

    @Test func aRoutineHitFromTheSameBotsChatDoesNotStackAnotherChat() {
        let router = AppRouter()
        router.openChat(botName: "scout")
        router.open(routine) { _ in }
        #expect(router.path == [.chat(botName: "scout"), .routines(botName: "scout")])
    }

    @Test func aRoutineHitFromAnotherBotsRoutinesPageReplacesThePath() {
        let router = AppRouter()
        router.openChat(botName: "pal")
        router.openRoutines(botName: "pal")
        router.open(routine) { _ in }
        #expect(router.path == [.chat(botName: "scout"), .routines(botName: "scout")])
    }

    @Test func aFileHitIsHandedToTheOpenerAndKeepsSearchOpen() {
        let router = searching()
        var opened: [FileHit] = []
        router.open(.file(fileHit)) { opened.append($0) }
        #expect(opened == [fileHit])
        #expect(router.path.isEmpty)
        #expect(router.isSearching)
    }

    @Test func aSettingResultWaitsForSearchToCloseBeforeSettingsOpens() {
        let router = searching()
        router.presentSettingsFromSearch(.notifications)
        #expect(!router.isSearching)
        #expect(router.settingsDestination == nil)
        #expect(router.settingsAfterSearch == .notifications)

        router.searchDidClose()
        #expect(router.settingsDestination == .notifications)
        #expect(router.settingsAfterSearch == nil)
    }

    @Test func closingSearchWithNothingPendingOpensNoSettings() {
        let router = searching()
        router.closeSearch()
        router.searchDidClose()
        #expect(router.settingsDestination == nil)
        #expect(router.sheet == nil)
    }

    @Test func aPendingSettingOpensOnlyOnce() {
        let router = searching()
        router.presentSettingsFromSearch(.usage)
        router.searchDidClose()
        router.presentSettings(destination: nil)
        router.searchDidClose()
        #expect(router.settingsDestination == nil)
    }
}
