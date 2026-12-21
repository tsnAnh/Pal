#if os(macOS)
import PalDesign
import XCTest

@MainActor
final class MacChangePasswordE2ETests: BotProfileTestCase {
    private let wrongCurrent = "not-the-current-password"
    private let tooShort = "short1"

    private var newPassword: String { "pal-changed-\(env.password.prefix(6))-pw" }

    override func setUp() async throws {
        try await super.setUp()
        addUIInterruptionMonitor(withDescription: "another app's window over Pal Dev") { _ in
            let app = XCUIApplication()
            guard app.state != .runningForeground else { return false }
            app.activate()
            return app.wait(for: .runningForeground, timeout: 5)
        }
    }

    func test1LightChangesPasswordAndOnlyTheNewOneSignsIn() throws {
        let app = signedInApp(appearance: .light)
        openAccount(app)
        let submit = openSheet(app, shots: "light")
        checkValidation(app, submit, shots: "light")
        checkWrongCurrent(app, submit, shots: "light")
        change(app, submit, shots: "light")
        checkOnlyNewPasswordSignsIn(app)
        restore(app)
    }

    func test2DarkEscapeCancelsThenChangesAndRestores() throws {
        let app = signedInApp(appearance: .dark)
        openAccount(app)
        checkEscapeCancels(app)
        let submit = openSheet(app, shots: "dark")
        checkValidation(app, submit, shots: "dark")
        checkWrongCurrent(app, submit, shots: "dark")
        change(app, submit, shots: "dark")
        restore(app)
    }

    private func openAccount(_ app: XCUIApplication) {
        let sheet = element(app, "settingsSheet")
        if !sheet.exists {
            app.typeKey(",", modifierFlags: .command)
            waitFor(sheet, timeout: 15, "settings window")
        }
        let account = app.buttons["macSettingsSection-account"]
        waitFor(account, timeout: 10, "Account in the section list")
        account.hit()
        waitFor(element(app, "macSettingsPage-accountScreen"), timeout: 10, "Account page")
    }

    private func settingsShot(_ app: XCUIApplication, _ name: String) {
        shot(app.windows.containing(.any, identifier: "settingsSheet").firstMatch, named: name)
    }

    private func openSheet(_ app: XCUIApplication, shots prefix: String) -> XCUIElement {
        let button = app.buttons["macChangePasswordButton"]
        waitFor(button, timeout: 20, "change password button")
        settingsShot(app, "\(prefix)-01-account-row")
        button.hit()
        waitFor(element(app, "macSheet"), timeout: 10, "change password sheet")
        let submit = app.buttons["changePasswordSubmit"]
        waitFor(submit, timeout: 10, "submit button")
        XCTAssertFalse(submit.isEnabled, "submit stays disabled on an empty form")
        XCTAssertTrue(element(app, "changePasswordPolicy").exists, "policy hint shows on an empty form")
        settingsShot(app, "\(prefix)-02-empty")
        return submit
    }

    private func checkEscapeCancels(_ app: XCUIApplication) {
        let button = app.buttons["macChangePasswordButton"]
        waitFor(button, timeout: 20, "change password button")
        button.hit()
        let sheet = element(app, "macSheet")
        waitFor(sheet, timeout: 10, "change password sheet")
        type(app, "changePasswordCurrentField", "typed-then-cancelled")
        app.typeKey(.escape, modifierFlags: [])
        waitGone(sheet, timeout: 10, "Escape closes the change password sheet")
        XCTAssertTrue(element(app, "settingsSheet").exists, "settings stays open under the sheet")
        XCTAssertFalse(element(app, "macDialog").exists, "Escape cancels without a discard prompt")
    }

    private func checkValidation(_ app: XCUIApplication, _ submit: XCUIElement, shots prefix: String) {
        type(app, "changePasswordNewField", tooShort)
        let newIssue = element(app, "changePasswordNewIssue")
        waitFor(newIssue, timeout: 10, "too short issue")
        XCTAssertEqual(shownText(newIssue), "Use at least 12 characters.")
        XCTAssertFalse(submit.isEnabled, "submit stays disabled while the new password is too short")
        settingsShot(app, "\(prefix)-03-too-short")

        replace(app, "changePasswordNewField", with: newPassword)
        waitGone(newIssue, timeout: 10, "too short issue clears")
        type(app, "changePasswordConfirmField", newPassword + "x")
        let confirmIssue = element(app, "changePasswordConfirmIssue")
        waitFor(confirmIssue, timeout: 10, "mismatch issue")
        XCTAssertEqual(shownText(confirmIssue), "The passwords don't match.")
        XCTAssertFalse(submit.isEnabled, "submit stays disabled while the confirmation differs")
        settingsShot(app, "\(prefix)-04-mismatch")

        replace(app, "changePasswordConfirmField", with: newPassword)
        waitGone(confirmIssue, timeout: 10, "mismatch issue clears")
    }

