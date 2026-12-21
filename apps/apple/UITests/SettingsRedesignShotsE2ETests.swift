import PalDesign
import XCTest

@MainActor
final class SettingsRedesignShotsE2ETests: E2ETestCase {
    private static let accessibilityXXXL = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
    private static let unreachableAddress = "https://pal-unreachable.invalid"

    private func element(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier].firstMatch
    }

    private func settle() { Thread.sleep(forTimeInterval: 1.2) }

    private func signInShots(_ app: XCUIApplication, label: String) {
        let address = app.textFields["baseURLField"]
        waitFor(address, timeout: 20, "sign-in form")
        XCTAssertTrue(address.placeholderValue?.isEmpty == false, "the address shows a placeholder")
        let value = address.value as? String ?? ""
        XCTAssertTrue(value.isEmpty || value == address.placeholderValue, "no server is prefilled: \(value)")
        settle()
        shot(app, "signin-\(label)-empty")
        address.hit()
        address.typeText(Self.unreachableAddress)
        waitFor(app.staticTexts["errorLabel"], timeout: 30, "unreachable server message")
        #if os(iOS)
        element(app, "signInTitle").tap()
        #endif
        settle()
        shot(app, "signin-\(label)-error")
    }

    #if os(iOS)
    private func settingsShots(_ mode: AppearanceMode, label: String, extra: [String] = []) {
        let arguments = ["-\(AppearanceStore.defaultsKey)", mode.rawValue] + extra
        signInShots(launch(resetCredentials: true, extraArguments: arguments), label: label)
        XCUIApplication().terminate()
        let app = launch(extraArguments: arguments)
        signInIfNeeded(app)
        let avatar = app.buttons["userAvatarButton"]
        waitFor(avatar, timeout: 30, "avatar button")
        avatar.tap()
        waitFor(element(app, "settingsSheet"), timeout: 15, "settings sheet")
        settle()
        shot(app, "settings-\(label)-top")
        app.buttons["settingsAccountRow"].tap()
        waitFor(element(app, "accountScreen"), timeout: 15, "account screen")
        settle()
        shot(app, "settings-\(label)-account")
        let change = element(app, "accountChangePasswordRow")
        waitFor(change, timeout: 20, "change password row")
        change.tap()
        waitFor(element(app, "changePasswordScreen"), timeout: 15, "change password screen")
        settle()
        shot(app, "settings-\(label)-change-password")
    }

    func test1LightDefault() throws { settingsShots(.light, label: "light") }
    func test2DarkDefault() throws { settingsShots(.dark, label: "dark") }
    func test3LightAX5() throws { settingsShots(.light, label: "light-ax5", extra: Self.accessibilityXXXL) }
    func test4DarkAX5() throws { settingsShots(.dark, label: "dark-ax5", extra: Self.accessibilityXXXL) }
    #else
    private func macSignIn(_ mode: AppearanceMode) {
        let app = launch(resetCredentials: true, extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue])
        signInShots(app, label: "mac-\(mode.rawValue)")
    }

    private func macSettings(_ mode: AppearanceMode) {
        let app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue])
        signInIfNeeded(app)
        app.typeKey(",", modifierFlags: .command)
        waitFor(element(app, "settingsSheet"), timeout: 15, "settings window")
        let window = app.windows.containing(.any, identifier: "settingsSheet").firstMatch
        let sections = [
            "general", "account", "modelProviders", "claudeLogin", "usage", "botComputer", "vault", "hermesService", "publicAccess",
            "shortcuts", "updates", "diagnostics",
        ]
        let pageIdentifiers = [
            "account": "accountScreen", "usage": "usageScreen", "claudeLogin": "claudeLoginScreen", "vault": "vaultScreen",
            "modelProviders": "modelProvidersScreen",
        ]
        for section in sections {
            app.buttons["macSettingsSection-\(section)"].hit()
            waitFor(element(app, "macSettingsPage-\(pageIdentifiers[section] ?? section)"), timeout: 10, "\(section) page")
            settle()
            shot(window, named: "mac-settings-\(section)-\(mode.rawValue)")
        }
    }

    func test1MacSignInLight() throws { macSignIn(.light) }
    func test2MacSignInDark() throws { macSignIn(.dark) }
    func test3MacSettingsLight() throws { macSettings(.light) }
    func test4MacSettingsDark() throws { macSettings(.dark) }
    #endif
}
