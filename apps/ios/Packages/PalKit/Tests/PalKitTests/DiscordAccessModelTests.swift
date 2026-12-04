import Foundation
import PalBotProfile
import PalProtocol
import Testing

private let owner = "100000000000000001"
private let ada = "100000000000000002"
private let role = "200000000000000001"
private let channel = "300000000000000001"
private let stranger = "400000000000000001"

private actor FakeDiscordAudience: ChatMemberClient, ChatInstallClient {
    var stored = ChatAudienceWire(
        policy: .ownerOnly, members: [ChatAudienceMemberWire(id: owner, name: "")], includeRestricted: false, memberTurnsPerHour: 30,
        revision: 1, ownerId: owner, roleIds: [], channelIds: [], requireMention: true, pending: [],
        adapter: ChatAdapterStatusWire(state: .online)
    )
    private(set) var calls: [String] = []
    private(set) var changes: [ChatAudienceChange] = []
    private(set) var revoked: [ChatInstallScope] = []
    var failures: [ChatInstallClientError] = []
    var revokeFailure: ChatInstallClientError?
    var names = ChatAudienceNamesWire.none
    var namesFailure: ChatInstallClientError?
    private(set) var nameReads = 0

    func know(roles: [String: String] = [:], channels: [String: String] = [:]) {
        names = ChatAudienceNamesWire(roles: roles, channels: channels)
    }
    func failNames(_ error: ChatInstallClientError?) { namesFailure = error }

    func fail(_ errors: ChatInstallClientError...) { failures = errors }
    func failRevoke(_ error: ChatInstallClientError) { revokeFailure = error }
    func wait(_ id: String, name: String = "Stranger") {
        stored.pending = (stored.pending ?? []) + [ChatPendingAccessWire(userId: id, displayName: name)]
    }
    func bumpElsewhere() { stored.revision += 1 }
    func addChannelElsewhere(_ id: String) {
        stored.channelIds = (stored.channelIds ?? []) + [id]
        stored.revision += 1
    }

    private func gate(_ method: String) throws {
        calls.append(method)
        if !failures.isEmpty { throw failures.removeFirst() }
    }

    func audience(_ scope: ChatInstallScope) async throws -> ChatAudienceWire {
        calls.append("chat.audience.get")
        return stored
    }

    func setAudience(_ scope: ChatInstallScope, _ change: ChatAudienceChange) async throws -> ChatAudienceWire {
        try gate("chat.audience.set")
        if change.expectedRevision != stored.revision { throw ChatInstallClientError.staleRevision }
        changes.append(change)
        if let people = change.members {
            stored.members = [ChatAudienceMemberWire(id: owner, name: "")] + people.map { ChatAudienceMemberWire(id: $0, name: "") }
        }
        if let roles = change.roleIds { stored.roleIds = roles }
        if let channels = change.channelIds { stored.channelIds = channels }
        if let mention = change.requireMention { stored.requireMention = mention }
        stored.revision += 1
        return stored
    }

    func audienceNames(_ scope: ChatInstallScope) async throws -> ChatAudienceNamesWire {
        nameReads += 1
        if let namesFailure { throw namesFailure }
        return names
    }

    func approve(_ scope: ChatInstallScope, userId: String, expectedRevision: Int) async throws -> ChatAudienceWire {
        try gate("chat.audience.approve")
        stored.pending = (stored.pending ?? []).filter { $0.userId != userId }
        stored.members.append(ChatAudienceMemberWire(id: userId, name: ""))
        stored.revision += 1
        return stored
    }

    func dismiss(_ scope: ChatInstallScope, userId: String) async throws -> ChatAudienceWire {
        try gate("chat.audience.dismiss")
        stored.pending = (stored.pending ?? []).filter { $0.userId != userId }
        return stored
    }

    func revoke(_ scope: ChatInstallScope) async throws {
        calls.append("chat.install.revoke")
        if let revokeFailure { throw revokeFailure }
        revoked.append(scope)
    }

    func people(_ scope: ChatInstallScope, query: String, cursor: String?) async throws -> ChatPeoplePageWire { throw ChatInstallClientError.unsupported }
    func report(_ scope: ChatInstallScope) async throws -> ChatReportDestinationWire { throw ChatInstallClientError.unsupported }
    func setReport(_ scope: ChatInstallScope, _ destination: ChatReportDestinationWire) async throws -> ChatReportDestinationWire {
        throw ChatInstallClientError.unsupported
    }
    func leave(_ scope: ChatInstallScope, spaceId: String) async throws -> ChatSpaceLeaveOutcome { throw ChatInstallClientError.unsupported }
    func desk() async throws -> [ChatDeskItemWire] { [] }
    func decide(itemId: String, choice: ChatDeskChoice, expectedRevision: Int) async throws -> ChatDeskItemWire {
        throw ChatInstallClientError.unsupported
    }
    func providers() async throws -> [ChatCapabilitiesWire] { [] }
    func status(_ scope: ChatInstallScope) async throws -> ChatInstallStatusResult { throw ChatInstallClientError.unsupported }
    func begin(_ scope: ChatInstallScope) async throws {}
    func advance(_ scope: ChatInstallScope, _ advance: ChatInstallAdvance) async throws {}
    func spaces(_ scope: ChatInstallScope) async throws -> [ChatSpaceRefWire] { [] }
    func join(_ scope: ChatInstallScope, spaceId: String) async throws -> ChatSpaceJoinResult { throw ChatInstallClientError.unsupported }
    func bindings(_ scope: ChatInstallScope) async throws -> [ChatBindingWire] { [] }
    func reconnect(_ scope: ChatInstallScope) async throws -> ChatInstallStatusResult { throw ChatInstallClientError.unsupported }
    func updateIdentity(_ scope: ChatInstallScope) async throws -> ChatIdentityUpdateResult { throw ChatInstallClientError.unsupported }
    func setIcon(_ scope: ChatInstallScope, png: Data) async throws {}
    func storeSecret(label: String, value: String) async throws -> String { throw ChatInstallClientError.unsupported }
}

