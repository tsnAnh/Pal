import Foundation
import PalConnect
import Testing

@Suite("Connect Apps layout")
struct ConnectAppsLayoutTests {
    func row(_ id: String, _ category: String, _ state: ConnectRowState = .connect) -> ConnectListRow {
        let app = ConnectApp(
            id: id, name: id.capitalized, summary: "", category: category, source: .mcp(name: id, requires: []), state: .disconnected
        )
        return ConnectListRow(app: app, state: state)
    }

    func rows(_ category: String, _ count: Int, state: ConnectRowState = .connect) -> [ConnectListRow] {
        (0..<count).map { row("\(category)-\($0)", category, state) }
    }

    let device = (title: "This Mac", count: 12)
    let categories = ["Developer tools", "Design and web", "Finance", "Communication", "Other"]

    func sections(
        _ all: [ConnectListRow], chip: ConnectChip = .all, searching: Bool = false, device: (title: String, count: Int)? = nil
    ) -> [ConnectSection] {
        ConnectAppsLayout.sections(rows: all, categories: categories, chip: chip, isSearching: searching, device: device ?? self.device)
    }

    @Test func theDeskHoldsConnectedAndSignInExpiredAppsAndTheShelvesHoldTheRest() {
        let attention = row("linear", "Work management", .needsAttention(reason: "Sign-in expired"))
        let all = rows("Developer tools", 2) + rows("Finance", 1) + [row("slack", "Communication", .connected), attention]
        #expect(ConnectAppsLayout.desk(rows: all).map(\.id) == ["slack", "linear"])
        let shelves = sections(all)
        #expect(shelves.map(\.title) == ["Developer tools", "Finance"])
        #expect(!shelves.flatMap(\.rows).contains { $0.id == "slack" || $0.id == "linear" })
    }

    @Test func thereIsNoFeaturedShelfAndTheShelvesFollowTheCategoryOrder() {
        let all = rows("Finance", 1) + rows("Developer tools", 1) + rows("Zebra", 1) + rows("Alpha", 1)
        #expect(sections(all).map(\.title) == ["Developer tools", "Finance", "Alpha", "Zebra"])
        #expect(!sections(all).map(\.title).contains("Featured"))
    }

    @Test func aLongSectionShowsSixRowsThenViewAllExpandsInPlaceAndAShelfCapsAtSixCards() throws {
        let section = try #require(sections(rows("Developer tools", 9)).first)
        #expect(section.hasViewAll)
        #expect(section.total == 9)
        #expect(section.visibleCount(expanded: false) == 6)
        #expect(section.visibleCount(expanded: true) == 9)
        #expect(section.shelfRows.count == 6)
        let short = ConnectSection(kind: .category("Finance"), title: "Finance", rows: rows("Finance", 6))
        #expect(!short.hasViewAll)
        #expect(short.visibleCount(expanded: false) == 6)
    }

    @Test func theDeviceChipShowsOnlyTheDeviceSectionAndACategoryChipOnlyThatCategoryWithoutTheDesk() {
        let all = rows("Developer tools", 2) + rows("Finance", 2) + [row("slack", "Finance", .connected)]
        let mac = sections(all, chip: .thisDevice)
        #expect(mac.map(\.kind) == [.thisDevice])
        #expect(mac.first?.total == 12)
        let finance = sections(all, chip: .category("Finance"))
        #expect(finance.map(\.title) == ["Finance"])
        #expect(finance.first?.rows.count == 2)
        #expect(sections(all, chip: .thisDevice, device: (title: "This iPhone", count: 0)).isEmpty)
    }

    @Test func searchingGivesOneResultsSectionThatKeepsConnectedAppsAndNothingWhenNothingMatches() throws {
        let all = rows("Developer tools", 2) + [row("github", "Developer tools", .connected), row("linear", "Work management", .needsAttention(reason: "x"))]
        let found = try #require(sections(all, chip: .thisDevice, searching: true).first)
        #expect(found.kind == .results)
        #expect(found.title == "Results")
        #expect(found.rows.map(\.id) == ["Developer tools-0", "Developer tools-1", "github", "linear"])
        #expect(sections([], searching: true).isEmpty)
        #expect(sections([row("slack", "Communication", .connected)], searching: true).first?.rows.map(\.id) == ["slack"])
    }

    @Test func chipsAreTheThreeBiggestCategoriesAndTheRestGoUnderMore() {
        let all = rows("Finance", 5) + rows("Developer tools", 4) + rows("Communication", 4) + rows("Design and web", 2) + rows("Other", 1)
        let bar = ConnectChipBar(rows: all, categories: categories)
        #expect(bar.leading == ["Finance", "Developer tools", "Communication"])
        #expect(bar.more == ["Design and web", "Other"])
        #expect(bar.moreIsSelected(.category("Other")))
        #expect(!bar.moreIsSelected(.category("Finance")))
        #expect(!bar.moreIsSelected(.all))
    }

    @Test func aCategoryWhoseAppsAreAllOnTheDeskMakesNoChip() {
        let all = rows("Finance", 2, state: .connected) + rows("Developer tools", 1) + [row("linear", "Hidden", .needsAttention(reason: "x"))]
        let bar = ConnectChipBar(rows: all, categories: categories)
        #expect(bar.leading == ["Developer tools"])
        #expect(bar.more.isEmpty)
        #expect(bar.offers(.all) && bar.offers(.thisDevice) && bar.offers(.category("Developer tools")))
        #expect(!bar.offers(.category("Finance")))
    }

    @Test func aSectionTitleSelectsTheChipItBelongsToAndResultsSelectNone() {
        #expect(ConnectSection.Kind.results.chip == nil)
        #expect(ConnectSection.Kind.thisDevice.chip == .thisDevice)
        #expect(ConnectSection.Kind.category("Finance").chip == .category("Finance"))
        #expect(ConnectSection(kind: .thisDevice, title: "This Mac").id == "this-device")
    }

    @Test func theCountLineIsTheConnectorCountBecauseNoSkillIsTiedToAnApp() {
        #expect(ConnectCountLine.text(connectors: 1) == "1 connector")
        #expect(ConnectCountLine.text(connectors: 2) == "2 connectors")
    }

    @Test func exactlyOneCancelActionIsLiveOnEveryScreen() {
        var navigation = ConnectNavigation()
        #expect(navigation.screen == .apps)
        #expect(navigation.showsPanelClose)
        #expect(!navigation.showsBack)
        #expect(navigation.cancelAction == .closePanel)
        #expect(navigation.liveCancelActions == 1)

        navigation.showInstalled()
        #expect(!navigation.showsPanelClose)
        #expect(navigation.showsBack)
        #expect(navigation.cancelAction == .back)
        #expect(navigation.liveCancelActions == 1)

        navigation.back()
        #expect(navigation.cancelAction == .closePanel)
        #expect(navigation.liveCancelActions == 1)
    }
}
