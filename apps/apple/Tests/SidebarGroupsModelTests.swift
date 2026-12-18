import Foundation
import PalDesign
import PalProtocol
import PalRoster
import Synchronization
import Testing

@testable import Pal

private final class FakeProfileStore: Sendable {
    private let fields = Mutex<[String: JSONValue]>([:])
    private let failing = Mutex(false)
    let home = "default"

    func seed(_ value: [String: JSONValue]) { fields.withLock { $0 = value } }
    func failWrites(_ fail: Bool) { failing.withLock { $0 = fail } }
    var stored: [String: JSONValue] { fields.withLock { $0 } }

    var profile: JSONValue {
        .object([
            "name": .string(home), "is_default": true,
            "ui_meta": .object(["hermes-bots": .object(stored)]),
            "ui_meta_revisions": .object(["hermes-bots": 1]),
        ])
    }

    var gateway: RosterGateway {
        RosterGateway { [self] method, params in
            switch method {
            case "profiles.list":
                return .object(["profiles": .array([profile])])
            case "profiles.configure":
                if failing.withLock({ $0 }) { throw BotAdminError.rejected }
                guard let next = params?["ui_meta"]?["hermes-bots"]?.objectValue else { throw BotAdminError.rejected }
                fields.withLock { $0 = next }
                return .object(["ok": true, "applied": .object(["ui_meta": true, "ui_meta_revisions": .object(["hermes-bots": 2])])])
            default:
                throw BotAdminError.unavailable
            }
        }
    }
}

private let stamp = Date(timeIntervalSince1970: 1_000)

private func row(_ name: String, active: Double? = nil, unread: Bool = false) -> BotRow {
    BotRow(
        name: name, isDefault: false, isPrimary: false, isPinned: false, isUnread: unread, displayName: name,
        conversationID: nil, preview: ClassifiedPreview(kind: .plain, text: ""),
        lastActive: active.map { Date(timeIntervalSince1970: $0) }, spec: BotAvatarSpec(name: name, uiMeta: nil, photo: nil),
        accent: nil, usesPrimaryLook: false, sessionIDs: []
    )
}

private let fourBots = [row("new", active: 500), row("mid", active: 300), row("old", active: 100), row("lone")]

@MainActor
private func makeModel(_ store: FakeProfileStore, bots: [BotRow] = fourBots) -> SidebarGroupsModel {
    var counter = 0
    let model = SidebarGroupsModel(
        gateway: store.gateway, now: { stamp },
        makeID: { counter += 1; return "g\(counter)" }
    )
    model.ingest([RosterProfile(store.profile)!])
    model.arrange(bots)
    return model
}

@MainActor
@Suite("Sidebar groups model")
struct SidebarGroupsModelTests {
    @Test func withoutGroupsTheSidebarStaysFlat() {
        let model = makeModel(FakeProfileStore())
        #expect(!model.showsGroups)
        #expect(model.sections.map(\.groupID) == [nil])
    }

    @Test func creatingFromTheMenuMovesTheBotIntoANewGroupAndSyncs() async {
        let store = FakeProfileStore()
        let model = makeModel(store)
        model.submit(.newGroup(bot: "old"), name: " Work ")
        #expect(model.showsGroups)
        #expect(model.sections.map(\.title) == ["Work", SidebarGroupsModel.ungroupedTitle])
        #expect(model.sections[0].bots == ["old"])
        await model.settled()
        #expect(SidebarGroups.stored(in: store.stored).groupsOrEmpty.groups.map(\.name) == ["Work"])
    }

    @Test func assigningMovesABotBetweenGroupsAndEmptiedGroupsHide() async {
        let store = FakeProfileStore()
        let model = makeModel(store)
        model.submit(.newGroup(bot: "old"), name: "Work")
        model.submit(.newGroup(bot: "mid"), name: "Play")
        model.assign("old", to: "g2")
        #expect(model.sections.map(\.title) == ["Play", SidebarGroupsModel.ungroupedTitle])
        #expect(model.sections[0].bots == ["mid", "old"])
        await model.settled()
        #expect(SidebarGroups.stored(in: store.stored).groupsOrEmpty.groups.map(\.name) == ["Play"])
    }

    @Test func renamingAGroupKeepsItsBots() async {
        let model = makeModel(FakeProfileStore())
        model.submit(.newGroup(bot: "old"), name: "Work")
        model.submit(.rename(group: "g1", current: "Work"), name: "Office")
        #expect(model.sections[0].title == "Office")
        #expect(model.sections[0].bots == ["old"])
        await model.settled()
    }

    @Test func deletingAGroupReturnsItsBotsToTheDefaultGroup() async {
        let store = FakeProfileStore()
        let model = makeModel(store)
        model.submit(.newGroup(bot: "old"), name: "Work")
        model.delete("g1")
        #expect(!model.showsGroups)
        #expect(model.sections.map(\.groupID) == [nil])
        #expect(model.sections[0].bots.contains("old"))
        await model.settled()
        #expect(SidebarGroups.stored(in: store.stored) == .absent)
    }