@MainActor
@Suite("Discord access")
struct DiscordAccessModelTests {
    private let scope = ChatInstallScope(provider: "discord", workspace: "222")

    private func loaded(_ fake: FakeDiscordAudience = FakeDiscordAudience()) async -> (DiscordAccessModel, FakeDiscordAudience) {
        let model = DiscordAccessModel(client: fake, installs: fake)
        await model.load(scope: scope)
        return (model, fake)
    }

    @Test func aFreshBotIsOnlyForTheOwner() async throws {
        let (model, _) = await loaded()
        let audience = try #require(model.audience)
        #expect(model.phase == .ready)
        #expect(audience.isOwnerOnly)
        #expect(audience.otherPeople.isEmpty)
        #expect(audience.requireMention == true)
    }

    @Test func theRealGatewaysAudienceAnswerDecodesWithEveryDiscordField() throws {
        let json = """
        {"policy": "listed", "include_restricted": false, "member_turns_per_hour": 30, "revision": 7,
         "members": [{"id": "100000000000000001", "name": ""}, {"id": "100000000000000002", "name": ""}],
         "owner_id": "100000000000000001", "role_ids": ["200000000000000001"], "channel_ids": ["300000000000000001"],
         "require_mention": false, "adapter": {"state": "failed", "reason": "missing_intent"},
         "pending": [{"user_id": "400000000000000001", "display_name": "Mia", "first_seen_at": 1700000000.5,
                      "channel_id": "300000000000000001"}]}
        """
        let audience = try JSONDecoder().decode(ChatAudienceWire.self, from: Data(json.utf8))
        #expect(audience.ownerId == owner)
        #expect(audience.otherPeople.map(\.id) == [ada])
        #expect(audience.roleIds == [role] && audience.channelIds == [channel])
        #expect(audience.requireMention == false)
        #expect(audience.pending == [ChatPendingAccessWire(userId: stranger, displayName: "Mia", firstSeenAt: 1_700_000_000.5, channelId: channel)])
        #expect(audience.adapter == ChatAdapterStatusWire(state: .failed, reason: .missingIntent))
        #expect(!audience.isOwnerOnly)
        #expect(audience.revision == 7)
    }

