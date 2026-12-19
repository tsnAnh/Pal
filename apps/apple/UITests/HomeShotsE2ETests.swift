import PalDesign
import XCTest

#if os(iOS)
@MainActor
final class HomeShotsE2ETests: E2ETestCase {
    private static let accessibilityXXXL = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]

    private var seed: String { ProcessInfo.processInfo.environment["HERMES_UITEST_SEED"] ?? "" }

    private func element(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier].firstMatch
    }

    private func anyBotRow(_ app: XCUIApplication) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "botRow-")).firstMatch
    }

    private func home(_ mode: AppearanceMode, extra: [String] = []) -> XCUIApplication {
        let app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue] + extra)
        signInIfNeeded(app)
        waitFor(anyBotRow(app), timeout: 30, "roster rows")
        Thread.sleep(forTimeInterval: 1.5)
        return app
    }

    func test1HomeInEveryAppearanceAndTextSize() throws {
        for mode in [AppearanceMode.light, .dark] {
            let app = home(mode)
            XCTAssertFalse(app.buttons["kanbanButton"].exists, "Kanban is not in the Home top bar")
            let search = element(app, "rosterSearchField").frame
            let apps = element(app, "connectAppsButton")
            if apps.exists {
                XCTAssertGreaterThan(apps.frame.minX, search.maxX, "Connect apps sits after the search capsule")
            }
            shot(app, "home-\(mode.rawValue)")
            element(app, "rosterScreen").swipeUp(velocity: .slow)
            Thread.sleep(forTimeInterval: 1)
            shot(app, "home-\(mode.rawValue)-scrolled")
            app.terminate()

            let large = home(mode, extra: Self.accessibilityXXXL)
            shot(large, "home-\(mode.rawValue)-ax5")
            element(large, "rosterScreen").swipeUp(velocity: .slow)
            Thread.sleep(forTimeInterval: 1)
            shot(large, "home-\(mode.rawValue)-ax5-rows")
            large.terminate()
        }
    }

    func test2AccountMenuHoldsSettingsAndKanban() throws {
        for mode in [AppearanceMode.light, .dark] {
            let app = home(mode)
            app.buttons["userAvatarButton"].hit()
            waitFor(app.buttons["accountMenuSettings"], timeout: 10, "Settings in the account menu")
            waitFor(app.buttons["kanbanButton"], timeout: 10, "Pal Kanban in the account menu")
            Thread.sleep(forTimeInterval: 1)
            shot(app, "home-\(mode.rawValue)-account-menu")
            app.buttons["accountMenuSettings"].hit()
            waitFor(element(app, "settingsSheet"), timeout: 15, "Settings opens from the menu")
            app.terminate()
        }
    }

    func test3OnlyThePrimaryLeftShowsTheEmptyBlock() throws {
        try XCTSkipIf(seed == "parity", "deletes the default sandbox's extra bots; run without --seed parity")
        let app = home(.light)
        let alpha = app.buttons["botRow-bot-alpha"]
        waitFor(alpha, timeout: 30, "alpha row")
        alpha.press(forDuration: 1.2)
        let rename = app.buttons["renameBotAction"]
        waitFor(rename, timeout: 10, "Rename in the row menu")
        rename.tap()
        let field = app.alerts.textFields.firstMatch
        waitFor(field, timeout: 10, "rename field")
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 64) + "Research and Market Intelligence Assistant")
        app.alerts.buttons["Save"].tap()
        let renamed = NSPredicate(format: "label BEGINSWITH %@", "Research and Market Intelligence Assistant")
        waitFor(app.buttons.matching(renamed).firstMatch, timeout: 30, "the long name reaches the roster")
        Thread.sleep(forTimeInterval: 1.5)
        shot(app, "home-light-long-name")
        for name in ["bot-alpha", "bot-beta"] {
            let row = app.buttons["botRow-\(name)"]
            waitFor(row, timeout: 30, "row \(name)")
            row.press(forDuration: 1.2)
            let delete = app.buttons["deleteBotAction"]
            waitFor(delete, timeout: 10, "Delete in the row menu")
            delete.tap()
            let confirm = app.buttons["deleteBotConfirm"].firstMatch
            waitFor(confirm, timeout: 10, "delete confirmation")
            confirm.tap()
            waitGone(row, timeout: 30, "\(name) leaves the roster")
        }
        waitFor(element(app, "homeEmpty"), timeout: 30, "the empty block under the hero")
        waitFor(element(app, "heroAvatar-default"), timeout: 10, "the primary bot moves into the hero")
        Thread.sleep(forTimeInterval: 1.5)
        shot(app, "home-light-empty")
        app.terminate()
        let dark = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", AppearanceMode.dark.rawValue])
        signInIfNeeded(dark)
        waitFor(element(dark, "homeEmpty"), timeout: 30, "the empty block in dark")
        Thread.sleep(forTimeInterval: 1.5)
        shot(dark, "home-dark-empty")
        dark.terminate()
        let large = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", AppearanceMode.light.rawValue] + Self.accessibilityXXXL)
        signInIfNeeded(large)
        waitFor(element(large, "homeEmpty"), timeout: 30, "the empty block at AX5")
        Thread.sleep(forTimeInterval: 1.5)
        shot(large, "home-light-empty-ax5")
    }
}
#endif
