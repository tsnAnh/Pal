import XCTest

@MainActor
final class SlackPageE2ETests: BotProfileTestCase {
    private static let firstSetup = ["-hermes-test-chat-install", "-hermes-test-chat-install-reset"]

    private func text(of element: XCUIElement) -> String {
        element.label.isEmpty ? element.value as? String ?? "" : element.label
    }

    private func openSlack(_ arguments: [String]) -> XCUIApplication {
        let app = signedInApp(connectedServices: ["slack"], extraArguments: arguments)
        openProfile(app, Self.primarySlug)
        element(app, "profileSlackRow").hit()
        return app
    }

    private func assertNoWizardChrome(_ app: XCUIApplication) {
        XCTAssertFalse(element(app, "stepFlowPosition").exists, "no step counter")
        XCTAssertFalse(element(app, "stepFlowSegments").exists, "no progress bar")
        XCTAssertFalse(element(app, "stepFlowChecklist").exists, "no step list")
        XCTAssertFalse(element(app, "stepFlow").exists, "no wizard")
    }

    private func assertWizardProgress(_ app: XCUIApplication) {
        let segments = element(app, "stepFlowSegments")
        let checklist = element(app, "stepFlowChecklist")
        waitUntil(10, "the wizard shows its progress") { segments.exists || checklist.exists }
        if segments.exists {
            XCTAssertTrue(segments.label.contains("Pal does step"), "the dashed step is explained: \(segments.label)")
        } else {
            let automatic = element(app, "stepFlowRow-creating")
            XCTAssertTrue(text(of: automatic).contains("Pal does this"), "Pal's step is explained: \(text(of: automatic))")
        }
    }

    func testAConnectedBotOpensTheConnectedPageAndDisconnectReturnsToSetup() throws {
        let app = openSlack(Self.firstSetup + ["-hermes-test-slack-connected"])
        waitFor(element(app, "slackConnectedPage"), timeout: 30, "the connected page")
        let title = element(app, "stepFlowCalmTitle")
        waitFor(title, timeout: 10, "the connected title")
        waitUntil(10, "it names the bot") { text(of: title).hasSuffix(" is in Slack") }
        assertNoWizardChrome(app)
        XCTAssertFalse(element(app, "slackOfflineAction").exists, "no Reconnect while online")
        XCTAssertTrue(element(app, "slackUpdateTokensButton").exists)
        shot(app, "slack-page-connected")

        element(app, "slackDisconnectButton").hit()
        let confirm = app.buttons.matching(identifier: "slackDisconnectConfirm").firstMatch
        waitFor(confirm, timeout: 10, "disconnect confirmation")
        confirm.hit()
        waitFor(element(app, "slackIntroCard"), timeout: 30, "first setup after Disconnect")
        assertWizardProgress(app)
        XCTAssertFalse(element(app, "slackConnectedPage").exists)
        shot(app, "slack-page-after-disconnect")
    }

    func testABotThatIsNotOnlineSaysWhyAndReconnects() throws {
        let app = openSlack(Self.firstSetup + ["-hermes-test-slack-offline"])
        waitFor(element(app, "slackConnectedPage"), timeout: 30, "the connected page")
        let title = element(app, "slackOfflineTitle")
        waitFor(title, timeout: 10, "the not connected title")
        waitUntil(10, "it says the bot is not connected") { text(of: title).hasSuffix(" is not connected to Slack") }
        XCTAssertFalse(text(of: element(app, "slackOfflineReason")).isEmpty, "a plain sentence says why")
        assertNoWizardChrome(app)
        XCTAssertTrue(element(app, "slackUpdateTokensButton").exists)
        XCTAssertTrue(element(app, "slackDisconnectButton").exists)
        shot(app, "slack-page-offline")

        element(app, "slackOfflineAction").hit()
        let ready = element(app, "stepFlowCalmTitle")
        waitFor(ready, timeout: 30, "online after Reconnect")
        waitUntil(10, "it says the bot is in Slack") { text(of: ready).hasSuffix(" is in Slack") }
        XCTAssertFalse(element(app, "slackOfflineAction").exists)
        shot(app, "slack-page-reconnected")
    }

    func testABotWithoutSlackOpensFirstSetup() throws {
        let app = openSlack(Self.firstSetup)
        waitFor(element(app, "slackIntroCard"), timeout: 30, "first setup")
        assertWizardProgress(app)
        XCTAssertFalse(element(app, "slackConnectedPage").exists)
        shot(app, "slack-page-first-setup")
    }
}
