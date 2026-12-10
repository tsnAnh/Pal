import Foundation
import PalBotProfile
import PalProtocol
import Testing

private actor FakeConnections: ChatConnectionClient {
    var result: Result<[ChatConnectionWire], ChatInstallClientError>
    var grantResult: Result<Bool, ChatInstallClientError> = .success(true)
    private(set) var reads = 0
    private(set) var writes: [(provider: String, enabled: Bool)] = []

    init(_ result: Result<[ChatConnectionWire], ChatInstallClientError>) { self.result = result }

    func set(_ result: Result<[ChatConnectionWire], ChatInstallClientError>) { self.result = result }
    func setGrant(_ result: Result<Bool, ChatInstallClientError>) { grantResult = result }

    func connections() async throws -> [ChatConnectionWire] {
        reads += 1
        return try result.get()
    }

    func setSendGrant(provider: String, enabled: Bool) async throws -> Bool {
        writes.append((provider, enabled))
        return try grantResult.get()
    }
}

private func slack(_ connected: Bool = true, name: String? = "Acme", reauth: Bool = false, grant: Bool = false) -> ChatConnectionWire {
    ChatConnectionWire(providerId: "slack", connected: connected, needsReauth: reauth, workspaceId: "T1", workspaceName: name, sendGrant: grant)
}

private func discord(_ connected: Bool = true, name: String? = "Pal Server", grant: Bool = false) -> ChatConnectionWire {
    ChatConnectionWire(providerId: "discord", connected: connected, workspaceId: "9", workspaceName: name, sendGrant: grant)
}

private func loader(_ client: FakeConnections, legacy: MessagingStatus? = .live(name: nil)) -> MessagingStatusLoader {
    MessagingStatusLoader(client: client, legacySlack: { legacy })
}

@Suite struct MessagingStatusTests {
    @Test func wireDecodesTheSnakeCaseConnectionList() throws {
        let json = """
        {"connections":[{"provider_id":"slack","connected":true,"needs_reauth":false,"workspace_id":"T1","workspace_name":"Acme","send_grant":true},
        {"provider_id":"discord","connected":false,"needs_reauth":false,"workspace_id":null,"workspace_name":null,"send_grant":false}]}
        """
        let list = try JSONDecoder().decode(ChatConnectionListResult.self, from: Data(json.utf8))
        #expect(list.connections.map(\.providerId) == ["slack", "discord"])
        #expect(list.connections[0].sendGrant && list.connections[0].workspaceName == "Acme")
        #expect(list.connections[1].workspaceId == nil && !list.connections[1].connected)
    }

    @Test func aConnectedPlatformIsLiveWithItsName() {
        #expect(MessagingStatus(slack()) == .live(name: "Acme"))
        #expect(MessagingStatus(discord()) == .live(name: "Pal Server"))
    }

    @Test(arguments: [nil, ""]) func aConnectedPlatformWithoutANameIsLiveWithNoName(name: String?) {
        #expect(MessagingStatus(slack(name: name)) == .live(name: nil))
    }

    @Test func needsReauthMeansReinstallEvenWhenStillMarkedConnected() {
        #expect(MessagingStatus(slack(true, reauth: true)) == .needsReinstall(name: "Acme"))
        #expect(MessagingStatus(slack(false, reauth: true)) == .needsReinstall(name: "Acme"))
    }

    @Test func aDisconnectedPlatformIsNotAdded() {
        #expect(MessagingStatus(slack(false, name: nil)) == .notAdded)
    }

    @Test func oneCallFeedsBothRows() async {
        let client = FakeConnections(.success([slack(), discord(false, name: nil)]))
        let loaded = await loader(client).load()
        let reads = await client.reads
        #expect(loaded == .init(slack: .live(name: "Acme"), discord: .notAdded))
        #expect(reads == 1)
    }

    @Test func aPlatformMissingFromTheAnswerIsUnavailableNotNotAdded() async {
        let loaded = await loader(FakeConnections(.success([slack()]))).load()
        #expect(loaded?.discord == .unavailable)
    }

    @Test func anOlderGatewayKeepsSlackOnTheLegacyPathAndNeverClaimsDiscordIsNotAdded() async {
        let loaded = await loader(FakeConnections(.failure(.unsupported)), legacy: .needsReinstall(name: nil)).load()
        #expect(loaded == .init(slack: .needsReinstall(name: nil), discord: .unavailable))
    }

    @Test func aFailedLoadMakesBothUnavailable() async {
        for error in [ChatInstallClientError.offline, .timedOut, .failed(.gateway)] {
            let loaded = await loader(FakeConnections(.failure(error))).load()
            #expect(loaded == .init(slack: .unavailable, discord: .unavailable))
        }
    }

    @Test func aFailureKeepsTheLastKnownStateOfEachRow() {
        var statuses = MessagingStatuses()
        statuses.apply(.init(slack: .live(name: "Acme"), discord: .notAdded))
        statuses.apply(.init(slack: .unavailable, discord: .unavailable))
        #expect(statuses.slack == .live(name: "Acme"))
        #expect(statuses.discord == .notAdded)
    }

    @Test func aFailureWithNothingKnownIsUnavailableNeverNotAdded() {
        var statuses = MessagingStatuses()
        statuses.apply(.init(slack: .unavailable, discord: .unavailable))
        #expect(statuses.slack == .unavailable && statuses.discord == .unavailable)
    }