    @Test func theRealGatewaysOwnerOnlyAnswerReadsAsOnlyTheOwner() throws {
        let json = """
        {"policy": "owner_only", "include_restricted": false, "member_turns_per_hour": 30, "revision": 7,
         "members": [{"id": "100000000000000001", "name": ""}], "owner_id": "100000000000000001", "role_ids": [], "channel_ids": [],
         "require_mention": false, "adapter": {"state": "online"}, "pending": []}
        """
        let audience = try JSONDecoder().decode(ChatAudienceWire.self, from: Data(json.utf8))
        #expect(audience.policy == .ownerOnly && audience.isOwnerOnly && audience.otherPeople.isEmpty)
        #expect(audience.adapter?.state == .online && audience.pending == [])
    }

    @Test func slacksAudienceAnswerStillDecodes() throws {
        let json = #"{"policy":"workspace","members":[],"include_restricted":true,"member_turns_per_hour":30,"revision":2}"#
        let audience = try JSONDecoder().decode(ChatAudienceWire.self, from: Data(json.utf8))
        #expect(audience.pending == nil && audience.adapter == nil && audience.roleIds == nil)
    }

    @Test func addingAPersonSendsTheListedPeopleOnly() async {
        let (model, fake) = await loaded()
        #expect(await model.add(.person, text: " \(ada) ") == .added)
        let change = await fake.changes.last
        #expect(change?.policy == .listed)
        #expect(change?.members == [ada])
        #expect(change?.roleIds == nil && change?.channelIds == nil && change?.requireMention == nil)
        #expect(change?.expectedRevision == 1)
        #expect(model.audience?.otherPeople.map(\.id) == [ada])
    }

    @Test func rolesAndChannelsEachGoOutInTheirOwnField() async {
        let (model, fake) = await loaded()
        #expect(await model.add(.role, text: role) == .added)
        #expect(await model.add(.channel, text: channel) == .added)
        let changes = await fake.changes
        #expect(changes.map(\.roleIds) == [[role], nil])
        #expect(changes.map(\.channelIds) == [nil, [channel]])
        #expect(changes.allSatisfy { $0.members == nil })
        #expect(model.audience?.roleIds == [role] && model.audience?.channelIds == [channel])
    }

    @Test func removingTheLastPersonKeepsRolesAndChannelsByNotClearingThePolicy() async {
        let (model, fake) = await loaded()
        _ = await model.add(.person, text: ada)
        _ = await model.add(.role, text: role)
        await model.remove(.person, id: ada)
        let change = await fake.changes.last
        #expect(change?.policy == .listed)
        #expect(change?.members == [])
        #expect(model.audience?.roleIds == [role])
    }

    @Test func rolesAndChannelsShowTheirNamesAndFallBackToTheIdWhenDiscordDoesNotAnswerForThem() async {
        let fake = FakeDiscordAudience()
        await fake.know(roles: [role: "Moderators"], channels: [channel: "general"])
        let (model, _) = await loaded(fake)
        _ = await model.add(.role, text: role)
        _ = await model.add(.role, text: "200000000000000099")
        _ = await model.add(.channel, text: channel)
        _ = await model.add(.channel, text: "300000000000000099")
        #expect(model.label(.role, role) == "Moderators")
        #expect(model.label(.role, "200000000000000099") == "200000000000000099")
        #expect(model.label(.channel, channel) == "general")
        #expect(model.label(.channel, "300000000000000099") == "300000000000000099")
    }

    @Test func aRoleAddedAfterLoadGetsItsNameWithoutReopeningThePage() async {
        let fake = FakeDiscordAudience()
        let (model, _) = await loaded(fake)
        await fake.know(roles: [role: "Moderators"])
        _ = await model.add(.role, text: role)
        #expect(model.label(.role, role) == "Moderators")
        #expect(await fake.nameReads == 2)
    }

    @Test func aFailedNameLookupLeavesTheIdsAndNeverBlocksThePageOrASave() async {
        let fake = FakeDiscordAudience()
        await fake.failNames(.unsupported)
        let (model, _) = await loaded(fake)
        #expect(model.phase == .ready && model.problem == nil)
        #expect(await model.add(.role, text: role) == .added)
        #expect(await model.add(.channel, text: channel) == .added)
        #expect(model.label(.role, role) == role && model.label(.channel, channel) == channel)
        #expect(model.problem == nil && model.audience?.roleIds == [role])
    }

