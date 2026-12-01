import XCTest

@MainActor
final class DeviceHostSharedSocketE2ETests: E2ETestCase {
    private static let contactsCall = #"CALL-TOOL iphone {"action": "contacts.search", "args": {"query": "a"}}"#

    func test1EveryBotReachesTheDeviceThroughTheSharedHostSocket() throws {
        let app = launch(resetCredentials: true)
        signInIfNeeded(app)
        for bot in ["bot-alpha", "bot-beta"] {
            openBot(app, bot)
            send(app, Self.contactsCall)
            waitFor(bubbles(app, "assistantBubble", containing: "call-tool-result").firstMatch, timeout: 90, "\(bot) gets the device's answer")
            XCTAssertFalse(bubbles(app, "assistantBubble", containing: "call-tool-missing").firstMatch.exists, "\(bot) sees the iphone tool")
            shot(app, "device-tool-\(bot)")
            #if os(iOS)
            let back = app.navigationBars.buttons.element(boundBy: 0)
            waitFor(back, timeout: 10, "back to the roster")
            back.tap()
            #endif
        }
    }
}
