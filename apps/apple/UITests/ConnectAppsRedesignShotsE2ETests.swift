import PalDesign
import XCTest

@MainActor
final class ConnectAppsRedesignShotsE2ETests: ConnectAppsTestCase {
    private static let accessibilityXXXL = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
    private static let details = "-hermes-test-connector-details"
    private static let narrowMacWidth: CGFloat = 680
    private static let resizeAccuracy: CGFloat = 8
    private static let tolerance: CGFloat = 1

    private var platform: String {
        #if os(macOS)
        "mac"
        #else
        "phone"
        #endif
    }

    private func settle() { Thread.sleep(forTimeInterval: 1.2) }

    private func name(_ state: String, _ mode: AppearanceMode, _ suffix: String = "") -> String {
        "connect-\(platform)-\(state)-\(mode.rawValue)\(suffix)"
    }

    private func openNotion(_ app: XCUIApplication, slug: String = "notion") {
        search(app, "Notion")
        let row = app.buttons["connectApp-connector:\(slug)-open"]
        waitFor(row, timeout: 30, "Notion row opens the details")
        row.hit()
        waitFor(element(app, id: "connectorDetails"), timeout: 20, "Notion details")
    }

    private func panelFrame(_ app: XCUIApplication) -> CGRect {
        #if os(macOS)
        let panel = element(app, id: "connectApps")
        if panel.exists, panel.frame.width > 0 { return panel.frame }
        #endif
        return app.windows.firstMatch.frame
    }

    private func assertInside(_ app: XCUIApplication, _ ids: [String], _ moment: String) {
        let pane = panelFrame(app)
        for id in ids {
            let target = element(app, id: id)
            XCTAssertTrue(target.exists, "\(moment): \(id) is on screen")
            let frame = target.frame
            XCTAssertGreaterThanOrEqual(frame.minX, pane.minX - Self.tolerance, "\(moment): \(id) starts inside the panel")
            XCTAssertLessThanOrEqual(frame.maxX, pane.maxX + Self.tolerance, "\(moment): \(id) ends inside the panel")
        }
    }

    private func resizeWindow(_ app: XCUIApplication, toWidth target: CGFloat) {
        let window = app.windows.firstMatch
        let delta = target - window.frame.width
        guard abs(delta) > Self.tolerance else { return }
        let edge = window.coordinate(withNormalizedOffset: CGVector(dx: 1, dy: 0.5)).withOffset(CGVector(dx: -1, dy: 0))
        edge.press(forDuration: 0.3, thenDragTo: edge.withOffset(CGVector(dx: delta, dy: 0)))
        let deadline = Date().addingTimeInterval(5)
        while Date() < deadline, abs(window.frame.width - target) > Self.resizeAccuracy { Thread.sleep(forTimeInterval: 0.2) }
        Thread.sleep(forTimeInterval: 0.6)
    }

