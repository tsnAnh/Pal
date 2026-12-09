import Foundation
import PalProtocol
import Testing

@testable import PalRoster

private let t0 = Date(timeIntervalSince1970: 1_000)

private func ids(_ values: String...) -> () -> String {
    var queue = values
    return { queue.removeFirst() }
}

@Suite("Sidebar groups document")
struct SidebarGroupsTests {
    @Test func aBotBelongsToAtMostOneGroup() {
        var groups = SidebarGroups()
        groups.createGroup(named: "Work", with: "ann", makeID: ids("w"))
        groups.createGroup(named: "Play", with: "bob", makeID: ids("p"))
        groups.assign("ann", to: "p")
        #expect(groups.groupID(of: "ann") == "p")
        #expect(groups.groups.map(\.id) == ["p"])
        #expect(groups.groups[0].bots == ["bob", "ann"])
    }

    @Test func creatingFromTheMenuNamesTrimsAndReusesAnExistingName() {
        var groups = SidebarGroups()
        let created = groups.createGroup(named: "  Work ", with: "ann", makeID: ids("w"))
        let reused = groups.createGroup(named: "work", with: "bob", makeID: ids("x"))
        let blank = groups.createGroup(named: "   ", with: "cy")
        let tooLong = groups.createGroup(named: String(repeating: "x", count: 41), with: "cy")
        #expect(created == "w")
        #expect(reused == "w")
        #expect(blank == nil)
        #expect(tooLong == nil)
        #expect(groups.groups.map(\.name) == ["Work"])
        #expect(groups.groups[0].bots == ["ann", "bob"])
        #expect(groups.groupID(of: "cy") == nil)
    }

    @Test func renameKeepsMembersAndRejectsBlankNames() {
        var groups = SidebarGroups()
        groups.createGroup(named: "Work", with: "ann", makeID: ids("w"))
        let renamed = groups.rename("w", to: " Office ")
        let blank = groups.rename("w", to: " ")
        #expect(renamed)
        #expect(!blank)
        #expect(groups.groups[0].name == "Office")
        #expect(groups.groups[0].bots == ["ann"])
    }

    @Test func deletingReturnsMembersToUngrouped() {
        var groups = SidebarGroups()
        groups.createGroup(named: "Work", with: "ann", makeID: ids("w"))
        groups.delete("w")
        #expect(groups.groupID(of: "ann") == nil)
        #expect(groups.groups.isEmpty)
    }

    @Test func movingTheLastBotOutRemovesTheEmptyGroup() {
        var groups = SidebarGroups()
        groups.createGroup(named: "Work", with: "ann", makeID: ids("w"))
        groups.assign("ann", to: nil)
        #expect(groups.groups.isEmpty)
    }

    @Test func placingBeforeAnAnchorKeepsAbsentMembersAndStampsTheArrangement() {
        var groups = SidebarGroups(groups: [SidebarGroup(id: "w", name: "Work", bots: ["a", "gone", "b"])])
        groups.assign("c", to: "w")
        groups.place("c", in: "w", before: "a", displayed: ["a", "b", "c"], now: t0)
        #expect(groups.groups[0].bots == ["c", "a", "b", "gone"])
        #expect(groups.groups[0].arrangedAt == t0)
    }

    @Test func roundTripsThroughBotMetaFieldsAndKeepsOtherFields() {
        var groups = SidebarGroups(isUngroupedCollapsed: true)
        groups.createGroup(named: "Work", with: "ann", makeID: ids("w"))
        groups.place("ann", in: "w", before: nil, displayed: ["ann"], now: t0)
        groups.toggleCollapsed("w")
        let fields = groups.writing(into: ["pinned": .bool(true)])
        #expect(fields["pinned"] == .bool(true))
        #expect(SidebarGroups.stored(in: fields) == .groups(groups))
    }

    @Test func emptyDocumentRemovesTheKey() {
        let fields = SidebarGroups().writing(into: [SidebarGroups.metaKey: .string("old"), "title": "x"])
        #expect(fields[SidebarGroups.metaKey] == nil)
        #expect(SidebarGroups.stored(in: fields) == .absent)
    }

    @Test func unreadableDocumentsAreDetectedNotDropped() {
        #expect(SidebarGroups.stored(in: [SidebarGroups.metaKey: .string("junk")]) == .unreadable)
        #expect(SidebarGroups.stored(in: [SidebarGroups.metaKey: .object(["v": .int(99), "groups": .array([])])]) == .unreadable)
        #expect(SidebarGroups.stored(in: [SidebarGroups.metaKey: .object(["v": .int(1), "groups": .array([.string("x")])])]) == .unreadable)
    }

