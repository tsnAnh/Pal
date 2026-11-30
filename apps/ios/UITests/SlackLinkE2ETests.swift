import XCTest

@MainActor
final class SlackLinkE2ETests: BotProfileTestCase {
    private func text(of element: XCUIElement) -> String {
        element.label.isEmpty ? element.value as? String ?? "" : element.label
    }

    func testTokensThatNeverStartSettleOnTheirReasonWithRetry() throws {
        let app = signedInApp(connectedServices: ["slack"])
        openProfile(app, Self.primarySlug)
        element(app, "profileSlackRow").hit()
        let advanced = element(app, "slackSetupAdvanced")
        waitFor(advanced, timeout: 30, "first setup")
        advanced.hit()
        let connect = element(app, "slackConnectButton")
        waitFor(connect, timeout: 30, "connect button")
        connect.hit()
        waitFor(element(app, "slackTokenEntry"), timeout: 15, "token entry")
        let bot = app.secureTextFields["slackBotToken"]
        bot.hit()
        bot.typeText("xoxb-1111111111-fixture")
        let appToken = app.secureTextFields["slackAppToken"]
        appToken.hit()
        appToken.typeText("xapp-1-fixture")
        element(app, "slackTokenSubmit").hit()
        waitFor(element(app, "slackConnectedPage"), timeout: 30, "the connected page")
        XCTAssertFalse(element(app, "stepFlowPosition").exists, "no step counter")
        shot(app, "slack-link-connecting")
        let failed = element(app, "slackOfflineTitle")
        waitUntil(120, "the page settles on a reason instead of connecting forever") { failed.exists }
        XCTAssertFalse(text(of: element(app, "slackOfflineReason")).isEmpty, "the real reason is shown")
        let reconnect = element(app, "slackOfflineAction")
        XCTAssertTrue(reconnect.exists, "Reconnect is offered")
        XCTAssertTrue(element(app, "slackUpdateTokensButton").exists, "tokens stay reachable")
        shot(app, "slack-link-settled")
        reconnect.hit()
        let title = element(app, "stepFlowCalmTitle")
        waitUntil(60, "the running gateway starts Slack again") { title.exists && text(of: title).hasSuffix(" is connecting to Slack") }
        XCTAssertFalse(element(app, "slackNotice").exists, "no restart and no error")
        shot(app, "slack-link-reconnected")
        waitUntil(120, "the rebuilt connection settles on a reason again") { failed.exists }

        element(app, "slackDisconnectButton").hit()
        let confirm = app.buttons.matching(identifier: "slackDisconnectConfirm").firstMatch
        waitFor(confirm, timeout: 10, "disconnect confirmation")
        confirm.hit()
        waitFor(element(app, "slackIntroCard"), timeout: 60, "first setup after Disconnect")
        XCTAssertFalse(element(app, "slackConnectedPage").exists)
        shot(app, "slack-link-disconnected")
    }
}
