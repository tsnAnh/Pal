import XCTest

@MainActor
final class ChangePasswordE2ETests: E2ETestCase {
    private let wrongCurrent = "not-the-current-password"
    private let tooShort = "short1"

    private var newPassword: String { "pal-changed-\(env.password.prefix(6))-pw" }

    func testChangePasswordSignsInWithTheNewOneOnly() throws {
        let app = launch(resetCredentials: true)
        signInIfNeeded(app)
        let submit = openChangePassword(app)
        checkFormValidation(app, submit)
        checkWrongCurrentKeepsSession(app, submit)
        changeAndConfirm(app, submit)
        checkOnlyNewPasswordSignsIn(app)
        restore(app)
    }

    private func openChangePassword(_ app: XCUIApplication) -> XCUIElement {
        openAccount(app)
        let row = element(app, "accountChangePasswordRow")
        waitFor(row, timeout: 20, "change password row")
        shot(app, "01-account-row")
        row.tap()
        waitFor(element(app, "changePasswordScreen"), timeout: 15, "change password screen")
        let submit = element(app, "changePasswordSubmit")
        waitFor(submit, timeout: 10, "submit row")
        XCTAssertFalse(submit.isEnabled, "submit stays disabled on an empty form")
        shot(app, "02-empty-form")
        return submit
    }

    private func checkFormValidation(_ app: XCUIApplication, _ submit: XCUIElement) {
        type(app, "changePasswordNewField", tooShort)
        let newIssue = element(app, "changePasswordNewIssue")
        waitFor(newIssue, timeout: 10, "too short issue")
        XCTAssertEqual(newIssue.label, "Use at least 12 characters.")
        XCTAssertFalse(submit.isEnabled, "submit stays disabled while the new password is too short")
        shot(app, "03-too-short")

        replace(app, "changePasswordNewField", length: tooShort.count, with: newPassword)
        waitGone(newIssue, timeout: 10, "too short issue clears")
        type(app, "changePasswordConfirmField", newPassword + "x")
        let confirmIssue = element(app, "changePasswordConfirmIssue")
        waitFor(confirmIssue, timeout: 10, "mismatch issue")
        XCTAssertEqual(confirmIssue.label, "The passwords don't match.")
        XCTAssertFalse(submit.isEnabled, "submit stays disabled while the confirmation differs")
        shot(app, "04-mismatch")

        replace(app, "changePasswordConfirmField", length: newPassword.count + 1, with: newPassword)
        waitGone(confirmIssue, timeout: 10, "mismatch issue clears")
    }

    private func checkWrongCurrentKeepsSession(_ app: XCUIApplication, _ submit: XCUIElement) {
        type(app, "changePasswordCurrentField", wrongCurrent)
        dismissKeyboard(app)
        waitEnabled(submit)
        submit.tap()
        let currentIssue = element(app, "changePasswordCurrentIssue")
        waitFor(currentIssue, timeout: 20, "incorrect current password")
        XCTAssertEqual(currentIssue.label, "Your current password is incorrect.")
        XCTAssertFalse(app.textFields["baseURLField"].exists, "a wrong current password keeps the session")
        XCTAssertTrue(element(app, "changePasswordScreen").exists)
        XCTAssertFalse(submit.isEnabled, "submit waits for a different current password")
        shot(app, "05-wrong-current")

        replace(app, "changePasswordCurrentField", length: wrongCurrent.count, with: env.password)
        waitGone(currentIssue, timeout: 10, "incorrect current clears once edited")
    }

    private func changeAndConfirm(_ app: XCUIApplication, _ submit: XCUIElement) {
        dismissKeyboard(app)
        waitEnabled(submit)
        submit.tap()
        shot(app, "06-loading")
        let changing = NSPredicate(format: "identifier == %@ AND label BEGINSWITH %@", "changePasswordSubmit", "Changing")
        let loading = app.descendants(matching: .any).matching(changing).count > 0
        XCTContext.runActivity(named: loading ? "loading state captured" : "loading state already finished") { _ in }

        let alert = app.alerts["Settings"]
        waitFor(alert, timeout: 30, "success alert")
        XCTAssertTrue(
            alert.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Your password was changed")).firstMatch.exists,
            alert.debugDescription
        )
        shot(app, "07-success-alert")
        alert.buttons["OK"].firstMatch.tap()
        waitGone(alert, timeout: 10, "alert closes")
        waitFor(element(app, "accountScreen"), timeout: 10, "back on account")
        XCTAssertFalse(element(app, "changePasswordScreen").exists)
        shot(app, "08-back-on-account")
    }

