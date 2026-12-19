import PalDesign
import XCTest

@MainActor
final class CreateBotRedesignShotsE2ETests: BotProfileTestCase {
    private static let accessibilityXXXL = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
    private static let tolerance: CGFloat = 1
    private static let takenName = "bot-beta"
    private static let reservedName = "root"
    private static let filledName = "Barista Coach"

    private func settle() { Thread.sleep(forTimeInterval: 1.2) }

    private func openCreate(_ app: XCUIApplication) {
        #if os(iOS)
        app.buttons["createBotButton"].tap()
        #else
        app.typeKey("n", modifierFlags: .command)
        #endif
        waitFor(element(app, "createBotSheet"), timeout: 15, "create bot")
        waitFor(element(app, "botNameField"), timeout: 10, "name field")
        waitFor(element(app, "createBotPreview"), timeout: 10, "preview")
    }

    private func closeCreate(_ app: XCUIApplication) {
        #if os(iOS)
        if app.keyboards.firstMatch.exists { element(app, "createBotSheet").swipeDown() }
        element(app, "createBotSheet-close").tap()
        #else
        app.buttons["createBotCancel"].click()
        #endif
        waitGone(element(app, "createBotSheet"), timeout: 10, "create bot closes")
    }

    private func openRename(_ app: XCUIApplication) {
        let row = app.buttons["botRow-bot-alpha"]
        waitFor(row, timeout: 20, "bot row")
        #if os(iOS)
        row.press(forDuration: 1.2)
        #else
        row.rightClick()
        #endif
        let action = app.descendants(matching: .any)["renameBotAction"].firstMatch
        waitFor(action, timeout: 10, "rename action")
        action.hit()
        waitFor(element(app, "renameBotSheet"), timeout: 15, "rename panel")
        waitFor(element(app, "renameBotField"), timeout: 10, "rename field")
    }

    private func commitText(_ app: XCUIApplication) {
        #if os(iOS)
        app.typeText("\n")
        #endif
    }

