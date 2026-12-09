#if os(macOS)
import PalDesign
import XCTest

@MainActor
final class MentionMenuE2ETests: E2ETestCase {
    private static let chatBot = "cho-dinh"
    private static let tagged = (id: "cho-ua", name: "Ad Creative")

    private func field(_ app: XCUIApplication) -> XCUIElement { app.descendants(matching: .any)["composerField"] }

    private func picker(_ app: XCUIApplication) -> XCUIElement { app.descendants(matching: .any)["mentionPicker"] }

    private func item(_ app: XCUIApplication, _ id: String) -> XCUIElement { app.descendants(matching: .any)["mentionItem-\(id)"] }

    private func capture(_ name: String) {
        XCTContext.runActivity(named: "capture \(name)") { _ in
            NSLog("mention-capture %@", name)
            Thread.sleep(forTimeInterval: 1.5)
        }
    }

    private func text(_ app: XCUIApplication) -> String {
        let value = field(app).value as? String ?? ""
        return value.hasPrefix("Message ") && value == field(app).placeholderValue ? "" : value
    }

    private func clear(_ app: XCUIApplication) {
        let composer = field(app)
        composer.hit()
        for _ in 0..<2 {
            app.typeKey("a", modifierFlags: .command)
            app.typeKey(.delete, modifierFlags: [])
            Thread.sleep(forTimeInterval: 1)
        }
    }

    private func firstItem(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'mentionItem-'")).firstMatch
    }

    private func selected(_ app: XCUIApplication) -> [String] {
        app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'mentionItem-'")).allElementsBoundByIndex
            .map { "\($0.identifier)=\($0.isSelected)" }
    }

    private func waitUntil(_ element: XCUIElement, _ predicate: String, _ message: String) {
        let met = XCTNSPredicateExpectation(predicate: NSPredicate(format: predicate), object: element)
        XCTAssertEqual(XCTWaiter().wait(for: [met], timeout: 3), .completed, message)
    }

    private func openChat(mode: AppearanceMode) -> XCUIApplication {
        let app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue])
        signInIfNeeded(app)
        openBot(app, Self.chatBot)
        return app
    }

    private func assertMenuHidesHandles(_ app: XCUIApplication) {
        let handles = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@ OR value CONTAINS %@", Self.tagged.id, Self.tagged.id))
        XCTAssertEqual(handles.count, handles.matching(identifier: "composerField").count, "the menu never shows a handle")
        XCTAssertEqual(item(app, Self.tagged.id).label, Self.tagged.name)
    }

    private func exerciseFiltering(_ app: XCUIApplication, mode: AppearanceMode) {
        clear(app)
        app.typeText("@")
        waitFor(picker(app), timeout: 10, "the menu opens on @")
        capture("mention-open-\(mode.rawValue)")
        app.typeText("ad")
        waitFor(item(app, Self.tagged.id), timeout: 10, "filter by name")
        waitGone(item(app, "upwork-hunter"), timeout: 10, "filter hides other bots")
        clear(app)
        app.typeText("@cho-ua")
        waitFor(item(app, Self.tagged.id), timeout: 10, "filter by handle")
        assertMenuHidesHandles(app)
        capture("mention-filter-handle-\(mode.rawValue)")
    }

    private func exerciseKeyboard(_ app: XCUIApplication) {
        clear(app)
        app.typeText("@")
        let first = firstItem(app)
        waitFor(first, timeout: 10, "menu reopens")
        XCTAssertTrue(first.isSelected, "first row starts selected")
        app.typeKey(.downArrow, modifierFlags: [])
        waitUntil(first, "isSelected == false", "down moves the selection: \(selected(app))")
        app.typeKey(.upArrow, modifierFlags: [])
        waitUntil(first, "isSelected == true", "up moves it back: \(selected(app))")
        app.typeKey(.escape, modifierFlags: [])
        waitGone(picker(app), timeout: 5, "escape closes the menu")
        XCTAssertEqual(text(app), "@", "escape keeps the typed text")

        clear(app)
        app.typeText("@")
        waitFor(firstItem(app), timeout: 10, "menu reopens after escape and a cleared draft")
        let name = firstItem(app).label
        app.typeKey(.tab, modifierFlags: [])
        XCTAssertEqual(text(app), "\(name) ", "tab inserts the display name")
        waitGone(picker(app), timeout: 5, "picking closes the menu")
        app.typeKey(.delete, modifierFlags: [])
        XCTAssertEqual(text(app), "", "backspace removes the whole mention")

        app.typeText("@")
        waitFor(firstItem(app), timeout: 10, "menu reopens for enter")
        app.typeKey(.return, modifierFlags: [])
        XCTAssertEqual(text(app), "\(name) ", "enter inserts the display name")
    }

    private func exerciseTriggerPositions(_ app: XCUIApplication) {
        clear(app)
        app.typeText("hello world")
        for _ in 0..<5 { app.typeKey(.leftArrow, modifierFlags: []) }
        app.typeText("@")
        waitFor(picker(app), timeout: 10, "the menu opens inside non-empty text")
        app.typeKey(.escape, modifierFlags: [])
        clear(app)
        app.typeText("a@b")
        waitGone(picker(app), timeout: 5, "no menu after a non-space character")
    }

    private func exerciseOtherPaths(_ app: XCUIApplication) {
        clear(app)
        app.typeText("@zzzz")
        waitFor(app.descendants(matching: .any)["mentionPickerEmpty"], timeout: 10, "no match shows the empty state")
        clear(app)
        app.typeText("@file:")
        waitFor(app.descendants(matching: .any)["fileRefPicker"], timeout: 10, "the file picker still opens for @file:")
        waitGone(picker(app), timeout: 5, "the bot menu stays closed for @file:")
        clear(app)
        app.typeText("@mark")
        let row = item(app, "market-researcher")
        waitFor(row, timeout: 10, "filter by word start")
        row.hit()
        XCTAssertEqual(text(app), "Market Researcher ", "tapping a row tags it")
        clear(app)
    }

    private func exerciseSend(_ app: XCUIApplication, mode: AppearanceMode) {
        clear(app)
        app.typeText("ping @ad")
        waitFor(item(app, Self.tagged.id), timeout: 10, "menu after a word")
        app.typeKey(.return, modifierFlags: [])
        app.typeText("status \(mode.rawValue)")
        XCTAssertEqual(text(app), "ping \(Self.tagged.name) status \(mode.rawValue)")
        capture("mention-inserted-\(mode.rawValue)")
        app.buttons["sendButton"].hit()
        let bubble = bubbles(app, "userBubble", containing: "status \(mode.rawValue)").firstMatch
        waitFor(bubble, timeout: 15, "sent bubble")
        XCTAssertTrue(bubble.label.contains(Self.tagged.name), bubble.label)
        XCTAssertFalse(bubble.label.contains(Self.tagged.id), "the bubble shows the display name only: \(bubble.label)")
        waitFor(app.descendants(matching: .any)["mentionNotice-\(Self.tagged.id)"], timeout: 30, "the tagged bot joined the chat")
        capture("mention-sent-\(mode.rawValue)")
    }

    func test1MentionMenuInLightAndDark() throws {
        let signIn = launch(resetCredentials: true)
        signInIfNeeded(signIn)
        signIn.terminate()
        for mode in [AppearanceMode.light, .dark] {
            let app = openChat(mode: mode)
            exerciseFiltering(app, mode: mode)
            exerciseKeyboard(app)
            exerciseTriggerPositions(app)
            exerciseOtherPaths(app)
            exerciseSend(app, mode: mode)
            app.terminate()
        }
    }
}
#endif
