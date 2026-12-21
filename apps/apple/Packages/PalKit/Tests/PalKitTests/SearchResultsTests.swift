import Foundation
import PalBotProfile
import PalRoster
import Testing

private enum Setting: String, Hashable, Sendable {
    case notifications
    case usage
}

private let bot = SearchItem.bot(BotHit(botName: "pal", displayName: "Pal"))
private let scout = SearchItem.bot(BotHit(botName: "scout", displayName: "Scout"))
private let message = SearchItem.message(MessageHit(botName: "pal", botDisplayName: "Pal", sessionID: "s1", snippet: "weekly report"))
private let group = SearchItem.groupChat(GroupHit(roomID: "room-1", name: "Weekly report review", memberNames: ["Pal", "Scout"]))
private let file = SearchItem.file(FileHit(
    botName: "pal", botDisplayName: "Pal", itemID: "f1", kind: .file, title: "weekly-report.html", subtitle: "Pal · 48 KB",
    assetRef: "asset-1"
))
private let routine = SearchItem.routine(RoutineHit(botName: "pal", botDisplayName: "Pal", jobID: "j1", name: "Weekly report", schedule: "Mondays"))
private let everything = [routine, file, group, message, scout, bot]

private func sections(
    _ items: [SearchItem] = everything, settings: [Setting] = [.notifications, .usage], scope: SearchScope = .all, query: String = "report"
) -> [SearchSection<Setting>] {
    SearchResults.sections(items: items, settings: settings, scope: scope, query: query)
}

@Suite("Search results")
struct SearchResultsTests {
    @Test func allScopeOrdersSectionsBotsMessagesGroupsFilesRoutinesSettings() {
        #expect(sections().map(\.id) == [.bots, .messages, .groupChats, .files, .routines, .settings])
    }

    @Test func rowsKeepTheirOrderInsideASection() {
        let bots = sections().first { $0.id == .bots }?.rows
        #expect(bots == [.item(scout), .item(bot)])
        #expect(sections().last?.rows == [.setting(.notifications), .setting(.usage)])
    }

    @Test(arguments: [
        (SearchScope.messages, SearchSectionID.messages),
        (.bots, .bots),
        (.groupChats, .groupChats),
        (.files, .files),
        (.routines, .routines),
    ])
    func aSingleScopeShowsOnlyItsOwnSectionAndNeverSettings(scope: SearchScope, section: SearchSectionID) {
        #expect(sections(scope: scope).map(\.id) == [section])
    }

    @Test func settingsNeedANonBlankQuery() {
        #expect(sections(query: "").map(\.id).contains(.settings) == false)
        #expect(sections(query: "  \n ").map(\.id).contains(.settings) == false)
        #expect(sections(query: " no ").map(\.id).contains(.settings))
    }

    @Test func noSettingsMatchesAddNoSection() {
        #expect(sections(settings: []).map(\.id) == [.bots, .messages, .groupChats, .files, .routines])
    }

    @Test func emptySectionsAreOmittedAndNothingYieldsNoSections() {
        #expect(sections([bot], settings: []).map(\.id) == [.bots])
        #expect(sections([], settings: []).isEmpty)
    }

    @Test func rowIdentifiersStayUniqueAcrossItemsAndSettings() {
        let ids = sections().flatMap(\.rows).map(\.id)
        #expect(Set(ids).count == ids.count)
        #expect(ids.contains("setting:usage"))
    }

    @Test func aFileIsOpenableOnlyWithAnAssetOrAWebAddress() {
        func hit(url: String? = nil, assetRef: String? = nil) -> SearchItem {
            .file(FileHit(botName: "pal", botDisplayName: "Pal", itemID: "x", kind: .file, title: "t", subtitle: "", url: url, assetRef: assetRef))
        }
        #expect(hit(assetRef: "a").isOpenable)
        #expect(hit(url: "https://example.com/a.pdf").isOpenable)
        #expect(!hit().isOpenable)
        #expect(!hit(url: "javascript:alert(1)").isOpenable)
        #expect(!hit(url: "file:///etc/passwd").isOpenable)
        #expect(bot.isOpenable && group.isOpenable && routine.isOpenable)
    }

    @Test func everyScopeNamesItsSources() {
        #expect(SearchScope.all.sources == [.bots, .messages, .groupChats, .files, .routines])
        for scope in SearchScope.allCases where scope != .all { #expect(scope.sources == [scope]) }
    }
}

@Suite("Library entry from a file hit")
struct LibraryEntryFromFileHitTests {
    private func hit(kind: FileHit.Kind, url: String? = nil, assetRef: String? = nil, at date: Date? = nil) -> FileHit {
        FileHit(
            botName: "pal", botDisplayName: "Pal", itemID: "item-1", kind: kind, title: "report.pdf", subtitle: "PDF",
            url: url, assetRef: assetRef, mime: "application/pdf", occurredAt: date
        )
    }

    @Test func kindsMapAndOtherFallsBackToFile() {
        #expect(LibraryEntry(hit(kind: .link, url: "https://a.example")).kind == .link)
        #expect(LibraryEntry(hit(kind: .media, assetRef: "a")).kind == .media)
        #expect(LibraryEntry(hit(kind: .file, assetRef: "a")).kind == .file)
        #expect(LibraryEntry(hit(kind: .other, assetRef: "a")).kind == .file)
    }

    @Test func theEntryCarriesTheHitsIdentityAndAssets() {
        let date = Date(timeIntervalSince1970: 1_700_000_000)
        let entry = LibraryEntry(hit(kind: .file, url: "https://a.example/r.pdf", assetRef: "asset-9", at: date))
        #expect(entry.id == "item-1")
        #expect(entry.title == "report.pdf")
        #expect(entry.assetRef == "asset-9")
        #expect(entry.mime == "application/pdf")
        #expect(entry.url == URL(string: "https://a.example/r.pdf"))
        #expect(entry.occurredAt == date)
        #expect(entry.isOpenable)
    }

    @Test func nonWebAddressesAreDroppedAndAMissingDateSortsOldest() {
        let entry = LibraryEntry(hit(kind: .link, url: "javascript:alert(1)"))
        #expect(entry.url == nil)
        #expect(!entry.isOpenable)
        #expect(entry.occurredAt == .distantPast)
    }
}
