#if os(iOS)
import XCTest

@MainActor
final class MessageContextMenuE2ETests: E2ETestCase {
    func test1HoldLiftsTheBubbleIntoTheMenuAndAnActionClosesIt() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        send(app, "hold this message")
        let bubble = bubbles(app, "userBubble", containing: "hold this message").firstMatch
        waitFor(bubble, timeout: 10, "user bubble")
        let copy = menuItem(app, "contextCopy", label: "Copy")
        XCTAssertFalse(copy.exists, "no menu before the press")

        bubble.press(forDuration: 2)

        waitFor(copy, timeout: 5, "copy in the context menu")
        waitFor(menuItem(app, "contextReply", label: "Reply"), timeout: 5, "reply in the context menu")
        waitFor(menuItem(app, "contextReaction-👍", label: "👍"), timeout: 5, "reactions in the context menu")
        shot(app, "message-context-menu")
        copy.tap()
        waitGone(copy, timeout: 10, "menu closes after an action")
    }

    func test2SwipingTheBubbleVerticallyScrollsInsteadOfOpeningTheMenu() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        send(app, "scroll past me")
        let bubble = bubbles(app, "userBubble", containing: "scroll past me").firstMatch
        waitFor(bubble, timeout: 10, "user bubble")
        let start = bubble.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        let end = start.withOffset(CGVector(dx: 0, dy: 160))
        start.press(forDuration: 0.05, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.6)
        XCTAssertFalse(menuItem(app, "contextCopy", label: "Copy").waitForExistence(timeout: 2), "a vertical drag never opens the menu")
    }

    func test3SwipingTheBubbleRightStillRepliesWithoutOpeningTheMenu() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        send(app, "reply to me")
        let bubble = bubbles(app, "userBubble", containing: "reply to me").firstMatch
        waitFor(bubble, timeout: 10, "user bubble")
        let start = bubble.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.5))
        let end = start.withOffset(CGVector(dx: 160, dy: 0))
        start.press(forDuration: 0.05, thenDragTo: end, withVelocity: .fast, thenHoldForDuration: 0)
        waitFor(app.descendants(matching: .any)["replyBar"], timeout: 5, "reply bar after swiping the bubble")
        XCTAssertFalse(menuItem(app, "contextCopy", label: "Copy").exists, "a swipe never opens the menu")
    }

    private static let menuItemTypes: [XCUIElement.ElementType] = [.button, .switch, .menuItem]

    private func menuItem(_ app: XCUIApplication, _ identifier: String, label: String) -> XCUIElement {
        let types = Self.menuItemTypes.map(\.rawValue)
        let predicate = NSPredicate(format: "identifier == %@ OR (label == %@ AND elementType IN %@)", identifier, label, types)
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }
}
#endif
