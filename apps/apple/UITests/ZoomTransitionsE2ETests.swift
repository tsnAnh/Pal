#if os(iOS)
import PalDesign
import XCTest

@MainActor
class ZoomTransitionTestCase: E2ETestCase {
    static let settle: TimeInterval = 1.2

    func mark(_ label: String) {
        guard let directory = env.shotsDirectory else { return }
        let line = String(format: "%.3f %@\n", Date().timeIntervalSince1970, label)
        let url = URL(fileURLWithPath: directory).appendingPathComponent("markers.txt")
        try? FileManager.default.createDirectory(atPath: directory, withIntermediateDirectories: true)
        if let handle = try? FileHandle(forWritingTo: url) {
            handle.seekToEndOfFile()
            handle.write(Data(line.utf8))
            try? handle.close()
        } else {
            try? line.write(to: url, atomically: true, encoding: .utf8)
        }
    }

    func any(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier].firstMatch
    }

    func signedIn(_ mode: AppearanceMode, _ extra: [String] = []) -> XCUIApplication {
        let app = launch(extraArguments: ["-hermes-reset-preferences", "-\(AppearanceStore.defaultsKey)", mode.rawValue] + extra)
        signInIfNeeded(app)
        waitFor(roster(app), timeout: 30, "home")
        return app
    }

    func open(_ source: XCUIElement, _ label: String, until destination: XCUIElement) {
        waitFor(source, timeout: 30, "\(label) source")
        mark("\(label) open")
        source.tap()
        waitFor(destination, timeout: 20, "\(label) destination")
        settleAnimation()
    }

    func close(_ button: XCUIElement, _ label: String, back source: XCUIElement, gone destination: XCUIElement) {
        mark("\(label) close")
        button.tap()
        waitGone(destination, timeout: 15, "\(label) destination closes")
        waitFor(source, timeout: 15, "\(label) source is back")
        settleAnimation()
    }

    func edgeSwipeBack(_ app: XCUIApplication, _ label: String, back source: XCUIElement, gone destination: XCUIElement) {
        let window = app.windows.firstMatch
        let start = window.coordinate(withNormalizedOffset: CGVector(dx: 0.0, dy: 0.5))
        let end = window.coordinate(withNormalizedOffset: CGVector(dx: 0.85, dy: 0.5))
        mark("\(label) swipe back")
        start.press(forDuration: 0.05, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.05)
        waitGone(destination, timeout: 15, "\(label) destination leaves on the edge swipe")
        waitFor(source, timeout: 15, "\(label) source is back after the edge swipe")
        settleAnimation()
    }

    func swipeDown(_ app: XCUIApplication, _ label: String, back source: XCUIElement, gone destination: XCUIElement) {
        let window = app.windows.firstMatch
        let start = window.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.4))
        let end = window.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.95))
        mark("\(label) swipe down")
        start.press(forDuration: 0.05, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.05)
        waitGone(destination, timeout: 15, "\(label) destination leaves on the swipe down")
        waitFor(source, timeout: 15, "\(label) source is back after the swipe down")
        settleAnimation()
    }

    func settleAnimation() {
        let idle = expectation(description: "transition settles")
        idle.isInverted = true
        wait(for: [idle], timeout: Self.settle)
    }

    func back(_ app: XCUIApplication) -> XCUIElement {
        app.navigationBars.buttons.element(boundBy: 0)
    }
}

@MainActor
final class ZoomTransitionsE2ETests: ZoomTransitionTestCase {
    private let bot = "bot-alpha"