    @Test func peopleAndPendingKeepShowingAsTypedAndAnEditOfAPersonDoesNotAskForNamesAgain() async {
        let fake = FakeDiscordAudience()
        let (model, _) = await loaded(fake)
        _ = await model.add(.person, text: ada)
        #expect(model.label(.person, ada) == ada)
        #expect(await fake.nameReads == 1)
    }

    @Test func theRealGatewaysNamesAnswerDecodes() throws {
        let json = #"{"roles": {"200000000000000001": "Moderators"}, "channels": {"300000000000000001": "general"}}"#
        let names = try JSONDecoder().decode(ChatAudienceNamesWire.self, from: Data(json.utf8))
        #expect(names == ChatAudienceNamesWire(roles: [role: "Moderators"], channels: [channel: "general"]))
    }

    @Test(arguments: ["", "abc", "12345", "1000000000000000012345", "10000000000000000x", "١٠٠٠٠٠٠٠٠٠٠٠٠٠٠٠٠٠٢"])
    func anIdThatIsNotNumericIsRefusedBeforeAnythingIsSent(text: String) async {
        let (model, fake) = await loaded()
        #expect(await model.add(.person, text: text) == .invalid)
        #expect(await fake.calls == ["chat.audience.get"])
        #expect(model.problem == nil)
    }

    @Test func anIdAlreadyOnTheListIsNotSentAgain() async {
        let (model, fake) = await loaded()
        _ = await model.add(.role, text: role)
        #expect(await model.add(.role, text: role) == .alreadyThere)
        #expect(await fake.changes.count == 1)
    }

    @Test func requireMentionIsItsOwnChange() async {
        let (model, fake) = await loaded()
        await model.setRequireMention(false)
        let change = await fake.changes.last
        #expect(change?.requireMention == false)
        #expect(change?.members == nil && change?.roleIds == nil && change?.channelIds == nil)
        #expect(model.audience?.requireMention == false)
    }

    @Test func approveAndDismissCallTheirOwnMethodsAndDropThePersonFromTheList() async {
        let fake = FakeDiscordAudience()
        await fake.wait(stranger)
        await fake.wait("400000000000000002")
        let (model, _) = await loaded(fake)
        #expect(model.audience?.pending?.map(\.userId) == [stranger, "400000000000000002"])
        await model.approve(stranger)
        await model.dismiss("400000000000000002")
        let calls = await fake.calls
        #expect(calls.contains("chat.audience.approve") && calls.contains("chat.audience.dismiss"))
        #expect(model.audience?.pending == [])
        #expect(model.audience?.otherPeople.map(\.id) == [stranger])
    }

    @Test func aSaveThatFailsSaysSoPlainlyKeepsTheOldListAndRetriesTheSameEdit() async {
        let fake = FakeDiscordAudience()
        await fake.fail(.failed(.gateway))
        let (model, _) = await loaded(fake)
        #expect(await model.add(.person, text: ada) == .notSaved)
        #expect(model.problem == .notSaved)
        #expect(model.failedEdit == .add(.person, ada))
        #expect(model.audience?.otherPeople.isEmpty == true)
        await model.retry()
        #expect(model.problem == nil && model.failedEdit == nil)
        #expect(model.audience?.otherPeople.map(\.id) == [ada])
    }

    @Test func anOfflineSaveIsReportedAsOfflineAndRetries() async {
        let fake = FakeDiscordAudience()
        await fake.fail(.offline)
        let (model, _) = await loaded(fake)
        await model.setRequireMention(false)
        #expect(model.problem == .offline)
        #expect(model.audience?.requireMention == true)
        await model.retry()
        #expect(model.audience?.requireMention == false)
    }

    @Test func aChangeMadeOnAnotherDeviceReloadsAndTheRetryLandsOnTheNewRevision() async {
        let fake = FakeDiscordAudience()
        let (model, _) = await loaded(fake)
        await fake.bumpElsewhere()
        await model.remove(.channel, id: channel)
        #expect(model.problem == .changedElsewhere)
        #expect(model.audience?.revision == 2)
        await model.retry()
        #expect(model.problem == nil)
        #expect(await fake.changes.last?.expectedRevision == 2)
    }