    private func checkOnlyNewPasswordSignsIn(_ app: XCUIApplication) {
        signOut(app)
        signIn(app, password: env.password)
        let error = app.staticTexts["errorLabel"]
        waitFor(error, timeout: 20, "old password rejected")
        XCTAssertFalse(roster(app).exists, "the old password must not sign in")
        shot(app, "09-old-password-rejected")

        signIn(app, password: newPassword)
        waitFor(roster(app), timeout: 40, "roster with the new password")
        shot(app, "10-new-password-signed-in")
    }

    private func restore(_ app: XCUIApplication) {
        openAccount(app)
        let row = element(app, "accountChangePasswordRow")
        waitFor(row, timeout: 20, "change password row for restore")
        row.tap()
        waitFor(element(app, "changePasswordScreen"), timeout: 15, "change password screen for restore")
        type(app, "changePasswordCurrentField", newPassword)
        type(app, "changePasswordNewField", env.password)
        type(app, "changePasswordConfirmField", env.password)
        dismissKeyboard(app)
        let submit = element(app, "changePasswordSubmit")
        waitEnabled(submit)
        submit.tap()
        let alert = app.alerts["Settings"]
        waitFor(alert, timeout: 30, "restore success alert")
        alert.buttons["OK"].firstMatch.tap()
        waitFor(element(app, "accountScreen"), timeout: 10, "back on account after restore")
    }

    private func element(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier]
    }

    private func secureField(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        let field = app.secureTextFields[identifier]
        waitFor(field, timeout: 10, identifier)
        return field
    }

    private func type(_ app: XCUIApplication, _ identifier: String, _ text: String) {
        let field = secureField(app, identifier)
        field.tap()
        field.typeText(text)
    }

    private func replace(_ app: XCUIApplication, _ identifier: String, length: Int, with text: String) {
        let field = secureField(app, identifier)
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: length))
        field.typeText(text)
    }

    private func dismissKeyboard(_ app: XCUIApplication) {
        element(app, "changePasswordFootnote").tap()
    }

    private func waitEnabled(_ element: XCUIElement, timeout: TimeInterval = 10) {
        let enabled = XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: element)
        XCTAssertEqual(XCTWaiter().wait(for: [enabled], timeout: timeout), .completed, "submit enabled")
    }

    private func openAccount(_ app: XCUIApplication) {
        let avatar = app.buttons["userAvatarButton"]
        waitFor(avatar, timeout: 30, "avatar button")
        let sheet = element(app, "settingsSheet")
        for _ in 0..<3 where !sheet.exists {
            avatar.tap()
            _ = sheet.waitForExistence(timeout: 5)
        }
        waitFor(sheet, timeout: 10, "settings sheet")
        let account = app.buttons["settingsAccountRow"]
        waitFor(account, timeout: 15, "account row")
        account.tap()
        waitFor(element(app, "accountScreen"), timeout: 15, "account screen")
    }

    private func signOut(_ app: XCUIApplication) {
        let row = element(app, "accountSignOutRow")
        for _ in 0..<6 where !(row.exists && row.isHittable) { app.swipeUp() }
        waitFor(row, timeout: 10, "sign out row")
        row.tap()
        let popover = app.popovers.buttons["Sign Out"]
        let sheet = app.sheets.buttons["Sign Out"]
        if popover.waitForExistence(timeout: 5) {
            popover.firstMatch.tap()
        } else {
            waitFor(sheet, timeout: 10, "sign out confirmation")
            sheet.firstMatch.tap()
        }
        waitFor(app.textFields["baseURLField"], timeout: 30, "sign-in screen")
    }

    private func signIn(_ app: XCUIApplication, password: String) {
        let address = app.textFields["baseURLField"]
        waitFor(address, timeout: 15, "address field")
        if !app.textFields["usernameField"].exists { enterAddress(app) }
        let user = app.textFields["usernameField"]
        waitFor(user, timeout: 20, "username field")
        user.tap()
        if let existing = user.value as? String, !existing.isEmpty, existing != "Username" {
            user.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: existing.count))
        }
        user.typeText(env.username)
        let field = app.secureTextFields["passwordField"]
        waitFor(field, timeout: 5, "password field")
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 64))
        field.typeText(password)
        app.buttons["signInButton"].hit()
    }
}
