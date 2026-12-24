#if os(iOS)
import XCTest

@MainActor
final class ComposerTapFocusE2ETests: E2ETestCase {
    private func field(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)["composerField"]
    }

    private func draft(_ app: XCUIApplication) -> String {
        let value = field(app).value as? String ?? ""
        return value == field(app).placeholderValue ? "" : value
    }

    private func openChat() -> XCUIApplication {
        let app = launch(extraArguments: ["-hermes-reset-preferences"])
        signInIfNeeded(app)
        openBot(app, "bot-alpha")
        return app
    }

    private func tapComposer(_ app: XCUIApplication) {
        field(app).tap()
        waitFor(app.keyboards.firstMatch, timeout: 10, "a tap on the composer opens the keyboard")
        XCTAssertEqual(draft(app), "", "the composer starts empty")
    }

    func test1TappingTheComposerOpensTheKeyboardAndTypingShowsTheText() throws {
        let app = openChat()
        XCTAssertFalse(app.keyboards.firstMatch.exists, "the keyboard starts closed")
        shot(app, "composer-tap-0-before")
        tapComposer(app)
        let probe = "tap probe " + UUID().uuidString.prefix(6)
        app.typeText(probe)
        XCTAssertEqual(draft(app), probe, "the typed text shows in the composer")
        Thread.sleep(forTimeInterval: 1)
        shot(app, "composer-tap-1-keyboard")
        XCTAssertTrue(app.keyboards.firstMatch.exists, "the keyboard stays open while typing")
        app.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: probe.count))
        XCTAssertEqual(draft(app), "", "deleting the text empties the composer")
    }

    func test2SlashOpensTheSkillMenuAndSendDeliversTheText() throws {
        let app = openChat()
        tapComposer(app)
        app.typeText("/")
        waitFor(app.descendants(matching: .any)["slashPicker"], timeout: 10, "the skill menu opens on /")
        app.typeText(XCUIKeyboardKey.delete.rawValue)
        XCTAssertFalse(app.descendants(matching: .any)["slashPicker"].exists, "the skill menu closes with the slash")
        let probe = "send probe " + UUID().uuidString.prefix(6)
        app.typeText(probe)
        app.buttons["sendButton"].tap()
        waitFor(bubbles(app, "userBubble", containing: probe).firstMatch, timeout: 15, "the sent text appears as a message")
        XCTAssertEqual(draft(app), "", "the composer empties after send")
    }

    func test3TappingTheComposerHoldingASlashDraftOpensTheKeyboard() throws {
        let first = openChat()
        tapComposer(first)
        first.typeText("/")
        waitFor(first.descendants(matching: .any)["slashPicker"], timeout: 10, "the skill menu opens on /")
        first.terminate()
        let app = openChat()
        XCTAssertEqual(draft(app), "/", "the draft comes back")
        field(app).tap()
        waitFor(app.keyboards.firstMatch, timeout: 10, "a tap on the composer holding a draft opens the keyboard")
        Thread.sleep(forTimeInterval: 1)
        XCTAssertTrue(app.keyboards.firstMatch.exists, "the keyboard stays open after the tap")
        app.typeText("a")
        XCTAssertEqual(draft(app), "/a", "the keyboard edits the restored draft")
        app.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 2))
        XCTAssertEqual(draft(app), "", "the restored draft can be cleared")
    }

    func test4AtOpensTheBotMenuAndPickingATagInsertsIt() throws {
        let app = openChat()
        tapComposer(app)
        app.typeText("@")
        waitFor(app.descendants(matching: .any)["mentionPicker"], timeout: 10, "the bot menu opens on @")
        let row = app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'mentionItem-'")).firstMatch
        waitFor(row, timeout: 5, "the bot menu lists a bot")
        row.tap()
        XCTAssertFalse(app.descendants(matching: .any)["mentionPicker"].exists, "the bot menu closes after a pick")
        let tagged = draft(app)
        XCTAssertTrue(tagged.contains("Bot Beta"), "the picked bot is tagged in the composer: \(tagged)")
        app.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: tagged.count + 2))
        XCTAssertEqual(draft(app), "", "the tag can be removed")
    }

    private func recordedBlackBox(after start: Date) throws -> [String: Any] {
        let containers = URL(fileURLWithPath: NSHomeDirectory()).deletingLastPathComponent()
        let appContainer = try FileManager.default.contentsOfDirectory(at: containers, includingPropertiesForKeys: nil).first { directory in
            let metadata = directory.appendingPathComponent(".com.apple.mobile_container_manager.metadata.plist")
            let identifier = (NSDictionary(contentsOf: metadata)?["MCMMetadataIdentifier"] as? String)
            return identifier == "dev.tsnanh.pal"
        }
        let file = try XCTUnwrap(appContainer, "the app's data folder is found").appendingPathComponent("Library/Caches/pal-blackbox.json")
        let data = try Data(contentsOf: file)
        XCTAssertFalse(String(bytes: data, encoding: .utf8)?.contains("4417") ?? true, "the typed text is not in the recording")
        let recording = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any], "the recording is JSON")
        let capturedAt = try XCTUnwrap(recording["capturedAt"] as? Double, "the recording says when it was written")
        XCTAssertGreaterThanOrEqual(capturedAt, start.timeIntervalSince1970 - 1, "the recording was written by this run")
        return recording
    }

    private func recorded(_ recording: [String: Any], _ kind: String) -> [[String: Any]] {
        let entries = recording["entries"] as? [[String: Any]] ?? []
        return entries.compactMap { ($0["event"] as? [String: Any])?[kind] as? [String: Any] }
    }

    func test5TheTapAndTheKeyboardFocusAreInTheBlackBoxWhenTheAppLeavesTheForeground() throws {
        let start = Date()
        let app = openChat()
        tapComposer(app)
        app.typeText("made-up probe 4417")
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 3)
        app.activate()
        waitFor(field(app), timeout: 10, "the chat is back after the app returns")
        let recording = try recordedBlackBox(after: start)
        XCTAssertTrue(recorded(recording, "tap").contains { $0["input"] as? String == "composer" }, "the tap on the composer is recorded")
        XCTAssertTrue(recorded(recording, "focus").contains { $0["input"] as? String == "composer" }, "the composer gaining keyboard focus is recorded")
        let marks = (recording["marks"] as? [[String: Any]] ?? []).compactMap { $0["kind"] as? String }
        XCTAssertFalse(marks.contains("inputTapNoFocus"), "a tap that opened the keyboard is not marked: \(marks)")
    }
}
#endif
