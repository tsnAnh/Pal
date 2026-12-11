import Foundation
import PalBotProfile
import PalProtocol
import PalTransport
import Testing

private actor FakeMemberClient: ChatMemberClient {
    var stored = ChatAudienceWire(policy: .ownerOnly, members: [], includeRestricted: false, memberTurnsPerHour: 30, revision: 3)
    var deskItem: ChatDeskItemWire
    var staleOnce = false
    var failWrites = false
    var gate: CheckedContinuation<Void, Never>?
    var holdWrites = false
    var applied: [ChatAudienceChange] = []
    var decided: [ChatDeskChoice] = []

    init() {
        deskItem = ChatDeskItemWire(id: "D1", kind: .handoff, state: .open, revision: 0, createdAt: 1, expiresAt: 2, text: "Post it")
    }

    func seed(members: [String], fullAccess: [String]) {
        stored.policy = .listed
        stored.members = members.map { ChatAudienceMemberWire(id: $0, name: $0) }
        stored.fullAccess = fullAccess
    }

    func failWrites(_ value: Bool) { failWrites = value }
    func hold(_ value: Bool) { holdWrites = value }
    func release() { gate?.resume(); gate = nil }
    func isHeld() -> Bool { gate != nil }

    func bumpElsewhere() { stored.revision += 1; staleOnce = true }

    func audience(_ scope: ChatInstallScope) async throws -> ChatAudienceWire { stored }

    func setAudience(_ scope: ChatInstallScope, _ change: ChatAudienceChange) async throws -> ChatAudienceWire {
        if holdWrites { await withCheckedContinuation { gate = $0 } }
        if failWrites { throw ChatInstallClientError.failed(.gateway) }
        if change.expectedRevision != stored.revision { throw ChatInstallClientError.staleRevision }
        applied.append(change)
        stored.policy = change.policy
        if let members = change.members {
            stored.members = members.map { ChatAudienceMemberWire(id: $0, name: $0) }
            stored.fullAccess.removeAll { !members.contains($0) }
        }
        if let fullAccess = change.fullAccess { stored.fullAccess = fullAccess }
        stored.revision += 1
        return stored
    }

    func audienceNames(_ scope: ChatInstallScope) async throws -> ChatAudienceNamesWire { .none }

    func approve(_ scope: ChatInstallScope, userId: String, expectedRevision: Int) async throws -> ChatAudienceWire { stored }

    func dismiss(_ scope: ChatInstallScope, userId: String) async throws -> ChatAudienceWire { stored }

    func people(_ scope: ChatInstallScope, query: String, cursor: String?) async throws -> ChatPeoplePageWire {
        ChatPeoplePageWire(people: [], nextCursor: nil)
    }

    func report(_ scope: ChatInstallScope) async throws -> ChatReportDestinationWire { .ownerDirectMessages }

    func setReport(_ scope: ChatInstallScope, _ destination: ChatReportDestinationWire) async throws -> ChatReportDestinationWire {
        if destination.spaceId == "C0" { throw ChatInstallClientError.notJoined }
        return destination
    }

    func leave(_ scope: ChatInstallScope, spaceId: String) async throws -> ChatSpaceLeaveOutcome { .left }

    func desk() async throws -> [ChatDeskItemWire] { deskItem.isWaiting ? [deskItem] : [] }

    func decide(itemId: String, choice: ChatDeskChoice, expectedRevision: Int) async throws -> ChatDeskItemWire {
        if expectedRevision != deskItem.revision { throw ChatInstallClientError.staleRevision }
        deskItem.state = choice == .decline ? .declined : .done
        decided.append(choice)
        deskItem.revision += 1
        return deskItem
    }

    func decideElsewhere() { deskItem.state = .declined; deskItem.revision += 1 }
}

@MainActor
struct ChatMembersModelTests {
    private let scope = ChatInstallScope(provider: "slack", workspace: "T1")

