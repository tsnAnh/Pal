import PalConnect
import PalProtocol
import Testing

private let install = DiscordInstalled(guildID: "222", guildName: "Studio", channelID: "9", channelName: "ada")

private func page(_ adapter: ChatAdapterStatusWire?, installed: DiscordInstalled = install) -> DiscordConnectedPage {
    DiscordConnectedPage(displayName: "Ada", installed: installed, adapter: adapter)
}

@Suite("Discord connected page")
struct DiscordConnectedPageTests {
    @Test func aLiveAdapterSaysTheBotIsInDiscordAndOffersNoReconnect() {
        let connected = page(ChatAdapterStatusWire(state: .online))
        #expect(connected.state == .online)
        #expect(connected.title == "Ada is in Discord")
        #expect(connected.sentence == "Connected. Ada answers in #ada in Studio.")
        #expect(connected.problem == nil)
        #expect(!connected.offersReconnect)
    }

    @Test func aConnectingAdapterSaysSoWithoutAProblem() {
        let connecting = page(ChatAdapterStatusWire(state: .connecting))
        #expect(connecting.title == "Ada is connecting to Discord")
        #expect(connecting.problem == nil)
        #expect(connecting.offersReconnect)
    }

    @Test(arguments: [
        (ChatAdapterStatusWire(state: .notStarted), ChatAdapterState.notStarted),
        (ChatAdapterStatusWire(state: .failed, reason: .invalidToken), .failed),
        (ChatAdapterStatusWire(state: .failed, reason: .missingIntent), .failed),
        (ChatAdapterStatusWire(state: .unknown), .unknown),
    ])
    func everyStateThatIsNotOnlineSaysSoAndOffersReconnect(adapter: ChatAdapterStatusWire, state: ChatAdapterState) throws {
        let shown = page(adapter)
        #expect(shown.state == state)
        #expect(shown.title == "Ada is not connected to Discord")
        #expect(shown.offersReconnect)
        let problem = try #require(shown.problem)
        #expect(problem.actionTitle == "Reconnect")
        #expect(shown.sentence == problem.reason)
        #expect(!shown.sentence.contains("_"))
    }

    @Test func theLiveAdapterWinsOverWhatTheInstallRecordHeld() {
        let stale = DiscordInstalled(guildID: "222", guildName: "Studio", adapter: ChatAdapterStatusWire(state: .failed, reason: .restartNeeded))
        #expect(page(ChatAdapterStatusWire(state: .online), installed: stale).state == .online)
        #expect(page(nil, installed: stale).state == .failed)
    }

    @Test func aGatewayThatSendsNoLiveStateIsNotShownAsConnected() throws {
        let shown = page(nil)
        #expect(shown.state == .unknown)
        #expect(try #require(shown.problem).code == "gateway_outdated")
    }
}
