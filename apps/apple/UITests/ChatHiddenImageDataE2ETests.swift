import XCTest

@MainActor
final class ChatHiddenImageDataE2ETests: E2ETestCase {
    func testImageDataTheAppCannotDrawIsNotPrintedInTheBubble() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        let data = String(repeating: "QUJDREVGR0g", count: 30)
        send(app, "keep-this-7731 data:image/png;base64,\(data)glued note")
        waitFor(bubbles(app, "userBubble", containing: "keep-this-7731").firstMatch, timeout: 15, "user bubble")
        waitFor(app.descendants(matching: .any)["chatImageFailed"], timeout: 30, "failed image placeholder")
        XCTAssertEqual(bubbles(app, "userBubble", containing: "base64").count, 0, "image data is not text")
        XCTAssertEqual(bubbles(app, "userBubble", containing: "QUJDREVGR0g").count, 0, "no part of the data is text")
        XCTAssertEqual(bubbles(app, "userBubble", containing: "glued note").count, 0, "text glued to the data is hidden")
        shot(app, "hidden-image-data")
    }
}
