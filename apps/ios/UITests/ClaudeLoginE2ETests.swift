#if os(iOS)
import PalDesign
import XCTest

@MainActor
final class ClaudeLoginE2ETests: E2ETestCase {
    private func element(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier]
    }

    private func rejectMalformedToken(_ mode: AppearanceMode, _ name: String) {
        let app = launch(resetCredentials: true, extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue])
        signInIfNeeded(app)
        let avatar = app.buttons["userAvatarButton"]
        waitFor(avatar, timeout: 30, "avatar button")
        avatar.tap()
        waitFor(element(app, "settingsSheet"), timeout: 15, "settings sheet")
        let row = element(app, "settingsClaudeLoginRow")
        for _ in 0..<8 where !(row.exists && row.isHittable) { app.swipeUp() }
        waitFor(row, timeout: 5, "Claude login row")
        row.tap()
        waitFor(element(app, "claudeLoginScreen"), timeout: 15, "Claude login screen")
        waitFor(element(app, "claudeLoginState"), timeout: 30, "Claude login state")
        shot(app, "claude-login-\(name)-1-screen")

        let signIn = element(app, "claudeLoginSignIn")
        waitFor(signIn, timeout: 15, "sign in action")
        signIn.tap()
        let field = app.secureTextFields["claude-login-field"]
        waitFor(field, timeout: 15, "token field")
        waitFor(app.buttons["claude-login-save-button"], timeout: 5, "Save button")
        waitFor(app.buttons["claude-login-cancel-button"], timeout: 5, "Not now button")
        shot(app, "claude-login-\(name)-2-sheet")

        field.tap()
        field.typeText("not-a-claude-token")
        app.buttons["claude-login-save-button"].tap()
        let status = element(app, "claude-login-status")
        let rejected = NSPredicate(format: "label CONTAINS %@ OR value CONTAINS %@", "doesn't look like a Claude token", "doesn't look like a Claude token")
        let expectation = XCTNSPredicateExpectation(predicate: rejected, object: status)
        XCTAssertEqual(XCTWaiter().wait(for: [expectation], timeout: 30), .completed, app.debugDescription)
        shot(app, "claude-login-\(name)-3-rejected")

        app.buttons["claude-login-cancel-button"].tap()
        waitGone(field, timeout: 10, "sheet dismissed")
    }

    func test1MalformedTokenIsRejectedLight() throws {
        rejectMalformedToken(.light, "light")
    }

    func test2MalformedTokenIsRejectedDark() throws {
        rejectMalformedToken(.dark, "dark")
    }
}
#endif