    @Test func aBotListedInTwoStoredGroupsKeepsTheFirst() {
        let group: (String, [String]) -> JSONValue = { id, bots in
            .object(["id": .string(id), "name": .string(id), "bots": .array(bots.map(JSONValue.string))])
        }
        let fields: [String: JSONValue] = [
            SidebarGroups.metaKey: .object(["v": .int(1), "groups": .array([group("a", ["x"]), group("b", ["x", "y"])])])
        ]
        guard case .groups(let loaded) = SidebarGroups.stored(in: fields) else {
            Issue.record("not loaded")
            return
        }
        #expect(loaded.groups.map(\.bots) == [["x"], ["y"]])
    }
}

@Suite("Sidebar layout")
struct SidebarLayoutTests {
    private let order = ["new", "mid", "old", "lone"]
    private let activity: [String: Date] = [
        "new": Date(timeIntervalSince1970: 500), "mid": Date(timeIntervalSince1970: 300), "old": Date(timeIntervalSince1970: 100),
    ]

    private func rows(_ names: [String]? = nil, activity override: [String: Date]? = nil, unread: Set<String> = []) -> [SidebarRow] {
        (names ?? order).map { SidebarRow(name: $0, lastActive: (override ?? activity)[$0], isUnread: unread.contains($0)) }
    }

    @Test func ungroupedBotsFormTheDefaultSectionAfterTheGroups() {
        var layout = SidebarLayout()
        let groups = SidebarGroups(groups: [SidebarGroup(id: "w", name: "Work", bots: ["old"], arrangedAt: t0)])
        let sections = layout.sections(groups: groups, rows: rows())
        #expect(sections.map(\.groupID) == ["w", nil])
        #expect(sections[1].bots == ["new", "mid", "lone"])
        #expect(sections[1].name == nil)
    }

    @Test func emptyGroupsAndGroupsWithOnlyAbsentBotsHide() {
        var layout = SidebarLayout()
        let groups = SidebarGroups(groups: [SidebarGroup(id: "w", name: "Work", bots: ["ghost"])])
        let sections = layout.sections(groups: groups, rows: rows())
        #expect(sections.map(\.groupID) == [nil])
    }

    @Test func aCollapsedGroupShowsUnreadOnlyWhenAMemberIsUnread() {
        var layout = SidebarLayout()
        let groups = SidebarGroups(groups: [SidebarGroup(id: "w", name: "Work", isCollapsed: true, bots: ["old", "mid"], arrangedAt: t0)])
        let withMember = layout.sections(groups: groups, rows: rows(unread: ["old"]))
        let withOutsider = layout.sections(groups: groups, rows: rows(unread: ["new"]))
        #expect(withMember[0].hasUnread)
        #expect(!withOutsider[0].hasUnread)
    }

    @Test func aBotWithNewActivityRisesToTheTopOfItsOwnGroupOnly() {
        var layout = SidebarLayout()
        let stamp = Date(timeIntervalSince1970: 200)
        let groups = SidebarGroups(groups: [SidebarGroup(id: "w", name: "Work", bots: ["old", "mid"], arrangedAt: stamp)])
        let sections = layout.sections(groups: groups, rows: rows())
        #expect(sections[0].bots == ["mid", "old"])
        #expect(sections[1].bots == ["new", "lone"])
    }

    @Test func manualOrderHoldsUntilNewerActivity() {
        var layout = SidebarLayout()
        let stamp = Date(timeIntervalSince1970: 1_000)
        let groups = SidebarGroups(groups: [SidebarGroup(id: "w", name: "Work", bots: ["old", "new", "mid"], arrangedAt: stamp)])
        let manual = layout.sections(groups: groups, rows: rows())
        var fresh = activity
        fresh["mid"] = Date(timeIntervalSince1970: 2_000)
        let risen = layout.sections(groups: groups, rows: rows(activity: fresh))
        #expect(manual[0].bots == ["old", "new", "mid"])
        #expect(risen[0].bots == ["mid", "old", "new"])
    }

    @Test func aNeverArrangedGroupFollowsTheRosterActivityOrder() {
        var layout = SidebarLayout()
        let groups = SidebarGroups(groups: [SidebarGroup(id: "w", name: "Work", bots: ["old", "new", "mid"])])
        let sections = layout.sections(groups: groups, rows: rows())
        #expect(sections[0].bots == ["new", "mid", "old"])
    }

    @Test func holdingFreezesTheOrderUntilReleased() {
        var layout = SidebarLayout()
        let groups = SidebarGroups(groups: [SidebarGroup(id: "w", name: "Work", bots: ["old", "new", "mid"])])
        _ = layout.sections(groups: groups, rows: rows())
        let changed = layout.hold(true)
        let shuffled = ["old", "mid", "new", "lone"]
        let held = layout.sections(groups: groups, rows: rows(shuffled))
        let released = layout.sections(groups: groups, rows: rows(shuffled), releasingHold: true)
        #expect(changed)
        #expect(held[0].bots == ["new", "mid", "old"])
        #expect(released[0].bots == ["old", "mid", "new"])
    }
}
