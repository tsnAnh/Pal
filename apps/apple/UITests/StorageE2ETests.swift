import XCTest

final class StorageE2ETests: SettingsE2ETestCase {
    func test1StorageShowsBotsChangesALimitAndCleansUp() throws {
        let app = signedIn(resetCredentials: true)
        openSettings(app)
        openRow(app, "settingsStorageRow", screen: "storageScreen")
        waitFor(element(app, "storageFree"), timeout: 180, "measured free space")
        let clean = app.buttons["storageCleanButton"]
        wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: clean)], timeout: 60)
        settle()
        shot(app, "storage-overview")

        let bots = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "storageBot-"))
        XCTAssertGreaterThanOrEqual(bots.count, 2)
        let bot = scrollTo(app, bots.element(boundBy: 0).identifier)
        shot(app, "storage-bots")
        bot.tap()
        waitFor(element(app, "storageBotScreen"), timeout: 10, "bot storage")
        settle()
        shot(app, "storage-bot")
        element(app, "storageLimitMenu").tap()
        app.buttons["20 GB"].firstMatch.tap()
        waitFor(app.staticTexts["of 20 GB"], timeout: 15, "new limit")
        shot(app, "storage-bot-limit")
        goBackToStorage(app)

        waitHittable(clean, "clean up button")
        clean.tap()
        let confirm = app.alerts.buttons["Clean Up"].firstMatch
        waitFor(confirm, timeout: 10, "clean up confirmation")
        settle()
        shot(app, "storage-confirm")
        confirm.tap()
        let freed = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Freed ")).firstMatch
        app.swipeDown()
        waitFor(freed, timeout: 120, "freed space")
        shot(app, "storage-freed")
    }

    private func goBackToStorage(_ app: XCUIApplication) {
        app.navigationBars.buttons.firstMatch.tap()
        waitFor(element(app, "storageFree"), timeout: 10, "storage after back")
    }
}
