import XCTest
#if os(macOS)
import AppKit
#endif

extension XCUIApplication {
    var systemAlert: XCUIElement {
        let types = [XCUIElement.ElementType.alert, .dialog].map(\.rawValue)
        return descendants(matching: .any).matching(NSPredicate(format: "elementType IN %@", types)).firstMatch
    }
}

extension XCUIElement {
    func hit() {
        #if os(macOS)
        click()
        #else
        tap()
        #endif
    }
}

extension XCUIElement {
    func waitUntilStill(for quiet: TimeInterval = 0.6, timeout: TimeInterval = 8) {
        let deadline = Date().addingTimeInterval(timeout)
        var last = frame
        var stableSince = Date()
        while Date() < deadline {
            Thread.sleep(forTimeInterval: 0.1)
            let now = frame
            if now != last {
                last = now
                stableSince = Date()
            } else if Date().timeIntervalSince(stableSince) >= quiet {
                return
            }
        }
    }

    func flip() {
        #if os(macOS)
        click()
        #else
        let control = descendants(matching: .switch).firstMatch
        (control.exists ? control : self).tap()
        #endif
    }
}

extension XCUICoordinate {
    func hit() {
        #if os(macOS)
        click()
        #else
        tap()
        #endif
    }
}

@MainActor
struct E2EEnvironment {
    let baseURL: String
    let username: String
    let password: String
    let controlDirectory: String?
    let shotsDirectory: String?
    let stubLogPath: String?
    let sandboxHome: String?

    static func load() throws -> E2EEnvironment {
        let env = ProcessInfo.processInfo.environment
        return E2EEnvironment(
            baseURL: try XCTUnwrap(env["HERMES_UITEST_BASE_URL"], "HERMES_UITEST_BASE_URL not set"),
            username: try XCTUnwrap(env["HERMES_UITEST_USERNAME"], "HERMES_UITEST_USERNAME not set"),
            password: try XCTUnwrap(env["HERMES_UITEST_PASSWORD"], "HERMES_UITEST_PASSWORD not set"),
            controlDirectory: env["HERMES_UITEST_CTL"],
            shotsDirectory: env["HERMES_UITEST_SHOTS"],
            stubLogPath: env["HERMES_UITEST_STUB_LOG"],
            sandboxHome: env["HERMES_UITEST_HOME"]
        )
    }
}

@MainActor
class E2ETestCase: XCTestCase {
    var env: E2EEnvironment!
    private static var credentialsResetThisRun = false

    override func setUp() async throws {
        continueAfterFailure = false
        env = try E2EEnvironment.load()
    }

    func launch(resetCredentials: Bool = false, extraArguments: [String] = [], environment: [String: String] = [:]) -> XCUIApplication {
        let app = XCUIApplication()
        let reset = resetCredentials || !Self.credentialsResetThisRun
        Self.credentialsResetThisRun = true
        app.launchArguments = (reset ? ["-hermes-reset-credentials"] : []) + Self.platformLaunchArguments + extraArguments
        app.launchEnvironment = environment
        app.launch()
        #if os(macOS)
        presentMainWindow(app)
        #endif
        return app
    }

    #if os(macOS)
    private static let macAppBundleID = "dev.tsnanh.pal.development"
    private static let platformLaunchArguments = ["-ApplePersistenceIgnoreState", "YES"]
    #else
    private static let platformLaunchArguments = ["-hermes-test-skip-owner-intro"]
    #endif

    #if os(macOS)

