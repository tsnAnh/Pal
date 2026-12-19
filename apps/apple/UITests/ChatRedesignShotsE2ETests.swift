import PalDesign
import XCTest

@MainActor
final class ChatRedesignShotsE2ETests: E2ETestCase {
    private static let accessibilityXXXL = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]

    private func open(_ mode: AppearanceMode, bot: String, extra: [String] = []) -> XCUIApplication {
        let app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue] + extra)
        signInIfNeeded(app)
        openBot(app, bot)
        return app
    }

    private func element(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier].firstMatch
    }

    private func settle() { Thread.sleep(forTimeInterval: 1.5) }

    private func dismissKeyboard(_ app: XCUIApplication) {
        #if os(iOS)
        let chat = element(app, "chatScreen")
        chat.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.4))
            .press(forDuration: 0.1, thenDragTo: chat.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.95)))
        #endif
        let latest = app.buttons["scrollToBottomButton"]
        if latest.waitForExistence(timeout: 2) { latest.tap() }
    }

    private func greet(_ app: XCUIApplication, label: String) {
        let hello = "Hello there \(label)"
        send(app, hello)
        _ = waitForReply(app, below: hello, timeout: 60)
        dismissKeyboard(app)
        waitFor(element(app, "chatRunHeader"), timeout: 30, "a bot run opens with the avatar and name header")
    }

    private func longChat(_ app: XCUIApplication, label: String) {
        greet(app, label: label)
        settle()
        shot(app, "chat-\(label)-seeded")
        #if os(iOS)
        attachPhoto(app)
        waitGone(element(app, "attachmentUploading"), timeout: 60, "upload finishes")
        send(app, "Here is the photo \(label)")
        _ = waitForReply(app, below: "Here is the photo \(label)", timeout: 60)
        dismissKeyboard(app)
        settle()
        shot(app, "chat-\(label)-image")
        #endif
        let marker = "STREAM-LONG-MARKDOWN \(label)"
        send(app, marker)
        waitFor(bubbles(app, "assistantBubble", containing: "Subsystem 14").firstMatch, timeout: 120, "the long markdown reply finishes")
        waitGone(element(app, "assistantBubble-streaming"), timeout: 60, "the turn ends")
        dismissKeyboard(app)
        settle()
        shot(app, "chat-\(label)-markdown")
        #if os(iOS)
        element(app, "chatScreen").swipeDown(velocity: .slow)
        #else
        element(app, "chatScreen").scroll(byDeltaX: 0, deltaY: 400)
        #endif
        settle()
        shot(app, "chat-\(label)-markdown-scrolled")
        send(app, "TOOLCALL \(label)")
        waitFor(element(app, "workingStatus"), timeout: 60, "tool activity row")
        dismissKeyboard(app)
        shot(app, "chat-\(label)-tool")
        waitGone(element(app, "assistantBubble-streaming"), timeout: 90, "tool turn completes")
        settle()
        shot(app, "chat-\(label)-after-tool")
    }

    private func attachPhoto(_ app: XCUIApplication) {
        app.buttons["attachButton"].tap()
        waitFor(app.buttons["attachPhotos"], timeout: 10, "attach menu")
        app.buttons["attachPhotos"].tap()
        let photo = app.images.matching(NSPredicate(format: "label BEGINSWITH %@", "Photo,")).firstMatch
        waitFor(photo, timeout: 30, "photo library picker")
        photo.tap()
        let add = app.buttons["Add"]
        if add.waitForExistence(timeout: 5) { add.tap() }
        waitFor(element(app, "attachmentThumbnail"), timeout: 20, "thumbnail in the tray")
    }

    func test0LongChatDefaultSize() throws {
        for mode in [AppearanceMode.light, .dark] {
            let app = open(mode, bot: "default")
            longChat(app, label: "\(mode.rawValue)-default")
            app.terminate()
        }
    }

    func test1LongChatLargestText() throws {
        #if os(iOS)
        for mode in [AppearanceMode.light, .dark] {
            let app = open(mode, bot: "default", extra: Self.accessibilityXXXL)
            if !element(app, "chatRunHeader").waitForExistence(timeout: 20) {
                send(app, "Hello there \(mode.rawValue)-ax5")
                dismissKeyboard(app)
            }
            waitFor(element(app, "chatRunHeader"), timeout: 60, "run header at AX5")
            settle()
            shot(app, "chat-\(mode.rawValue)-ax5-seeded")
            let field = element(app, "composerField")
            field.hit()
            field.typeText("A draft long enough to wrap onto more than one line at the largest text size")
            settle()
            shot(app, "chat-\(mode.rawValue)-ax5-composer-text")
            app.terminate()
        }
        #endif
    }

    func test2EmptyChat() throws {
        for mode in [AppearanceMode.light, .dark] {
            let app = open(mode, bot: "bot-beta")
            settle()
            shot(app, "chat-\(mode.rawValue)-empty")
            app.terminate()
        }
    }

    func test3OfflineCardLight() throws {
        try offlineCard(.light)
    }

    func test4OfflineCardDark() throws {
        try offlineCard(.dark)
    }

    private func offlineCard(_ mode: AppearanceMode) throws {
        let app = open(mode, bot: "bot-alpha")
        let marker = "Anything new before I go offline?"
        send(app, marker)
        _ = waitForReply(app, below: marker, timeout: 60)
        dismissKeyboard(app)
        try control("kill-gateway")
        waitFor(element(app, "reconnectingIndicator"), timeout: 30, "offline card")
        settle()
        shot(app, "chat-\(mode.rawValue)-offline")
        try control("start-gateway")
        waitGone(element(app, "reconnectingIndicator"), timeout: 60, "the card leaves once the chat reconnects")
    }
}
