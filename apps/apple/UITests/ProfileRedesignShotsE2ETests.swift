import PalDesign
import XCTest

@MainActor
final class ProfileRedesignShotsE2ETests: BotProfileTestCase {
    private static let bot = "bot-alpha"
    private static let accessibilityXXXL = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
    private static let connectors = ["-hermes-test-connector-details"]
    private static let expired = ["-hermes-test-connector-details", "-hermes-test-connector-expired"]
    private static let about = "Designs logos, menu boards and social posts for the coffee cart. Works from the brand kit in Google Drive and the "
        + "December moodboard, exports SVG for print and PNG for Instagram, asks before changing brand colours, and keeps every version."
    private static let narrowMac = CGSize(width: 680, height: 592)

    private func settle() { Thread.sleep(forTimeInterval: 1.5) }

    private func app(_ mode: AppearanceMode, _ extra: [String]) -> XCUIApplication {
        signedInApp(appearance: mode, extraArguments: extra)
    }

    private func showProfile(_ app: XCUIApplication) {
        #if os(macOS)
        openBot(app, Self.bot)
        if !element(app, "botProfileScreen").exists { element(app, "chatTitle").hit() }
        waitFor(element(app, "botProfileScreen"), timeout: 15, "details pane")
        waitFor(element(app, "profileAvatar"), timeout: 15, "profile hero")
        #else
        openBot(app, Self.bot)
        element(app, "chatTitle").firstMatch.hit()
        waitFor(element(app, "botProfileScreen"), timeout: 20, "profile pushed from the chat title")
        waitFor(element(app, "profileAvatar"), timeout: 20, "profile hero")
        #endif
    }

    private func writeAbout(_ app: XCUIApplication) {
        guard !element(app, "profileAbout").waitForExistence(timeout: 8) else { return }
        element(app, "profileEditButton").hit()
        waitFor(element(app, "editBotDescription").firstMatch, timeout: 15, "description field")
        let editable = NSPredicate(
            format: "identifier == %@ AND (elementType == %d OR elementType == %d)", "editBotDescription",
            XCUIElement.ElementType.textField.rawValue, XCUIElement.ElementType.textView.rawValue
        )
        let inner = NSPredicate(
            format: "elementType == %d OR elementType == %d", XCUIElement.ElementType.textField.rawValue, XCUIElement.ElementType.textView.rawValue
        )
        let tagged = app.descendants(matching: .any).matching(editable).firstMatch
        let nested = element(app, "editBotDescription").firstMatch.descendants(matching: .any).matching(inner).firstMatch
        let field = tagged.waitForExistence(timeout: 3) ? tagged : nested
        waitUntil(15, "description field is editable") { field.exists && field.isEnabled }
        field.hit()
        field.typeText(Self.about)
        element(app, "editBotSave").hit()
        waitGone(element(app, "editBotSheet"), timeout: 20, "edit sheet closes after saving")
        waitFor(element(app, "profileAbout"), timeout: 20, "the description shows on the profile")
    }

    private func assertInsideWindow(_ app: XCUIApplication, _ identifiers: [String], _ moment: String) {
        let window = app.windows.firstMatch.frame
        for identifier in identifiers {
            let item = element(app, identifier).firstMatch
            guard item.exists, !item.frame.isEmpty else { continue }
            XCTAssertGreaterThanOrEqual(item.frame.minX, window.minX - 1, "\(moment): \(identifier) starts inside the window")
            XCTAssertLessThanOrEqual(item.frame.maxX, window.maxX + 1, "\(moment): \(identifier) ends inside the window")
        }
    }

    private static let heroIdentifiers = ["profileName", "profileStatus", "profileAbout", "profileAboutMore", "profileEditButton", "profileMoreButton"]