    private func checkWrongCurrent(_ app: XCUIApplication, _ submit: XCUIElement, shots prefix: String) {
        type(app, "changePasswordCurrentField", wrongCurrent)
        waitEnabled(submit)
        app.typeKey(.return, modifierFlags: [])
        let currentIssue = element(app, "changePasswordCurrentIssue")
        waitFor(currentIssue, timeout: 20, "incorrect current password after Return")
        XCTAssertEqual(shownText(currentIssue), "Your current password is incorrect.")
        XCTAssertTrue(element(app, "macSheet").exists, "the sheet stays open")
        XCTAssertFalse(app.textFields["baseURLField"].exists, "a wrong current password keeps the session")
        XCTAssertFalse(submit.isEnabled, "submit waits for a different current password")
        settingsShot(app, "\(prefix)-05-wrong-current")
        replace(app, "changePasswordCurrentField", with: env.password)
        waitGone(currentIssue, timeout: 10, "incorrect current clears once edited")
    }

    private func change(_ app: XCUIApplication, _ submit: XCUIElement, shots prefix: String?) {
        waitEnabled(submit)
        submit.hit()
        let dialog = element(app, "macDialog")
        waitFor(dialog, timeout: 30, "success alert")
        let message = element(app, "macDialogMessage")
        waitFor(message, timeout: 5, "success message")
        XCTAssertTrue(shownText(message).hasPrefix("Your password was changed"), shownText(message))
        XCTAssertFalse(element(app, "macSheet").exists, "the sheet closes on success")
        if let prefix { settingsShot(app, "\(prefix)-06-success-alert") }
        app.buttons["macDialogAction-OK"].hit()
        waitGone(dialog, timeout: 10, "alert closes")
        XCTAssertTrue(app.buttons["accountSignOutRow"].exists, "this device stays signed in")
    }

    private func checkOnlyNewPasswordSignsIn(_ app: XCUIApplication) {
        let signOut = app.buttons["accountSignOutRow"]
        waitFor(signOut, timeout: 10, "sign out button")
        signOut.hit()
        let confirm = app.buttons["macDialogAction-Sign Out"]
        waitFor(confirm, timeout: 10, "sign out confirmation")
        confirm.hit()
        waitFor(app.textFields["baseURLField"], timeout: 30, "sign-in screen")

        signIn(app, password: env.password)
        let error = app.staticTexts["errorLabel"]
        waitFor(error, timeout: 20, "old password rejected")
        XCTAssertFalse(roster(app).exists, "the old password must not sign in")
        shot(app, "light-07-old-password-rejected")

        signIn(app, password: newPassword)
        waitFor(roster(app), timeout: 40, "roster with the new password")
        shot(app, "light-08-new-password-signed-in")
    }

    private func restore(_ app: XCUIApplication) {
        openAccount(app)
        let button = app.buttons["macChangePasswordButton"]
        waitFor(button, timeout: 20, "change password button for restore")
        button.hit()
        waitFor(element(app, "macSheet"), timeout: 10, "sheet for restore")
        type(app, "changePasswordCurrentField", newPassword)
        type(app, "changePasswordNewField", env.password)
        type(app, "changePasswordConfirmField", env.password)
        change(app, app.buttons["changePasswordSubmit"], shots: nil)
    }

    private func secureField(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        let field = app.secureTextFields[identifier]
        waitFor(field, timeout: 10, identifier)
        return field
    }

    private func type(_ app: XCUIApplication, _ identifier: String, _ text: String) {
        let field = secureField(app, identifier)
        field.hit()
        field.typeText(text)
    }

    private func replace(_ app: XCUIApplication, _ identifier: String, with text: String) {
        let field = secureField(app, identifier)
        field.hit()
        field.typeKey("a", modifierFlags: .command)
        field.typeText(XCUIKeyboardKey.delete.rawValue)
        field.typeText(text)
    }

    private func waitEnabled(_ element: XCUIElement, timeout: TimeInterval = 10) {
        let enabled = XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: element)
        XCTAssertEqual(XCTWaiter().wait(for: [enabled], timeout: timeout), .completed, "submit enabled")
    }

    private func signIn(_ app: XCUIApplication, password: String) {
        let address = app.textFields["baseURLField"]
        waitFor(address, timeout: 15, "address field")
        if !app.textFields["usernameField"].exists { enterAddress(app) }
        let user = app.textFields["usernameField"]
        waitFor(user, timeout: 20, "username field")
        user.hit()
        user.typeKey("a", modifierFlags: .command)
        user.typeText(XCUIKeyboardKey.delete.rawValue)
        user.typeText(env.username)
        let field = app.secureTextFields["passwordField"]
        waitFor(field, timeout: 5, "password field")
        field.hit()
        field.typeKey("a", modifierFlags: .command)
        field.typeText(XCUIKeyboardKey.delete.rawValue)
        field.typeText(password)
        app.buttons["signInButton"].hit()
    }

    private func shownText(_ element: XCUIElement) -> String {
        let value = element.value as? String ?? ""
        return value.isEmpty ? element.label : value
    }
}
#endif
