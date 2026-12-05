import XCTest

final class DiscordConnectedE2ETests: BotProfileTestCase {
    private let arguments = [
        "-hermes-test-discord-wizard", "-hermes-test-discord-connected", "-hermes-test-chat-install",
    ]
    private let person = "200000000000000001"
    private let role = "200000000000000002"
    private let channel = "200000000000000003"
    private let ada = "300000000000000001"
    private let ben = "300000000000000002"

    private func openConnected(_ app: XCUIApplication) {
        openProfile(app, Self.primarySlug)
        element(app, "profileDiscordRow").hit()
        let title = element(app, "discordConnectedTitle")
        waitFor(title, timeout: 60, "the connected page")
        waitUntil(30, "it says the bot is in Discord") { title.label.hasSuffix(" is in Discord") }
        waitFor(element(app, "discordPending"), timeout: 30, "the access lists")
    }

    private func reveal(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        let target = element(app, identifier)
        let page = app.scrollViews.containing(.any, identifier: "discordConnectedTitle").firstMatch
        let clearOfFooter = { target.exists && target.isHittable && target.frame.maxY < page.frame.maxY - 20 && target.frame.minY > page.frame.minY }
        for _ in 0..<12 where !clearOfFooter() {
            #if os(macOS)
            page.scroll(byDeltaX: 0, deltaY: -300)
            #else
            app.swipeUp()
            #endif
        }
        waitFor(target, timeout: 10, identifier)
        return target
    }

    private func addID(_ app: XCUIApplication, _ key: String, _ id: String, shownAs label: String? = nil) {
        let field = reveal(app, "discordAccess\(key)Field")
        field.hit()
        field.typeText(id)
        reveal(app, "discordAccess\(key)Add").hit()
        let entry = element(app, "discordAccess\(key)Entry-\(id)")
        waitFor(entry, timeout: 20, "\(key) \(id) is on the list")
        if let label { waitFor(entry.staticTexts[label], timeout: 20, "\(key) \(id) shows its name \(label)") }
        waitGone(element(app, "discordAccess\(key)Empty"), timeout: 10, "the empty line goes away")
    }

    private func removeID(_ app: XCUIApplication, _ key: String, _ id: String) {
        reveal(app, "discordAccess\(key)Remove-\(id)").hit()
        waitGone(element(app, "discordAccess\(key)Entry-\(id)"), timeout: 20, "\(key) \(id) is off the list")
        waitFor(element(app, "discordAccess\(key)Empty"), timeout: 10, "the empty line comes back")
    }

    func testAnAlreadyConnectedBotOpensItsSettingsAndEachListTakesAnAddAndARemove() throws {
        let app = signedInApp(extraArguments: arguments)
        openConnected(app)
        XCTAssertFalse(element(app, "stepFlowStepTitle").exists, "a connected bot does not reopen the wizard")
        waitFor(element(app, "discordAccessPersonEmpty"), timeout: 10, "Only you")
        shot(app, "discord-connected-initial")
        for (key, id, label) in [("Person", person, nil), ("Role", role, "Moderators"), ("Channel", channel, "general")] {
            addID(app, key, id, shownAs: label)
            shot(app, "discord-connected-\(key.lowercased())-added")
            removeID(app, key, id)
            shot(app, "discord-connected-\(key.lowercased())-removed")
        }
    }

    func testAPersonWaitingIsApprovedAndAnotherDismissed() throws {
        let app = signedInApp(extraArguments: arguments)
        openConnected(app)
        waitFor(element(app, "discordPendingPerson-\(ada)"), timeout: 10, "Ada is waiting")
        waitFor(element(app, "discordPendingPerson-\(ben)"), timeout: 10, "Ben is waiting")
        shot(app, "discord-pending-two-waiting")
        reveal(app, "discordPendingApprove-\(ada)").hit()
        waitGone(element(app, "discordPendingPerson-\(ada)"), timeout: 20, "Ada is no longer waiting")
        waitFor(element(app, "discordAccessPersonEntry-\(ada)"), timeout: 20, "Ada is on the allowed list")
        shot(app, "discord-pending-approved")
        reveal(app, "discordPendingDismiss-\(ben)").hit()
        waitGone(element(app, "discordPending"), timeout: 20, "nobody is waiting")
        XCTAssertFalse(element(app, "discordAccessPersonEntry-\(ben)").exists, "a dismissed person is not allowed")
        shot(app, "discord-pending-dismissed")
    }

    func testDisconnectAsksThenLeavesTheConnectedPage() throws {
        let app = signedInApp(extraArguments: arguments)
        openConnected(app)
        reveal(app, "discordDisconnect").hit()
        let confirm = app.buttons["discordDisconnectConfirm"].firstMatch
        waitFor(confirm, timeout: 10, "the disconnect question")
        shot(app, "discord-disconnect-confirm")
        confirm.hit()
        waitGone(element(app, "discordConnectedTitle"), timeout: 30, "the connected page goes away")
        waitFor(element(app, "stepFlow"), timeout: 30, "the setup steps after disconnect")
        shot(app, "discord-disconnect-done")
    }
}