    @Test func aRetryAfterAnotherDeviceEditedTheSameListKeepsTheirChangeAndAppliesOurs() async {
        let fake = FakeDiscordAudience()
        let (model, _) = await loaded(fake)
        _ = await model.add(.channel, text: channel)
        let theirs = "300000000000000009"
        await fake.addChannelElsewhere(theirs)
        await model.remove(.channel, id: channel)
        #expect(model.problem == .changedElsewhere)
        #expect(model.failedEdit == .remove(.channel, channel))
        #expect(model.audience?.channelIds == [channel, theirs])
        await model.retry()
        #expect(model.problem == nil && model.failedEdit == nil)
        #expect(model.audience?.channelIds == [theirs])
        let last = await fake.changes.last
        #expect(last?.channelIds == [theirs])
        #expect(last?.expectedRevision == model.audience.map { $0.revision - 1 })
    }

    @Test func aPendingPersonWhoIsAlreadyGoneIsRefreshedAwayAfterTheFailure() async {
        let fake = FakeDiscordAudience()
        await fake.wait(stranger)
        let (model, _) = await loaded(fake)
        _ = try? await fake.dismiss(scope, userId: stranger)
        await fake.fail(.failed(.gateway))
        await model.approve(stranger)
        #expect(model.problem == .notSaved)
        #expect(model.audience?.pending == [])
    }

    @Test func aRefreshKeepsTheLiveStateCurrentButNeverGoesBackInTime() async {
        let (model, fake) = await loaded()
        await fake.wait(stranger)
        await model.refresh()
        #expect(model.audience?.pending?.map(\.userId) == [stranger])
    }

    @Test func disconnectRevokesTheServersInstall() async {
        let (model, fake) = await loaded()
        #expect(await model.disconnect())
        #expect(await fake.revoked == [scope])
    }

    @Test func aDisconnectThatFailsSaysSoAndKeepsTheBotConnected() async {
        let fake = FakeDiscordAudience()
        await fake.failRevoke(.offline)
        let (model, _) = await loaded(fake)
        #expect(await model.disconnect() == false)
        #expect(model.problem == .notDisconnected)
        #expect(model.audience != nil)
    }

    @Test func aBotThatCannotBeReadShowsAFailureNotAnEmptyList() async {
        let model = DiscordAccessModel(client: Unreadable(), installs: FakeDiscordAudience())
        await model.load(scope: scope)
        #expect(model.phase == .failed(.unsupported))
        #expect(model.audience == nil)
    }
}

private struct Unreadable: ChatMemberClient {
    func audience(_ scope: ChatInstallScope) async throws -> ChatAudienceWire { throw ChatInstallClientError.unsupported }
    func setAudience(_ scope: ChatInstallScope, _ change: ChatAudienceChange) async throws -> ChatAudienceWire { throw ChatInstallClientError.unsupported }
    func audienceNames(_ scope: ChatInstallScope) async throws -> ChatAudienceNamesWire { throw ChatInstallClientError.unsupported }
    func approve(_ scope: ChatInstallScope, userId: String, expectedRevision: Int) async throws -> ChatAudienceWire { throw ChatInstallClientError.unsupported }
    func dismiss(_ scope: ChatInstallScope, userId: String) async throws -> ChatAudienceWire { throw ChatInstallClientError.unsupported }
    func people(_ scope: ChatInstallScope, query: String, cursor: String?) async throws -> ChatPeoplePageWire { throw ChatInstallClientError.unsupported }
    func report(_ scope: ChatInstallScope) async throws -> ChatReportDestinationWire { throw ChatInstallClientError.unsupported }
    func setReport(_ scope: ChatInstallScope, _ destination: ChatReportDestinationWire) async throws -> ChatReportDestinationWire {
        throw ChatInstallClientError.unsupported
    }
    func leave(_ scope: ChatInstallScope, spaceId: String) async throws -> ChatSpaceLeaveOutcome { throw ChatInstallClientError.unsupported }
    func desk() async throws -> [ChatDeskItemWire] { [] }
    func decide(itemId: String, choice: ChatDeskChoice, expectedRevision: Int) async throws -> ChatDeskItemWire {
        throw ChatInstallClientError.unsupported
    }
}