    func test1HomeRowZoomsIntoChatAndTitleZoomsIntoProfile() throws {
        for mode in [AppearanceMode.light, .dark] {
            let app = signedIn(mode)
            let row = app.buttons["botRow-\(bot)"]
            let chat = any(app, "chatScreen")
            open(row, "\(mode.rawValue) home row", until: chat)
            let title = any(app, "chatTitle")
            let profile = any(app, "botProfileScreen")
            open(title, "\(mode.rawValue) chat title", until: profile)
            shot(app, "zoom-profile-\(mode.rawValue)")
            close(back(app), "\(mode.rawValue) profile", back: title, gone: profile)
            open(title, "\(mode.rawValue) chat title again", until: profile)
            edgeSwipeBack(app, "\(mode.rawValue) profile", back: title, gone: profile)
            edgeSwipeBack(app, "\(mode.rawValue) chat", back: row, gone: chat)
            open(row, "\(mode.rawValue) home row again", until: chat)
            close(back(app), "\(mode.rawValue) chat", back: row, gone: chat)
            app.terminate()
        }
    }

    func test2ProfileAppRowZoomsIntoConnectApps() throws {
        let app = signedIn(.dark, ["-hermes-test-connector-details"])
        app.buttons["botRow-\(bot)"].tap()
        any(app, "chatTitle").tap()
        let appRow = any(app, "profileApp-connector:linear")
        for _ in 0..<8 where !(appRow.exists && appRow.isHittable) { app.swipeUp() }
        let details = any(app, "connectorDetails")
        open(appRow, "profile app row", until: details)
        shot(app, "zoom-profile-app-connect-apps")
        swipeDown(app, "connect apps", back: appRow, gone: details)
    }

    func test3RoomRowAndRoomTitleZoom() throws {
        let app = signedIn(.dark)
        let create = app.buttons["createRoomButton"]
        waitFor(create, timeout: 90, "New Group Chat needs the hosted room driver and two seatable bots")
        create.tap()
        let name = app.textFields["roomNameField"]
        waitFor(name, timeout: 10, "name field")
        name.tap()
        name.typeText("Zoom Crew\n")
        app.buttons["roomPick-bot-alpha"].tap()
        app.buttons["roomPick-bot-beta"].tap()
        app.buttons["roomCreateButton"].tap()
        let room = any(app, "roomScreen")
        waitFor(room, timeout: 60, "the new group chat opens")
        let title = app.buttons["roomTitle"]
        let details = any(app, "roomDetailsSheet")
        open(title, "room title", until: details)
        shot(app, "zoom-room-details")
        swipeDown(app, "room details", back: title, gone: details)
        back(app).tap()
        let row = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "roomRow-")).firstMatch
        waitGone(room, timeout: 15, "back home")
        open(row, "room row", until: room)
        edgeSwipeBack(app, "room", back: row, gone: room)
    }

    func test4HoldLiftsTheMessageIntoTheSystemMenu() throws {
        for mode in [AppearanceMode.light, .dark] {
            let app = signedIn(mode)
            openBot(app, "bot-beta")
            let text = "lift me \(mode.rawValue)"
            send(app, text)
            let bubble = bubbles(app, "userBubble", containing: text).firstMatch
            waitFor(bubble, timeout: 15, "user bubble")
            waitForReply(app, below: text)
            mark("\(mode.rawValue) lift press")
            bubble.press(forDuration: 1.5)
            let copy = app.descendants(matching: .any).matching(
                NSPredicate(format: "identifier == %@ OR (label == %@ AND elementType == %d)", "contextCopy", "Copy", XCUIElement.ElementType.button.rawValue)
            ).firstMatch
            waitFor(copy, timeout: 5, "copy in the lifted menu")
            settleAnimation()
            shot(app, "lift-menu-\(mode.rawValue)")
            mark("\(mode.rawValue) lift copy")
            copy.tap()
            waitGone(copy, timeout: 10, "menu closes after copy")
            XCTAssertTrue(bubble.exists, "the message stays in the transcript after the lift")
            app.terminate()
        }
    }
}

@MainActor
final class ZoomParityE2ETests: ZoomTransitionTestCase {
    override func setUp() async throws {
        let seed = ProcessInfo.processInfo.environment["HERMES_UITEST_SEED"] ?? ""
        try XCTSkipUnless(seed == "parity", "needs a gateway started with --seed parity and HERMES_UITEST_SEED=parity")
        try await super.setUp()
    }

