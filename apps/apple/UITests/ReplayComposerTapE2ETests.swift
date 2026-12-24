#if os(iOS)
import XCTest

@MainActor
final class ReplayComposerTapE2ETests: E2ETestCase {
    private static let verdictPrefix = "REPLAY-RED"

    private func replayCheck(_ condition: Bool, _ message: String, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(condition, "\(Self.verdictPrefix) \(message)", file: file, line: line)
    }

    func test1TapOnComposerOpensKeyboardAndTypedWordShows() throws {
        let app = launch(extraArguments: ["-hermes-reset-preferences"])
        signInIfNeeded(app)
        openBot(app, "bot-alpha")
        let composer = app.descendants(matching: .any)["composerField"]
        XCTAssertFalse(app.keyboards.firstMatch.exists, "the keyboard starts closed")
        shot(app, "replay-tap-0-before")

        composer.tap()
        let keyboardOpened = app.keyboards.firstMatch.waitForExistence(timeout: 10)
        shot(app, "replay-tap-1-after")
        replayCheck(keyboardOpened, "a tap on the composer did not open the keyboard")
        let focused = composer.value(forKey: "hasKeyboardFocus") as? Bool ?? false
        replayCheck(focused, "the composer did not become the first responder")

        let word = "quillfern"
        app.typeText(word)
        let shown = composer.value as? String ?? ""
        replayCheck(shown == word, "the typed word did not appear in the composer")
        shot(app, "replay-tap-2-typed")
    }
}
#endif