    @Test func aFreshAnswerReplacesAKnownState() {
        var statuses = MessagingStatuses()
        statuses.apply(.init(slack: .live(name: "Acme"), discord: .live(name: nil)))
        statuses.apply(.init(slack: .notAdded, discord: .needsReinstall(name: nil)))
        #expect(statuses.slack == .notAdded && statuses.discord == .needsReinstall(name: nil))
    }

    @Test func tappingAnUnavailableRowRetriesAndEveryOtherRowOpens() {
        var statuses = MessagingStatuses()
        #expect(statuses.tap(.slack) == .open)
        statuses.apply(.init(slack: .unavailable, discord: .notAdded))
        #expect(statuses.tap(.slack) == .retry)
        #expect(statuses.tap(.discord) == .open)
    }

    @Test func aRetryShowsLoadingUntilTheAnswerArrives() {
        var statuses = MessagingStatuses()
        statuses.apply(.init(slack: .unavailable, discord: .notAdded))
        statuses.beginRetry()
        #expect(statuses.slack == .loading && statuses.discord == .notAdded)
    }
}

@MainActor
@Suite struct SendGrantModelTests {
    @Test(arguments: [true, false]) func loadsTheGatewaysValue(on: Bool) async {
        let model = SendGrantModel(provider: .slack, client: FakeConnections(.success([slack(grant: on), discord(grant: !on)])))
        await model.load()
        #expect(model.phase == .ready && model.isOn == on)
        #expect(model.connection?.workspaceName == "Acme")
    }

    @Test func readsTheOwnProviderNotTheOther() async {
        let model = SendGrantModel(provider: .discord, client: FakeConnections(.success([slack(grant: false), discord(grant: true)])))
        await model.load()
        #expect(model.isOn)
    }

    @Test func turningOnWritesTrueAndKeepsTheAnswer() async {
        let client = FakeConnections(.success([slack(grant: false)]))
        await client.setGrant(.success(true))
        let model = SendGrantModel(provider: .slack, client: client)
        await model.load()
        await model.set(true)
        #expect(model.isOn && model.phase == .ready && model.writeFailure == nil)
        let writes = await client.writes
        #expect(writes.map(\.enabled) == [true] && writes.map(\.provider) == ["slack"])
    }

    @Test func turningOffWritesFalse() async {
        let client = FakeConnections(.success([slack(grant: true)]))
        await client.setGrant(.success(false))
        let model = SendGrantModel(provider: .slack, client: client)
        await model.load()
        await model.set(false)
        let writes = await client.writes
        #expect(!model.isOn)
        #expect(writes.map(\.enabled) == [false])
    }

    @Test func aFailedWriteRollsBackAndSaysSo() async {
        let client = FakeConnections(.success([slack(grant: false)]))
        await client.setGrant(.failure(.failed(.gateway)))
        let model = SendGrantModel(provider: .slack, client: client)
        await model.load()
        await model.set(true)
        #expect(!model.isOn && model.phase == .ready && model.writeFailure == .notSaved)
    }

    @Test func anUnreachableGatewayIsReportedAsOffline() async {
        let client = FakeConnections(.success([slack(grant: true)]))
        await client.setGrant(.failure(.offline))
        let model = SendGrantModel(provider: .slack, client: client)
        await model.load()
        await model.set(false)
        #expect(model.isOn && model.writeFailure == .offline)
    }

    @Test func theNextWriteClearsTheError() async {
        let client = FakeConnections(.success([slack(grant: false)]))
        await client.setGrant(.failure(.failed(.gateway)))
        let model = SendGrantModel(provider: .slack, client: client)
        await model.load()
        await model.set(true)
        await client.setGrant(.success(true))
        await model.set(true)
        #expect(model.isOn && model.writeFailure == nil)
    }

    @Test func theToggleIsDisabledBeforeItLoadsAndWhileItWrites() async {
        let client = FakeConnections(.success([slack(grant: false)]))
        let model = SendGrantModel(provider: .slack, client: client)
        #expect(model.isDisabled)
        await model.load()
        #expect(!model.isDisabled)
        await model.set(true)
        #expect(!model.isDisabled)
    }

    @Test func aWriteBeforeTheFirstLoadDoesNothing() async {
        let client = FakeConnections(.success([slack()]))
        let model = SendGrantModel(provider: .slack, client: client)
        await model.set(true)
        let writes = await client.writes
        #expect(writes.isEmpty && !model.isOn)
    }

    @Test func anOlderGatewayHidesTheRow() async {
        let model = SendGrantModel(provider: .slack, client: FakeConnections(.failure(.unsupported)))
        await model.load()
        #expect(!model.isVisible && model.isDisabled)
    }

    @Test func aFailedFirstLoadShowsADisabledRowThatCanRetry() async {
        let client = FakeConnections(.failure(.offline))
        let model = SendGrantModel(provider: .slack, client: client)
        await model.load()
        #expect(model.phase == .failed && model.isVisible && model.isDisabled)
        await client.set(.success([slack(grant: true)]))
        await model.load()
        #expect(model.phase == .ready && model.isOn)
    }

    @Test func aMissingProviderIsAFailureNotAnOffSwitch() async {
        let model = SendGrantModel(provider: .discord, client: FakeConnections(.success([slack()])))
        await model.load()
        #expect(model.phase == .failed)
    }

    @Test func aFailedReloadKeepsTheKnownValue() async {
        let client = FakeConnections(.success([slack(grant: true)]))
        let model = SendGrantModel(provider: .slack, client: client)
        await model.load()
        await client.set(.failure(.offline))
        await model.load()
        #expect(model.phase == .ready && model.isOn)
    }
}