    func test1PinnedCardZoomsIntoChat() throws {
        let app = signedIn(.light)
        let card = any(app, "pinnedHero").buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "botRow-")).firstMatch
        let chat = any(app, "chatScreen")
        open(card, "pinned card", until: chat)
        edgeSwipeBack(app, "pinned chat", back: card, gone: chat)
    }

    func test2ImageTileZoomsIntoTheViewerAndBack() throws {
        for mode in [AppearanceMode.dark, .light] {
            let app = signedIn(mode)
            openBot(app, "cho-ua")
            sendPhoto(app)
            let tile = lastImage(app)
            let viewer = any(app, "imageViewerImage")
            open(tile, "\(mode.rawValue) image tile", until: viewer)
            shot(app, "zoom-image-viewer-\(mode.rawValue)")
            close(any(app, "imageViewerClose"), "\(mode.rawValue) image viewer", back: tile, gone: viewer)
            open(lastImage(app), "\(mode.rawValue) image tile again", until: viewer)
            swipeDown(app, "\(mode.rawValue) image viewer", back: lastImage(app), gone: viewer)
            app.terminate()
        }
    }

    func test3ThreadLinkZoomsIntoTheThread() throws {
        let app = signedIn(.dark)
        openBot(app, "cho-ua")
        let link = app.buttons["botThreadLink"].firstMatch
        let chat = any(app, "chatScreen")
        for _ in 0..<8 where !(link.exists && link.isHittable) {
            chat.swipeDown(velocity: .slow)
            _ = link.waitForExistence(timeout: 1)
        }
        let thread = any(app, "threadScreen")
        open(link, "thread link", until: thread)
        shot(app, "zoom-thread")
        edgeSwipeBack(app, "thread", back: link, gone: thread)
    }

    private func lastImage(_ app: XCUIApplication) -> XCUIElement {
        let images = app.descendants(matching: .any).matching(identifier: "chatImage")
        return images.element(boundBy: max(images.count - 1, 0))
    }

    private func sendPhoto(_ app: XCUIApplication) {
        app.buttons["attachButton"].tap()
        waitFor(app.buttons["attachPhotos"], timeout: 10, "attach menu")
        app.buttons["attachPhotos"].tap()
        let photo = app.images.matching(NSPredicate(format: "label BEGINSWITH %@", "Photo,")).firstMatch
        waitFor(photo, timeout: 30, "photo library picker")
        photo.tap()
        let add = app.buttons["Add"]
        if add.waitForExistence(timeout: 5) { add.tap() }
        waitFor(any(app, "attachmentThumbnail"), timeout: 20, "thumbnail in the tray")
        waitGone(any(app, "attachmentUploading"), timeout: 60, "upload finishes")
        app.buttons["sendButton"].tap()
        waitFor(any(app, "chatImage"), timeout: 60, "sent image rendered")
        settleAnimation()
    }
}

@MainActor
final class ZoomMediaE2ETests: ZoomTransitionTestCase {
    override func setUp() async throws {
        let seed = ProcessInfo.processInfo.environment["HERMES_UITEST_SEED"] ?? ""
        try XCTSkipUnless(seed == "media", "needs a gateway started with --seed media and HERMES_UITEST_SEED=media")
        try await super.setUp()
    }

    func test1VideoTileZoomsIntoThePlayer() throws {
        let app = signedIn(.dark)
        openBot(app, "media-bot")
        let tile = app.descendants(matching: .any).matching(identifier: "chatMediaTile").firstMatch
        waitFor(tile, timeout: 30, "a video poster tile")
        waitGone(any(app, "chatMediaLoading"), timeout: 60, "poster loading placeholders settle")
        let player = any(app, "mediaViewer")
        open(tile, "video tile", until: player)
        shot(app, "zoom-video-player")
        close(any(app, "mediaViewerClose"), "video player", back: tile, gone: player)
        open(tile, "video tile again", until: player)
        swipeDown(app, "video player", back: tile, gone: player)
    }
}
#endif