    private func replaceText(_ field: XCUIElement, with text: String) {
        #if os(macOS)
        field.hit()
        field.typeKey("a", modifierFlags: .command)
        field.typeKey(.delete, modifierFlags: [])
        #else
        field.coordinate(withNormalizedOffset: CGVector(dx: 0.97, dy: 0.5)).tap()
        let current = (field.value as? String) ?? ""
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: current.count))
        #endif
        field.typeText(text)
    }

    private func assertFits(_ app: XCUIApplication, _ identifiers: [String], panel: String?, _ moment: String) {
        let window = app.windows.firstMatch.frame
        let bounds = panel.map { element(app, $0).frame } ?? window
        for identifier in identifiers {
            let target = element(app, identifier)
            XCTAssertTrue(target.exists, "\(moment): \(identifier) is on screen")
            let frame = target.frame
            for (name, limit) in [("window", window), ("panel", bounds)] {
                XCTAssertGreaterThanOrEqual(frame.minX, limit.minX - Self.tolerance, "\(moment): \(identifier) starts left of the \(name)")
                XCTAssertLessThanOrEqual(frame.maxX, limit.maxX + Self.tolerance, "\(moment): \(identifier) ends right of the \(name)")
                XCTAssertGreaterThanOrEqual(frame.minY, limit.minY - Self.tolerance, "\(moment): \(identifier) starts above the \(name)")
                XCTAssertLessThanOrEqual(frame.maxY, limit.maxY + Self.tolerance, "\(moment): \(identifier) ends below the \(name)")
            }
        }
    }

    private var panelCreate: String? {
        #if os(macOS)
        "createBotSheet"
        #else
        nil
        #endif
    }

    private var panelRename: String? {
        #if os(macOS)
        "renameBotSheet"
        #else
        nil
        #endif
    }

    private func createStates(_ app: XCUIApplication, label: String) {
        openCreate(app)
        let field = element(app, "botNameField")
        app.buttons["botShape-round"].hit()
        app.buttons["botSwatch-ee0d8f"].hit()
        field.hit()
        field.typeText(Self.takenName)
        waitFor(element(app, "createBotError"), timeout: 10, "the taken name shows its error at once")
        XCTAssertFalse(app.buttons["createBotConfirm"].isEnabled, "Create dims while the name is taken")
        commitText(app)
        settle()
        assertFits(app, ["botNameField", "createBotError", "createBotConfirm"], panel: panelCreate, "create taken \(label)")
        shot(app, "create-taken-\(label)")
        app.buttons["botShape-spark"].hit()
        app.buttons["botSwatch-f58a06"].hit()
        replaceText(field, with: Self.filledName)
        waitGone(element(app, "createBotError"), timeout: 10, "the error leaves once the name changes")
        waitUntil(10, "create enables") { app.buttons["createBotConfirm"].isEnabled }
        commitText(app)
        settle()
        assertFits(app, ["botNameField", "createBotConfirm"], panel: panelCreate, "create filled \(label)")
        shot(app, "create-filled-\(label)")
        closeCreate(app)
    }

    private func renameStates(_ app: XCUIApplication, label: String) {
        openRename(app)
        let field = element(app, "renameBotField")
        replaceText(field, with: Self.reservedName)
        waitFor(element(app, "renameBotError"), timeout: 10, "the reserved name shows its error at once")
        settle()
        shot(app, "rename-reserved-keyboard-\(label)")
        commitText(app)
        XCTAssertFalse(app.buttons["renameBotSave"].isEnabled, "Save dims while the name is reserved")
        settle()
        assertFits(app, ["renameBotField", "renameBotError", "renameBotSave"], panel: panelRename, "rename reserved \(label)")
        shot(app, "rename-reserved-\(label)")
        #if os(macOS)
        app.buttons["renameBotCancel"].click()
        #else
        element(app, "renameBotClose").tap()
        #endif
        waitGone(element(app, "renameBotSheet"), timeout: 10, "rename closes")
    }

    private func tour(_ mode: AppearanceMode, extra: [String] = [], suffix: String = "", resize: CGSize? = nil) {
        let app = signedInApp(appearance: mode, extraArguments: extra)
        #if os(macOS)
        app.activate()
        if let resize { resizeWindow(app, to: resize) }
        #endif
        let label = "\(mode.rawValue)\(suffix)"
        createStates(app, label: label)
        renameStates(app, label: label)
        app.terminate()
    }

    #if os(macOS)
    private func resizeWindow(_ app: XCUIApplication, to target: CGSize) {
        let window = app.windows.firstMatch
        let corner = window.coordinate(withNormalizedOffset: CGVector(dx: 1, dy: 1)).withOffset(CGVector(dx: -1, dy: -1))
        let delta = CGVector(dx: target.width - window.frame.width, dy: target.height - window.frame.height)
        corner.press(forDuration: 0.3, thenDragTo: corner.withOffset(delta))
        let deadline = Date().addingTimeInterval(5)
        while Date() < deadline, abs(window.frame.width - target.width) > 8 || abs(window.frame.height - target.height) > 8 {
            Thread.sleep(forTimeInterval: 0.2)
        }
        Thread.sleep(forTimeInterval: 0.6)
        XCTAssertEqual(window.frame.width, target.width, accuracy: 8, "the window reached the narrowest width")
        XCTAssertEqual(window.frame.height, target.height, accuracy: 8, "the window reached the shortest height")
    }
    #endif

    func test1Light() throws { tour(.light) }

    func test2Dark() throws { tour(.dark) }

    func test3LargestTextLight() throws {
        #if os(iOS)
        tour(.light, extra: Self.accessibilityXXXL, suffix: "-ax5")
        #endif
    }

    func test4NarrowestWindow() throws {
        #if os(macOS)
        tour(.light, suffix: "-narrow", resize: CGSize(width: MacLayoutMetrics.windowMin, height: 592))
        #endif
    }
}