    @Test func aCollapsedGroupWithAnUnreadBotShowsTheDot() {
        let store = FakeProfileStore()
        let model = makeModel(store)
        model.submit(.newGroup(bot: "old"), name: "Work")
        model.toggle(model.sections[0])
        #expect(model.sections[0].isCollapsed)
        #expect(!model.sections[0].hasUnread)
        model.arrange([row("new", active: 500), row("mid", active: 300), row("old", active: 100, unread: true), row("lone")])
        #expect(model.sections[0].hasUnread)
        #expect(!model.sections[1].hasUnread)
    }

    @Test func aBotWithAnUpdateRisesToTheTopOfItsOwnGroupOnly() {
        let model = makeModel(FakeProfileStore())
        model.submit(.newGroup(bot: "old"), name: "Work")
        model.assign("mid", to: "g1")
        model.drop("mid", into: model.sections[0], before: "old")
        #expect(model.sections[0].bots == ["mid", "old"])
        model.arrange([row("new", active: 500), row("mid", active: 300), row("old", active: 2_000), row("lone")])
        #expect(model.sections[0].bots == ["old", "mid"])
        #expect(model.sections[1].bots == ["new", "lone"])
    }

    @Test func droppingBetweenGroupsAndWithinAGroupFollowsTheInsertionPoint() {
        let model = makeModel(FakeProfileStore())
        model.submit(.newGroup(bot: "old"), name: "Work")
        model.assign("mid", to: "g1")
        model.assign("new", to: "g1")
        let ungrouped = model.sections[1]
        model.drop("new", into: model.sections[0], before: "old")
        #expect(model.sections[0].bots == ["mid", "new", "old"])
        model.drop("lone", into: model.sections[0], before: nil)
        #expect(model.sections[0].bots == ["mid", "new", "old", "lone"])
        model.drop("mid", into: ungrouped, before: nil)
        #expect(model.sections[0].bots == ["new", "old", "lone"])
        #expect(model.sections[1].bots == ["mid"])
    }

    @Test func aFailedWriteRollsTheLocalGroupsBack() async {
        let store = FakeProfileStore()
        let model = makeModel(store)
        var reported = 0
        model.report = { _ in reported += 1 }
        store.failWrites(true)
        model.submit(.newGroup(bot: "old"), name: "Work")
        #expect(model.showsGroups)
        await model.settled()
        #expect(!model.showsGroups)
        #expect(reported == 1)
        #expect(SidebarGroups.stored(in: store.stored) == .absent)
    }

    @Test func unreadableStoredGroupsFallBackToTheFlatListAndStayUntouched() async {
        let store = FakeProfileStore()
        store.seed([SidebarGroups.metaKey: .string("garbled")])
        let model = makeModel(store)
        #expect(!model.showsGroups)
        #expect(!model.canEdit)
        model.assign("old", to: nil)
        model.submit(.newGroup(bot: "old"), name: "Work")
        await model.settled()
        #expect(store.stored[SidebarGroups.metaKey] == .string("garbled"))
    }

    @Test func assignmentsSurviveAFlatFallbackAndReturnWhenTheDocumentReads() async {
        let store = FakeProfileStore()
        let first = makeModel(store)
        first.submit(.newGroup(bot: "old"), name: "Work")
        await first.settled()
        let saved = store.stored
        store.seed(["sidebarGroups": .string("garbled")])
        first.ingest([RosterProfile(store.profile)!])
        #expect(!first.showsGroups)
        store.seed(saved)
        first.ingest([RosterProfile(store.profile)!])
        #expect(first.sections[0].bots == ["old"])
    }

    @Test func groupsAssignmentsOrderAndCollapseSyncToAnotherDevice() async {
        let store = FakeProfileStore()
        let mac = makeModel(store)
        mac.submit(.newGroup(bot: "old"), name: "Work")
        mac.assign("mid", to: "g1")
        mac.drop("mid", into: mac.sections[0], before: "old")
        mac.toggle(mac.sections[0])
        await mac.settled()
        let phone = makeModel(store)
        #expect(phone.sections == mac.sections)
        #expect(phone.sections[0].isCollapsed)
        #expect(phone.sections[0].bots == ["mid", "old"])
    }

    @Test func anotherDevicesChangeArrivesThroughTheNextSnapshot() async {
        let store = FakeProfileStore()
        let phone = makeModel(store)
        let mac = makeModel(store)
        mac.submit(.newGroup(bot: "mid"), name: "Work")
        await mac.settled()
        #expect(!phone.showsGroups)
        phone.ingest([RosterProfile(store.profile)!])
        #expect(phone.sections.map(\.title) == ["Work", SidebarGroupsModel.ungroupedTitle])
    }
}