    func test0ProfileWithAbout() throws {
        for mode in [AppearanceMode.light, .dark] {
            let app = app(mode, Self.connectors)
            showProfile(app)
            writeAbout(app)
            waitFor(element(app, "profileApp-connector:linear"), timeout: 30, "connected apps listed")
            settle()
            shot(app, "profile-\(mode.rawValue)")
            assertInsideWindow(app, Self.heroIdentifiers + ["profileApp-connector:linear"], "\(mode.rawValue) profile")
            #if os(iOS)
            let more = element(app, "profileAboutMore")
            if more.exists {
                more.hit()
                settle()
                shot(app, "profile-\(mode.rawValue)-about-expanded")
            }
            element(app, "botProfileScreen").swipeUp(velocity: .slow)
            settle()
            shot(app, "profile-\(mode.rawValue)-scrolled")
            #else
            inspectorLibraryTab(app).hit()
            settle()
            shot(app, "profile-\(mode.rawValue)-library")
            #endif
            app.terminate()
        }
    }

    func test1ProfileSignInExpired() throws {
        for mode in [AppearanceMode.light, .dark] {
            let app = app(mode, Self.expired)
            showProfile(app)
            let signIn = element(app, "profileAppSignIn-connector:linear")
            waitFor(signIn, timeout: 30, "expired app offers Sign in")
            settle()
            shot(app, "profile-\(mode.rawValue)-expired")
            assertInsideWindow(app, Self.heroIdentifiers + ["profileApp-connector:linear", "profileAppSignIn-connector:linear"], "\(mode.rawValue) expired")
            if mode == .light {
                signIn.hit()
                waitFor(element(app, "connectorDetailsName"), timeout: 30, "Sign in opens the app's page")
                waitFor(element(app, "connectorDetailsSignInAgain"), timeout: 10, "an expired app's main button signs in again")
                settle()
                shot(app, "profile-light-expired-sign-in")
            }
            app.terminate()
        }
    }

    func test2ProfileLargestText() throws {
        #if os(iOS)
        for mode in [AppearanceMode.light, .dark] {
            let app = app(mode, Self.expired + Self.accessibilityXXXL)
            showProfile(app)
            waitFor(element(app, "profileName"), timeout: 20, "name at AX5")
            settle()
            shot(app, "profile-\(mode.rawValue)-ax5")
            assertInsideWindow(app, Self.heroIdentifiers, "\(mode.rawValue) AX5 hero")
            for page in 1...3 {
                element(app, "botProfileScreen").swipeUp(velocity: .slow)
                settle()
                shot(app, "profile-\(mode.rawValue)-ax5-\(page)")
                assertInsideWindow(
                    app, ["profileApp-connector:linear", "profileAppSignIn-connector:linear", "profileLibraryRow", "profileModelRow", "profileRoutinesRow"],
                    "\(mode.rawValue) AX5 page \(page)"
                )
            }
            app.terminate()
        }
        #endif
    }

    func test3NarrowMacWindow() throws {
        #if os(macOS)
        for mode in [AppearanceMode.light, .dark] {
            let app = app(mode, Self.expired)
            resize(app, to: Self.narrowMac)
            showProfile(app)
            waitFor(element(app, "profileAppSignIn-connector:linear"), timeout: 30, "expired app in the narrow window")
            settle()
            shot(app, "profile-\(mode.rawValue)-narrow")
            let pane = element(app, "botProfileScreen").frame
            let window = app.windows.firstMatch.frame
            XCTAssertLessThanOrEqual(pane.maxX, window.maxX + 1, "the pane stays inside the narrow window")
            for identifier in Self.heroIdentifiers + ["profileApp-connector:linear", "profileAppSignIn-connector:linear"] {
                let item = element(app, identifier).firstMatch
                guard item.exists, !item.frame.isEmpty else { continue }
                XCTAssertGreaterThanOrEqual(item.frame.minX, pane.minX - 1, "\(identifier) starts inside the pane")
                XCTAssertLessThanOrEqual(item.frame.maxX, pane.maxX + 1, "\(identifier) ends inside the pane")
            }
            app.terminate()
        }
        #endif
    }

    #if os(macOS)
    private func resize(_ app: XCUIApplication, to size: CGSize) {
        let window = app.windows.firstMatch
        let corner = window.coordinate(withNormalizedOffset: CGVector(dx: 1, dy: 1)).withOffset(CGVector(dx: -1, dy: -1))
        corner.press(forDuration: 0.3, thenDragTo: corner.withOffset(CGVector(dx: size.width - window.frame.width, dy: size.height - window.frame.height)))
        Thread.sleep(forTimeInterval: 1)
    }
    #endif
}