    @Test func aStaleAudienceChangeReloadsAndTellsTheOwner() async {
        let client = FakeMemberClient()
        let model = ChatMembersModel(client: client)
        await model.load(scope: scope)
        await client.bumpElsewhere()
        await model.setPolicy(.workspace)
        #expect(model.notice == .changedElsewhere)
        #expect(model.audience?.revision == 4)
        #expect(model.audience?.policy == .ownerOnly)
        await model.setPolicy(.workspace)
        #expect(model.audience?.policy == .workspace)
    }

    @Test func fullAccessToggleStateMirrorsTheGatewayList() async {
        let client = FakeMemberClient()
        await client.seed(members: ["U1", "U2"], fullAccess: ["U2"])
        let model = ChatMembersModel(client: client)
        await model.load(scope: scope)
        #expect(model.audience?.fullAccess == ["U2"])
    }

    @Test func turningFullAccessOnSendsTheWholeSetAndKeepsOthers() async {
        let client = FakeMemberClient()
        await client.seed(members: ["U1", "U2"], fullAccess: ["U2"])
        let model = ChatMembersModel(client: client)
        await model.load(scope: scope)
        await model.setFullAccess("U1", true)
        #expect(await client.applied.last?.fullAccess == ["U2", "U1"])
        #expect(Set(model.audience?.fullAccess ?? []) == ["U1", "U2"])
        #expect(model.notice == nil)
    }

    @Test func turningFullAccessOffRemovesOnlyThatPerson() async {
        let client = FakeMemberClient()
        await client.seed(members: ["U1", "U2"], fullAccess: ["U1", "U2"])
        let model = ChatMembersModel(client: client)
        await model.load(scope: scope)
        await model.setFullAccess("U1", false)
        #expect(await client.applied.last?.fullAccess == ["U2"])
        #expect(model.audience?.fullAccess == ["U2"])
    }

    @Test func aFailedFullAccessWriteRollsBackAndTellsTheOwner() async {
        let client = FakeMemberClient()
        await client.seed(members: ["U1"], fullAccess: [])
        let model = ChatMembersModel(client: client)
        await model.load(scope: scope)
        await client.failWrites(true)
        await model.setFullAccess("U1", true)
        #expect(model.audience?.fullAccess == [])
        #expect(model.notice == .notSaved)
    }

    @Test func fullAccessIsShownImmediatelyAndLocksWritesWhileSaving() async {
        let client = FakeMemberClient()
        await client.seed(members: ["U1", "U2"], fullAccess: [])
        let model = ChatMembersModel(client: client)
        await model.load(scope: scope)
        await client.hold(true)
        let first = Task { await model.setFullAccess("U1", true) }
        while !(await client.isHeld()) { await Task.yield() }
        #expect(model.isSaving)
        #expect(model.audience?.fullAccess == ["U1"])
        await model.setFullAccess("U2", true)
        #expect(model.audience?.fullAccess == ["U1"])
        await client.release()
        await first.value
        #expect(await client.applied.count == 1)
        #expect(!model.isSaving)
    }

    @Test func removingAMemberDropsTheirFullAccess() async {
        let client = FakeMemberClient()
        await client.seed(members: ["U1", "U2"], fullAccess: ["U1", "U2"])
        let model = ChatMembersModel(client: client)
        await model.load(scope: scope)
        await model.removeMember("U1")
        #expect(model.audience?.members.map(\.id) == ["U2"])
        #expect(model.audience?.fullAccess == ["U2"])
        #expect(await client.applied.last?.fullAccess == nil)
    }

