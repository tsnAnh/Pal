import Foundation
import PalBotProfile
import PalProtocol
import Testing

private let owner = "100000000000000001"

private let release = ChatDiscordThreadWire(
    threadId: "500000000000000001", parentId: "600000000000000001", guildId: "222", name: "release-chat", parentName: "general",
    replies: true, requireMention: true, audience: .owner,
    outputs: ChatDiscordThreadOutputsWire(toolProgress: false, interim: false, status: false, warnings: true)
)
private let design = ChatDiscordThreadWire(
    threadId: "500000000000000002", parentId: "600000000000000002", guildId: "222", name: "design", parentName: "",
    replies: true, requireMention: false, audience: .allowed,
    outputs: ChatDiscordThreadOutputsWire(toolProgress: true, interim: false, status: true, warnings: true)
)

private actor FakeDiscordThreads: ChatMemberClient, ChatInstallClient {
    var stored = ChatAudienceWire(
        policy: .ownerOnly, members: [ChatAudienceMemberWire(id: owner, name: "")], includeRestricted: false, memberTurnsPerHour: 30,
        revision: 1, ownerId: owner, roleIds: [], channelIds: [], requireMention: true, pending: [],
        adapter: ChatAdapterStatusWire(state: .online), threads: [release, design]
    )
    private(set) var changes: [ChatAudienceChange] = []
    private(set) var reads = 0
    var failures: [ChatInstallClientError] = []

    func fail(_ errors: ChatInstallClientError...) { failures = errors }
    func bumpElsewhere() { stored.revision += 1 }
    func unlistElsewhere(_ id: String) {
        stored.threads = stored.threads?.filter { $0.threadId != id }
        stored.revision += 1
    }
    func serveSlack() {
        stored = ChatAudienceWire(policy: .workspace, members: [], includeRestricted: true, memberTurnsPerHour: 30, revision: 2)
    }

    func audience(_ scope: ChatInstallScope) async throws -> ChatAudienceWire {
        reads += 1
        return stored
    }

    func setAudience(_ scope: ChatInstallScope, _ change: ChatAudienceChange) async throws -> ChatAudienceWire {
        if !failures.isEmpty { throw failures.removeFirst() }
        if change.expectedRevision != stored.revision { throw ChatInstallClientError.staleRevision }
        if let threads = change.threads {
            let listed = Set((stored.threads ?? []).map(\.threadId))
            guard threads.allSatisfy({ listed.contains($0.threadId) }) else { throw ChatInstallClientError.failed(.invalidParams) }
            stored.threads = threads
        }
        changes.append(change)
        stored.revision += 1
        return stored
    }

    func audienceNames(_ scope: ChatInstallScope) async throws -> ChatAudienceNamesWire { .none }
    func approve(_ scope: ChatInstallScope, userId: String, expectedRevision: Int) async throws -> ChatAudienceWire { stored }
    func dismiss(_ scope: ChatInstallScope, userId: String) async throws -> ChatAudienceWire { stored }
    func revoke(_ scope: ChatInstallScope) async throws {}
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
@Suite("Discord threads")
struct DiscordThreadsModelTests {
    private let scope = ChatInstallScope(provider: "discord", workspace: "222")

    private func loaded(_ fake: FakeDiscordThreads = FakeDiscordThreads()) async -> (DiscordAccessModel, FakeDiscordThreads) {
        let model = DiscordAccessModel(client: fake, installs: fake)
        await model.load(scope: scope)
        return (model, fake)
    }

    @Test func theRealGatewaysThreadListDecodesEveryField() throws {
        let json = """
        {"policy": "owner_only", "include_restricted": false, "member_turns_per_hour": 30, "revision": 3,
         "members": [{"id": "100000000000000001", "name": ""}], "owner_id": "100000000000000001",
         "threads": [
           {"thread_id": "500000000000000001", "parent_id": "600000000000000001", "guild_id": "222", "name": "release-chat",
            "parent_name": "general", "replies": true, "require_mention": true, "audience": "owner",
            "outputs": {"tool_progress": false, "interim": false, "status": false, "warnings": true}},
           {"thread_id": "500000000000000002", "parent_id": "600000000000000002", "guild_id": "222", "name": "design",
            "parent_name": "", "replies": true, "require_mention": false, "audience": "allowed",
            "outputs": {"tool_progress": true, "interim": false, "status": true, "warnings": true}}
         ]}
        """
        let audience = try JSONDecoder().decode(ChatAudienceWire.self, from: Data(json.utf8))
        #expect(audience.threads == [release, design])
    }

    @Test func everyoneIsAnAudienceAndAnUnknownOneDoesNotBreakTheList() throws {
        let json = """
        [{"thread_id": "1", "parent_id": "2", "guild_id": "3", "name": "a", "parent_name": "b", "replies": false, "require_mention": false,
          "audience": "everyone", "outputs": {"tool_progress": false, "interim": true, "status": false, "warnings": false}},
         {"thread_id": "4", "parent_id": "5", "guild_id": "3", "name": "c", "parent_name": "d", "replies": true, "require_mention": true,
          "audience": "later", "outputs": {"tool_progress": false, "interim": false, "status": false, "warnings": true}}]
        """
        let threads = try JSONDecoder().decode([ChatDiscordThreadWire].self, from: Data(json.utf8))
        #expect(threads.map(\.audience) == [.everyone, .unknown])
        #expect(threads[0].outputs.interim && !threads[0].replies)
    }

    @Test func aBotThatIsNotOnDiscordHasNoThreadList() async {
        let fake = FakeDiscordThreads()
        await fake.serveSlack()
        let (model, _) = await loaded(fake)
        #expect(model.phase == .ready)
        #expect(model.audience?.threads == nil)
        #expect(!model.listsThreads)
    }

    @Test func aDiscordBotWithNoThreadsStillListsAnEmptySection() async {
        let fake = FakeDiscordThreads()
        await fake.unlistElsewhere(release.threadId)
        await fake.unlistElsewhere(design.threadId)
        let (model, _) = await loaded(fake)
        #expect(model.listsThreads)
        #expect(model.audience?.threads == [])
    }

    @Test func editingOneThreadSendsTheWholeListWithOnlyThatEntryChanged() async throws {
        let (model, fake) = await loaded()
        var quiet = release
        quiet.replies = false
        quiet.outputs.status = true
        await model.update(quiet)
        let change = try #require(await fake.changes.last)
        #expect(change.threads == [quiet, design])
        #expect(change.policy == .listed)
        #expect(change.members == nil && change.roleIds == nil && change.channelIds == nil && change.requireMention == nil)
        #expect(change.expectedRevision == 1)
        #expect(model.audience?.threads == [quiet, design])
        #expect(model.problem == nil && !model.isSaving)
    }

    @Test func removingAThreadSendsTheListWithoutIt() async throws {
        let (model, fake) = await loaded()
        await model.removeThread(release.threadId)
        let change = try #require(await fake.changes.last)
        #expect(change.threads == [design])
        #expect(change.members == nil && change.roleIds == nil && change.channelIds == nil)
        #expect(model.audience?.threads == [design])
    }

    @Test func aThreadChangedOnAnotherDeviceReloadsSaysSoAndTheRetryKeepsTheirListAndAppliesOurs() async throws {
        let (model, fake) = await loaded()
        await fake.unlistElsewhere(design.threadId)
        var everyone = release
        everyone.audience = .everyone
        await model.update(everyone)
        #expect(model.problem == .changedElsewhere)
        #expect(model.failedEdit == .thread(everyone))
        #expect(model.audience?.revision == 2)
        #expect(model.audience?.threads == [release])
        await model.retry()
        #expect(model.problem == nil)
        let change = try #require(await fake.changes.last)
        #expect(change.expectedRevision == 2)
        #expect(change.threads == [everyone])
    }

    @Test func aRefusedThreadListSaysItWasNotSavedAndShowsTheServersList() async {
        let fake = FakeDiscordThreads()
        await fake.fail(.failed(.invalidParams))
        let (model, _) = await loaded(fake)
        let readsBefore = await fake.reads
        await model.removeThread(design.threadId)
        #expect(model.problem == .notSaved)
        #expect(model.failedEdit == .removeThread(design.threadId))
        #expect(model.audience?.threads == [release, design])
        #expect(await fake.reads == readsBefore + 1)
        #expect(await fake.changes.isEmpty)
    }

    @Test func editingAThreadThatIsNoLongerListedSendsNothing() async {
        let (model, fake) = await loaded()
        await fake.unlistElsewhere(design.threadId)
        await model.refresh()
        var gone = design
        gone.replies = false
        await model.update(gone)
        #expect(await fake.changes.isEmpty)
        #expect(model.problem == nil)
        #expect(model.audience?.threads == [release])
    }

    @Test func anOfflineThreadSaveIsReportedAsOfflineAndKeepsTheOldSettings() async {
        let fake = FakeDiscordThreads()
        await fake.fail(.offline)
        let (model, _) = await loaded(fake)
        var muted = release
        muted.requireMention = false
        await model.update(muted)
        #expect(model.problem == .offline)
        #expect(model.audience?.threads == [release, design])
        await model.retry()
        #expect(model.audience?.threads == [muted, design])
    }
}
