import XCTest

@MainActor
final class ComposerWrapE2ETests: E2ETestCase {
    private func field(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)["composerField"]
    }

    func test1LongTextWrapsAndTheComposerGrowsThenStopsAtItsMaximum() throws {
        let app = launch(extraArguments: ["-hermes-reset-preferences"])
        signInIfNeeded(app)
        openBot(app, "bot-alpha")
        let composer = field(app)
        composer.hit()
        #if os(macOS)
        app.typeKey("a", modifierFlags: .command)
        app.typeKey(.delete, modifierFlags: [])
        #endif
        let oneLine = composer.frame.height
        let width = composer.frame.width
        let sentence = "đây là một đoạn văn rất dài không có xuống dòng để kiểm tra việc ngắt dòng tự động trong khung soạn tin nhắn "
        composer.typeText(String(repeating: sentence, count: 3))
        let grown = composer.frame.height
        #if os(iOS)
        shot(app, "composer-wrapped-3-lines")
        #endif
        XCTAssertGreaterThan(grown, oneLine * 2, "wrapped text grows the composer past two lines (one line \(oneLine), now \(grown))")
        XCTAssertEqual(composer.frame.width, width, accuracy: 1, "the composer keeps its width instead of widening to the text")
        composer.typeText(String(repeating: sentence, count: 8))
        let capped = composer.frame.height
        #if os(iOS)
        shot(app, "composer-wrapped-capped")
        #endif
        composer.typeText(String(repeating: sentence, count: 4))
        XCTAssertEqual(composer.frame.height, capped, accuracy: 1, "the composer stops growing at its maximum height")
        XCTAssertLessThan(capped, oneLine * 7, "the maximum is five lines, not the whole text")
        app.buttons["sendButton"].hit()
        waitFor(bubbles(app, "userBubble", containing: "đây là một đoạn văn").firstMatch, timeout: 15, "the long message is sent")
    }
}