    @Test func decodingWithoutFullAccessYieldsNone() throws {
        let audience = try JSONDecoder().decode(ChatAudienceWire.self, from: Data(
            #"{"policy":"listed","include_restricted":false,"member_turns_per_hour":20,"revision":1,"members":[]}"#.utf8))
        #expect(audience.fullAccess == [])
        let withIds = try JSONDecoder().decode(ChatAudienceWire.self, from: Data(
            #"{"policy":"listed","include_restricted":false,"member_turns_per_hour":20,"revision":1,"members":[],"full_access":["U1"]}"#.utf8))
        #expect(withIds.fullAccess == ["U1"])
    }

    @Test func reportingToAChannelTheBotLeftIsRefused() async {
        let model = ChatMembersModel(client: FakeMemberClient())
        await model.load(scope: scope)
        await model.setReport(.space(id: "C0", name: "gone"))
        #expect(model.notice == .notJoined)
        #expect(model.report == .ownerDirectMessages)
    }

    @Test func aDeskDecisionUsesTheRevisionTheOwnerSawAndRefreshesWhenStale() async {
        let client = FakeMemberClient()
        let desk = ChatDeskModel(client: client)
        await desk.load()
        #expect(desk.cards.count == 1)
        await client.decideElsewhere()
        await desk.decide("D1", .approve)
        #expect(desk.cards.isEmpty || desk.cards.allSatisfy { !$0.item.isWaiting })
        #expect(desk.cards.first?.answer == nil)
    }

    @Test func approvingMovesTheCardToItsFinalState() async {
        let desk = ChatDeskModel(client: FakeMemberClient())
        await desk.load()
        await desk.decide("D1", .approve)
        #expect(desk.cards.first?.item.state == .done)
    }

    @Test func theCardOffersAlwaysAllowOnlyForAnOpenSendTheGatewayOffersItFor() throws {
        func item(kind: String, state: String = "open", offers: String = #","offers_always":true"#) throws -> ChatDeskItemWire {
            try JSONDecoder().decode(ChatDeskItemWire.self, from: Data("""
            {"id":"S1","kind":"\(kind)","state":"\(state)","revision":0,"created_at":1,"expires_at":2,
             "where":{"conversation_id":"C1","label":"#p-mai-tai"},"text":"Status"\(offers)}
            """.utf8))
        }
        #expect(try item(kind: "send").canAlwaysAllow)
        #expect(try !item(kind: "send", offers: #","offers_always":false"#).canAlwaysAllow)
        #expect(try !item(kind: "send", offers: "").canAlwaysAllow)
        #expect(try !item(kind: "handoff").canAlwaysAllow)
        #expect(try !item(kind: "send", state: "done").canAlwaysAllow)
    }

    @Test func choosingAlwaysAllowSendsThatChoiceAndSettlesTheCard() async {
        let client = FakeMemberClient()
        let desk = ChatDeskModel(client: client)
        await desk.load()
        await desk.decide("D1", .always)
        #expect(await client.decided == [.always])
        #expect(desk.cards.first?.item.state == .done)
    }

    @Test func wireModelsDecodeTheGatewayShapes() throws {
        let json = """
        {"id":"D1","kind":"handoff","state":"open","revision":2,"created_at":1.5,"expires_at":9.5,
         "requester":{"id":"U1","name":"Minh"},"where":{"conversation_id":"C1","thread_ts":null,"label":"#ann"},
         "text":"Post it","why":null,"recipient":null}
        """
        let item = try JSONDecoder().decode(ChatDeskItemWire.self, from: Data(json.utf8))
        #expect(item.place.label == "#ann" && item.requester?.name == "Minh" && item.isWaiting)
        let audience = try JSONDecoder().decode(ChatAudienceWire.self, from: Data("""
        {"policy":"listed","include_restricted":true,"member_turns_per_hour":20,"revision":7,"members":[{"id":"U1","name":"Minh"}]}
        """.utf8))
        #expect(audience.policy == .listed && audience.includeRestricted && audience.members.first?.name == "Minh")
        let report = try JSONDecoder().decode(ChatReportResult.self, from: Data(#"{"destination":{"kind":"space","space_id":"C1","name":"general"}}"#.utf8))
        #expect(report.destination.spaceId == "C1")
    }
}