    private func capture(_ mode: AppearanceMode) {
        let app = launchConnectApps(appearance: mode, extraArguments: [Self.details])
        waitForCatalog(app)
        settle()
        shot(app, name("catalog", mode))
        openNotion(app, slug: "notion-mcp")
        waitFor(app.buttons["connectorDetailsConnect"], timeout: 10, "Connect")
        settle()
        shot(app, name("detail", mode))
        goBackFromDetails(app)
        let query = element(app, id: "connectAppsSearch")
        waitFor(query, timeout: 10, "search field")
        query.hit()
        query.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 12) + "zzzz no such app")
        waitFor(element(app, id: "connectAppsNoMatches"), timeout: 15, "no results")
        settle()
        shot(app, name("no-results", mode))
    }

    private func captureSigningIn(_ mode: AppearanceMode) {
        let app = launchConnectApps(appearance: mode, extraArguments: ["-hermes-test-mcp-signin", "wait"])
        waitForCatalog(app)
        openNotion(app)
        let connect = app.buttons["connectorDetailsConnect"]
        waitFor(connect, timeout: 10, "Connect")
        connect.hit()
        waitFor(element(app, id: "connectorSignIn"), timeout: 30, "inline sign-in")
        XCTAssertFalse(element(app, id: "mcpSignIn").exists, "no sign-in sheet over the details")
        settle()
        shot(app, name("signing-in", mode))
        let cancel = element(app, id: "connectorSignInCancel")
        waitFor(cancel, timeout: 10, "Cancel")
        cancel.hit()
        waitGone(element(app, id: "connectorSignIn"), timeout: 15, "sign-in card leaves")
        waitFor(app.buttons["connectorDetailsConnect"], timeout: 15, "Connect returns")
    }

    private func captureFailure(_ mode: AppearanceMode) {
        let app = launchConnectApps(appearance: mode, extraArguments: ["-hermes-test-mcp-signin", "refuse-redirect"])
        waitForCatalog(app)
        openNotion(app)
        let connect = app.buttons["connectorDetailsConnect"]
        waitFor(connect, timeout: 10, "Connect")
        connect.hit()
        waitFor(element(app, id: "connectorFailure"), timeout: 60, "inline failure")
        XCTAssertFalse(element(app, id: "mcpSignIn").exists, "no sign-in sheet over the details")
        waitFor(element(app, id: "connectorFailureCause"), timeout: 5, "failure cause")
        XCTAssertFalse(element(app, id: "connectorFailureCause").label.isEmpty, "the failure names its cause")
        settle()
        shot(app, name("failure", mode))
        assertInside(app, ["connectorFailureTitle", "connectorFailureCause", "connectorFailureAction"], "failure")
    }

    func test1CatalogDetailAndNoResultsLight() throws { capture(.light) }

    func test2CatalogDetailAndNoResultsDark() throws { capture(.dark) }

    func test3SigningInLight() throws { captureSigningIn(.light) }

    func test4SigningInDark() throws { captureSigningIn(.dark) }

    func test5FailureLight() throws { captureFailure(.light) }

    func test6FailureDark() throws { captureFailure(.dark) }

    #if os(iOS)
    func test7LargestTextCatalogAndDetailStayInsideTheSheet() throws {
        let app = launchConnectApps(appearance: .light, extraArguments: [Self.details] + Self.accessibilityXXXL)
        waitForCatalog(app)
        settle()
        shot(app, "connect-phone-catalog-ax5")
        let rowPredicate = NSPredicate(format: "identifier BEGINSWITH %@ AND NOT identifier ENDSWITH %@", "connectApp-", "-action")
        let rows = app.descendants(matching: .any).matching(rowPredicate)
        let first = rows.firstMatch
        for _ in 0..<12 where !first.exists { app.swipeUp() }
        waitFor(first, timeout: 10, "a catalog row")
        let window = app.windows.firstMatch.frame
        XCTAssertGreaterThanOrEqual(first.frame.minX, window.minX - Self.tolerance, "row starts inside the sheet")
        XCTAssertLessThanOrEqual(first.frame.maxX, window.maxX + Self.tolerance, "row ends inside the sheet")
        let action = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@ AND identifier ENDSWITH %@", "connectApp-", "-action")).firstMatch
        if action.exists {
            XCTAssertLessThanOrEqual(action.frame.maxX, window.maxX + Self.tolerance, "row action stays inside the sheet")
            XCTAssertGreaterThanOrEqual(action.frame.minX, window.minX - Self.tolerance, "row action starts inside the sheet")
        }
        openNotion(app, slug: "notion-mcp")
        waitFor(app.buttons["connectorDetailsConnect"], timeout: 10, "Connect")
        settle()
        shot(app, "connect-phone-detail-ax5")
        assertInside(app, ["connectorDetailsName", "connectorDetailsConnect", "connectorDetailsNotConnectedNote"], "detail at the largest text size")
    }
    #endif

    #if os(macOS)
    func test7NarrowestWindowKeepsCatalogAndDetailInsideThePanel() throws {
        let app = launchConnectApps(appearance: .light, extraArguments: [Self.details])
        waitForCatalog(app)
        resizeWindow(app, toWidth: Self.narrowMacWidth)
        settle()
        shot(app, "connect-mac-catalog-narrow")
        assertInside(app, ["connectAppsSearch", "connectAppsInstalledButton"], "catalog in the narrowest window")
        openNotion(app, slug: "notion-mcp")
        waitFor(app.buttons["connectorDetailsConnect"], timeout: 10, "Connect")
        settle()
        shot(app, "connect-mac-detail-narrow")
        assertInside(app, ["connectorDetailsName", "connectorDetailsConnect", "connectorDetailsNotConnectedNote"], "detail in the narrowest window")
    }
    #endif
}