    private func presentMainWindow(_ app: XCUIApplication) {
        guard !app.windows.firstMatch.waitForExistence(timeout: 3) else { return }
        guard let url = NSRunningApplication.runningApplications(withBundleIdentifier: Self.macAppBundleID).first?.bundleURL else { return }
        let reopened = expectation(description: "app reopened")
        NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration()) { _, _ in reopened.fulfill() }
        wait(for: [reopened], timeout: 10)
        XCTAssertTrue(app.windows.firstMatch.waitForExistence(timeout: 15), "the app opened no window\n" + app.debugDescription)
    }
    #endif

    private static var notificationPromptSettled = false

    func allowNotificationsIfAsked() {
        #if os(iOS)
        guard !Self.notificationPromptSettled else { return }
        Self.notificationPromptSettled = true
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").alerts.buttons["Allow"]
        if allow.waitForExistence(timeout: 4) { allow.hit() }
        #endif
    }

    func signalHost(_ name: String) {
        guard let directory = env.shotsDirectory else { return }
        try? FileManager.default.createDirectory(atPath: directory, withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: URL(fileURLWithPath: directory).appendingPathComponent(name).path, contents: Data())
    }

    func signInIfNeeded(_ app: XCUIApplication) {
        signInThenSettle(app)
        allowNotificationsIfAsked()
    }

    private func signInThenSettle(_ app: XCUIApplication) {
        if workspace(app).waitForExistence(timeout: 15) {
            showSidebarIfHidden(app)
            return
        }
        enterAddress(app)
        enterNativeCredentials(app, password: env.password)
        app.buttons["signInButton"].hit()
        XCTAssertTrue(workspace(app).waitForExistence(timeout: 40), app.debugDescription)
        showSidebarIfHidden(app)
    }

    func enterAddress(_ app: XCUIApplication) {
        let field = app.textFields["baseURLField"]
        XCTAssertTrue(field.waitForExistence(timeout: 15), app.debugDescription)
        field.hit()
        if let existing = field.value as? String, !existing.isEmpty, existing != "https://your-host.tailnet.ts.net" {
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: existing.count))
        }
        field.typeText(env.baseURL)
    }

    func enterNativeCredentials(_ app: XCUIApplication, password: String) {
        let userField = app.textFields["usernameField"]
        XCTAssertTrue(userField.waitForExistence(timeout: 20), app.debugDescription)
        userField.hit()
        userField.typeText(env.username)
        let passwordField = app.secureTextFields["passwordField"]
        XCTAssertTrue(passwordField.waitForExistence(timeout: 5), app.debugDescription)
        passwordField.hit()
        passwordField.typeText(password)
    }

    func roster(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)["rosterScreen"]
    }

    private func workspace(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "identifier IN %@", ["rosterScreen", "sidebarCollapsed"])).firstMatch
    }

    private func showSidebarIfHidden(_ app: XCUIApplication) {
        #if os(macOS)
        guard !roster(app).exists, app.descendants(matching: .any)["sidebarCollapsed"].exists else { return }
        app.buttons["sidebarToggle"].firstMatch.hit()
        XCTAssertTrue(roster(app).waitForExistence(timeout: 10), "the hidden sidebar comes back for the test")
        #endif
    }

    func openBot(_ app: XCUIApplication, _ name: String) {
        let row = app.buttons["botRow-\(name)"]
        XCTAssertTrue(row.waitForExistence(timeout: 30), app.debugDescription)
        row.hit()
        XCTAssertTrue(app.descendants(matching: .any)["chatScreen"].waitForExistence(timeout: 20), app.debugDescription)
        XCTAssertTrue(app.descendants(matching: .any)["composerField"].waitForExistence(timeout: 20), app.debugDescription)
    }

    func send(_ app: XCUIApplication, _ text: String) {
        let field = app.descendants(matching: .any)["composerField"]
        field.hit()
        field.typeText(text)
        app.buttons["sendButton"].hit()
    }

    func bubbles(_ app: XCUIApplication, _ identifier: String, containing text: String) -> XCUIElementQuery {
        app.descendants(matching: .any).matching(identifier: identifier)
            .matching(NSPredicate(format: "label CONTAINS %@", text))
    }

    func answered(_ app: XCUIApplication, containing text: String) -> XCUIElementQuery {
        app.descendants(matching: .any)
            .matching(NSPredicate(format: "identifier IN %@", ["clarifyAnswered", "clarifyAnsweredForm"]))
            .containing(NSPredicate(format: "label CONTAINS %@", text))
    }

    func openSettingsFromAccount(_ app: XCUIApplication) {
        let avatar = app.buttons["userAvatarButton"]
        waitFor(avatar, timeout: 30, "avatar button")
        let sheet = app.descendants(matching: .any)["settingsSheet"]
        let menuItem = app.buttons["accountMenuSettings"]
        for _ in 0..<3 where !sheet.exists {
            avatar.hit()
            let shown = NSPredicate { _, _ in sheet.exists || menuItem.exists }
            _ = XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: shown, object: nil)], timeout: 5)
            if menuItem.exists { menuItem.hit() }
            _ = sheet.waitForExistence(timeout: 5)
        }
        waitFor(sheet, timeout: 15, "settings sheet")
    }

    func waitFor(_ element: XCUIElement, timeout: TimeInterval = 30, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(element.waitForExistence(timeout: timeout), message + "\n" + XCUIApplication().debugDescription, file: file, line: line)
    }

    @discardableResult
    func waitForReply(_ app: XCUIApplication, below text: String, timeout: TimeInterval = 60) -> XCUIElement? {
        var label: String?
        let settled = NSPredicate { _, _ in
            label = self.settledReplyLabel(app, below: text)
            return label != nil
        }
        let outcome = XCTWaiter().wait(for: [XCTNSPredicateExpectation(predicate: settled, object: nil)], timeout: timeout)
        guard outcome == .completed, let label else {
            XCTFail("reply to \(text) did not complete")
            return nil
        }
        return app.descendants(matching: .any).matching(identifier: "assistantBubble")
            .matching(NSPredicate(format: "label == %@", label)).firstMatch
    }

    private func settledReplyLabel(_ app: XCUIApplication, below text: String) -> String? {
        guard let root = try? app.snapshot() else { return nil }
        var users: [XCUIElementSnapshot] = []
        var replies: [XCUIElementSnapshot] = []
        var streaming = false
        var pending = [root]
        while let node = pending.popLast() {
            switch node.identifier {
            case "userBubble" where node.label.contains(text): users.append(node)
            case "assistantBubble": replies.append(node)
            case "assistantBubble-streaming": streaming = true
            default: break
            }
            pending.append(contentsOf: node.children)
        }
        guard !streaming, let user = users.max(by: { $0.frame.minY < $1.frame.minY }) else { return nil }
        return replies.filter { $0.frame.minY > user.frame.minY }.max(by: { $0.frame.minY < $1.frame.minY })?.label
    }

    func waitGone(_ element: XCUIElement, timeout: TimeInterval = 60, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) {
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: element)
        XCTAssertEqual(XCTWaiter().wait(for: [gone], timeout: timeout), .completed, message, file: file, line: line)
    }

    func shot(_ app: XCUIApplication, _ name: String) {
        #if os(macOS)
        store(app.windows.firstMatch.screenshot(), named: name)
        #else
        store(app.screenshot(), named: name)
        #endif
    }

    func shot(_ element: XCUIElement, named name: String) {
        store(element.screenshot(), named: name)
    }

    func screenShot(_ name: String) {
        store(XCUIScreen.main.screenshot(), named: name)
    }

    private func store(_ screenshot: XCUIScreenshot, named name: String) {
        let attachment = XCTAttachment(screenshot: screenshot)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
        if let directory = env.shotsDirectory {
            try? FileManager.default.createDirectory(atPath: directory, withIntermediateDirectories: true)
            try? screenshot.pngRepresentation.write(to: URL(fileURLWithPath: directory).appendingPathComponent("\(name).png"))
        }
    }

    func control(_ command: String, timeout: TimeInterval = 120) throws {
        let result = try controlStatus(command, timeout: timeout)
        XCTAssertEqual(result, "ok", "control command \(command) failed")
    }

    func controlStatus(_ command: String, timeout: TimeInterval = 120) throws -> String? {
        let directory = try XCTUnwrap(env.controlDirectory, "HERMES_UITEST_CTL not set")
        let request = URL(fileURLWithPath: directory).appendingPathComponent("request")
        let ack = URL(fileURLWithPath: directory).appendingPathComponent("ack")
        try? FileManager.default.removeItem(at: ack)
        try command.write(to: request, atomically: true, encoding: .utf8)
        let deadline = Date().addingTimeInterval(timeout)
        while !FileManager.default.fileExists(atPath: ack.path) {
            XCTAssertLessThan(Date(), deadline, "control command \(command) was not acknowledged")
            Thread.sleep(forTimeInterval: 0.25)
        }
        return (try? String(contentsOf: ack, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
