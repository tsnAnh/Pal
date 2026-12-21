import XCTest

@MainActor
final class SettingsVaultE2ETests: SettingsE2ETestCase {
    func test07VaultSaveNeverOffersToSavePasswordAndRemoveWorks() throws {
        let app = signedIn()
        openSettings(app)
        openRow(app, "settingsVaultRow", screen: "vaultScreen")
        waitFor(element(app, "vaultAddButton"), timeout: 20, "add button")
        element(app, "vaultAddButton").tap()
        waitFor(element(app, "vaultAddSheet"), timeout: 10, "add sheet")
        let secret = "correct-horse-battery-staple"
        let name = "E2E Shop \(uniqueToken())"
        func type(_ identifier: String, _ text: String) {
            let field = element(app, identifier)
            waitFor(field, timeout: 10, identifier)
            field.tap()
            field.typeText(text)
        }
        type("vaultNameField", name)
        type("vaultWebsiteField", "shop.example.com")
        type("vaultIdentifierField", "buyer@example.com")
        type("vaultPasswordField", secret)
        XCTAssertFalse(XCUIApplication().debugDescription.contains(secret), "the password is not in the hierarchy while typing")
        element(app, "vaultSaveButton").tap()
        let item = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@ AND label CONTAINS %@", "vaultItem-", name)).firstMatch
        waitFor(item, timeout: 30, "vault item")
        assertNoSavePasswordPrompt()
        XCTAssertTrue(item.label.contains("buyer@example.com"), item.label)
        XCTAssertFalse(app.staticTexts[secret].exists, "the password never appears")
        XCTAssertFalse(XCUIApplication().debugDescription.contains(secret), "the password is not in the hierarchy")
        shot(app, "vault-with-item")
        waitHittable(item, "vault item ready to tap")
        item.tap()
        let remove = app.buttons["vaultRemoveConfirm"].firstMatch
        waitFor(remove, timeout: 10, "remove confirmation")
        XCTAssertTrue(item.exists, "tapping a vault item asks first and removes nothing")
        app.systemAlert.buttons["Cancel"].firstMatch.tap()
        waitGone(remove, timeout: 10, "dismissed without removing")
        XCTAssertTrue(item.exists, "dismissing the confirmation keeps the vault item")
        waitHittable(item, "vault item ready to tap again")
        item.tap()
        waitFor(remove, timeout: 10, "remove confirmation again")
        remove.tap()
        waitGone(item, timeout: 30, "vault item removed")
    }
}
