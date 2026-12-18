import XCTest

@MainActor
final class ChatKeyboardListE2ETests: E2ETestCase {
    private func any(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier].firstMatch
    }

    private func bubble(_ app: XCUIApplication, _ identifier: String, newest: Bool) -> XCUIElement {
        let all = app.descendants(matching: .any).matching(identifier: identifier)
        return all.element(boundBy: newest ? all.count - 1 : 0)
    }

    private func assertNewestReplyStaysAboveTheComposer(_ app: XCUIApplication, _ moment: String) {
        let composer = any(app, "composerField").frame
        let screen = any(app, "chatScreen").frame
        let oldest = bubble(app, "userBubble", newest: false)
        let newest = bubble(app, "assistantBubble", newest: true)
        XCTAssertTrue(oldest.waitForExistence(timeout: 10), "\(moment): the oldest message is on screen")
        XCTAssertTrue(newest.waitForExistence(timeout: 10), "\(moment): the newest reply is on screen")
        XCTAssertGreaterThan(newest.frame.maxY, screen.minY + 120, "\(moment): the newest reply is not scrolled out above the top edge")
        XCTAssertLessThanOrEqual(newest.frame.maxY, composer.minY + 1, "\(moment): the newest reply ends above the composer")
        XCTAssertLessThan(composer.minY - newest.frame.maxY, 75, "\(moment): the newest reply stays at the bottom of the list")
    }

    func test1KeyboardKeepsTheNewestReplyAtTheBottomOfAHistoryThatFitsUntilItOpens() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        for message in ["SLOW a longer draft that wraps onto a second line to check the glass field grows", "TOOLCALL check"] {
            send(app, message)
            waitForReply(app, below: message, timeout: 90)
        }
        app.terminate()
        let reopened = launch()
        signInIfNeeded(reopened)
        openBot(reopened, "bot-beta")
        assertNewestReplyStaysAboveTheComposer(reopened, "keyboard closed")
        any(reopened, "composerField").tap()
        XCTAssertTrue(reopened.keyboards.firstMatch.waitForExistence(timeout: 10), "keyboard opens")
        Thread.sleep(forTimeInterval: 1.5)
        shot(reopened, "keyboard-open")
        assertNewestReplyStaysAboveTheComposer(reopened, "keyboard open")
        reopened.terminate()
    }
}
