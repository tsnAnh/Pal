import XCTest

@MainActor
final class SlashMenuE2ETests: E2ETestCase {
    private static let tolerance: CGFloat = 1

    private func any(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier]
    }

    private func rows(_ app: XCUIApplication) -> [XCUIElement] {
        app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH %@", "slashItem-")).allElementsBoundByIndex
    }

    private func draft(_ app: XCUIApplication) -> String {
        let value = any(app, "composerField").value as? String ?? ""
        return value.hasPrefix("Message") ? "" : value
    }

    private func openChatWithTranscript() -> XCUIApplication {
        let app = launch(extraArguments: ["-hermes-reset-preferences"])
        signInIfNeeded(app)
        openBot(app, "bot-alpha")
        clearDraft(app)
        let probe = "slash probe " + UUID().uuidString.prefix(6)
        send(app, probe)
        waitFor(bubbles(app, "userBubble", containing: probe).firstMatch, timeout: 15, "the sent message appears")
        waitForReply(app, below: probe)
        return app
    }

    private func clearDraft(_ app: XCUIApplication) {
        let leftover = draft(app)
        guard !leftover.isEmpty else { return }
        let field = any(app, "composerField")
        field.hit()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: leftover.count + 2))
        any(app, "slashPicker").exists ? XCTFail("the menu closes with the draft") : ()
    }

    private func transcriptFrames(_ app: XCUIApplication) -> [String: CGRect] {
        var frames: [String: CGRect] = ["composer": any(app, "composerField").frame, "chatScreen": any(app, "chatScreen").frame]
        for identifier in ["userBubble", "assistantBubble"] {
            for (index, element) in app.descendants(matching: .any).matching(identifier: identifier).allElementsBoundByIndex.enumerated() where element.exists {
                frames["\(identifier)-\(index)"] = element.frame
            }
        }
        return frames
    }

    private func typeSlash(_ app: XCUIApplication, _ text: String = "/") {
        let field = any(app, "composerField")
        field.hit()
        field.typeText(text)
    }

    @discardableResult
    private func openMenu(_ app: XCUIApplication, typing text: String) -> [XCUIElement] {
        typeSlash(app, text)
        waitFor(any(app, "slashPicker"), timeout: 10, "the menu opens on \(text)")
        let list = rows(app)
        XCTAssertFalse(list.isEmpty, "the menu lists skills for \(text)")
        return list
    }

    func test1TheMenuPaintsAtOnceFloatsAboveTheComposerAndLeavesTheTranscriptStill() throws {
        let app = openChatWithTranscript()
        let before = transcriptFrames(app)
        shot(app, "slash-0-closed")
        let started = Date()
        typeSlash(app)
        let picker = any(app, "slashPicker")
        let presentImmediately = picker.exists
        let paintedAfter = Date().timeIntervalSince(started)
        let seconds = String(format: "%.3f", paintedAfter)
        print("SLASH-TIMING menu present at the first query after the keystroke returned: \(presentImmediately), \(seconds) s with the keystroke call")
        XCTAssertTrue(presentImmediately, "the menu is already there when the keystroke returns, no fetch wait")
        Thread.sleep(forTimeInterval: 0.5)
        shot(app, "slash-1-bare")
        let window = app.windows.firstMatch.frame
        let composer = any(app, "composerField").frame
        print("SLASH-FRAMES window \(window) picker \(picker.frame) composerField \(composer) sendButton \(app.buttons["sendButton"].frame)")
        XCTAssertGreaterThanOrEqual(picker.frame.minY, window.minY, "the menu is not clipped above the window")
        XCTAssertLessThanOrEqual(picker.frame.maxY, composer.minY + Self.tolerance, "the menu sits above the composer")
        XCTAssertGreaterThanOrEqual(picker.frame.minX, window.minX - Self.tolerance, "the menu is inside the window on the left")
        XCTAssertLessThanOrEqual(picker.frame.maxX, window.maxX + Self.tolerance, "the menu is inside the window on the right")
        let after = transcriptFrames(app)
        for (name, frame) in before {
            guard let moved = after[name] else {
                XCTFail("\(name) vanished while the menu was open")
                continue
            }
            XCTAssertEqual(moved.minY, frame.minY, accuracy: Self.tolerance, "\(name) did not move vertically")
            XCTAssertEqual(moved.height, frame.height, accuracy: Self.tolerance, "\(name) kept its height")
        }
    }

    func test2FilteringShowsMatchesAndTheEmptyState() throws {
        let app = openChatWithTranscript()
        typeSlash(app, "/")
        waitFor(any(app, "slashPicker"), timeout: 10, "the menu opens on /")
        let bare = rows(app).count
        print("SLASH-ROWS bare / lists \(bare) rows")
        shot(app, "slash-2-bare-list")
        any(app, "composerField").typeText("a")
        Thread.sleep(forTimeInterval: 0.6)
        let filtered = rows(app).count
        print("SLASH-ROWS /a lists \(filtered) rows")
        shot(app, "slash-3-filtered")
        XCTAssertGreaterThan(filtered, 0, "/a matches a skill")
        any(app, "composerField").typeText("zzqq")
        waitFor(any(app, "slashPickerEmpty"), timeout: 5, "the empty state appears for a name no skill has")
        XCTAssertTrue(rows(app).isEmpty, "no rows with the empty state")
        shot(app, "slash-4-empty")
    }

    func test3UpDownEnterTabAndEscapeDriveTheMenu() throws {
        #if os(iOS)
        if UIDevice.current.userInterfaceIdiom == .phone { throw XCTSkip("hardware keys are Mac and iPad") }
        #endif
        let app = openChatWithTranscript()
        let list = openMenu(app, typing: "/")
        try XCTSkipIf(list.count < 2, "needs two skills to move between")
        let selected = { self.rows(app).firstIndex { $0.isSelected } }
        XCTAssertEqual(selected(), 0, "the first skill is highlighted")
        app.typeKey(.downArrow, modifierFlags: [])
        Thread.sleep(forTimeInterval: 0.3)
        XCTAssertEqual(selected(), 1, "Down moves the highlight to the second skill")
        shot(app, "slash-5-down")
        app.typeKey(.upArrow, modifierFlags: [])
        Thread.sleep(forTimeInterval: 0.3)
        XCTAssertEqual(selected(), 0, "Up moves it back")
        app.typeKey(.tab, modifierFlags: [])
        Thread.sleep(forTimeInterval: 0.4)
        let completed = draft(app)
        print("SLASH-KEYS Tab left the draft as \(completed)")
        XCTAssertTrue(completed.hasPrefix("/skill:"), "Tab completes toward the highlighted skill: \(completed)")
        shot(app, "slash-6-tab")
        #if os(macOS)
        app.typeKey(.escape, modifierFlags: [])
        Thread.sleep(forTimeInterval: 1)
        shot(app, "slash-7-escape")
        XCTAssertFalse(any(app, "slashPicker").exists, "Esc closes the menu")
        XCTAssertEqual(draft(app), completed, "Esc keeps the draft")
        app.typeKey("a", modifierFlags: .command)
        app.typeKey(.delete, modifierFlags: [])
        openMenu(app, typing: "/")
        app.typeKey(.downArrow, modifierFlags: [])
        Thread.sleep(forTimeInterval: 0.3)
        let target = rows(app)[1].identifier.replacingOccurrences(of: "slashItem-/", with: "")
        app.typeKey(.return, modifierFlags: [])
        Thread.sleep(forTimeInterval: 0.4)
        print("SLASH-KEYS Enter left the draft as \(draft(app))")
        XCTAssertEqual(draft(app), "/skill:\(target) ", "Enter inserts the highlighted skill")
        XCTAssertFalse(any(app, "slashPicker").exists, "Enter closes the menu")
        shot(app, "slash-8-enter")
        #endif
    }

    func test4TappingARowInsertsItAndClosesTheMenu() throws {
        let app = openChatWithTranscript()
        let list = openMenu(app, typing: "/")
        let target = list[0].identifier.replacingOccurrences(of: "slashItem-/", with: "")
        list[0].hit()
        Thread.sleep(forTimeInterval: 0.4)
        shot(app, "slash-9-tap")
        print("SLASH-TAP draft after tap \(draft(app)) picker present \(any(app, "slashPicker").exists)")
        XCTAssertEqual(draft(app), "/skill:\(target) ", "a tap inserts the skill")
        XCTAssertFalse(any(app, "slashPicker").exists, "a tap closes the menu")
    }

    func test5TheDescriptionCardAppearsAfterTheHoldOrHover() throws {
        let app = openChatWithTranscript()
        let list = openMenu(app, typing: "/")
        let card = any(app, "slashDetail")
        XCTAssertFalse(card.exists, "no card before the pointer or finger settles")
        #if os(macOS)
        app.activate()
        Thread.sleep(forTimeInterval: 1)
        list[2].coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.9)).hover()
        Thread.sleep(forTimeInterval: 0.4)
        list[2].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).hover()
        let hoverReturned = Date()
        let early = card.exists
        let deadline = Date().addingTimeInterval(3)
        while !card.exists, Date() < deadline { Thread.sleep(forTimeInterval: 0.02) }
        let delay = Date().timeIntervalSince(hoverReturned)
        print("SLASH-CARD hover card present=\(card.exists) \(String(format: "%.3f", delay)) s after hover returned, present immediately=\(early)")
        shot(app, "slash-10-hover-card")
        print("SLASH-CARD values \(rows(app).map { $0.value }) row \(list[0].frame) picker \(any(app, "slashPicker").frame) card \(card.frame)")
        XCTAssertTrue(card.exists, "hovering a row opens the description card")
        any(app, "composerField").coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).hover()
        waitGone(card, timeout: 3, "the card closes when the pointer leaves")
        #else
        let pressStart = Date()
        list[0].press(forDuration: 0.8)
        let appeared = card.waitForExistence(timeout: 2)
        shot(app, "slash-10-long-press-card")
        print("SLASH-CARD long-press card present=\(appeared) \(String(format: "%.3f", Date().timeIntervalSince(pressStart))) s after the press began")
        XCTAssertTrue(appeared, "a long press opens the description card")
        any(app, "slashPicker").swipeUp()
        waitGone(card, timeout: 3, "scrolling closes the card")
        shot(app, "slash-11-card-closed")
        #endif
    }

    func test6OnAPhoneTheRowsTakeTwoLines() throws {
        #if os(iOS)
        try XCTSkipUnless(UIDevice.current.userInterfaceIdiom == .phone, "two-line rows are the compact layout")
        let app = openChatWithTranscript()
        let list = openMenu(app, typing: "/")
        for row in list.prefix(3) {
            XCTAssertGreaterThanOrEqual(row.frame.height, 52 - Self.tolerance, "a compact row is at least 52 pt tall")
            print("SLASH-ROW \(row.identifier) height \(row.frame.height) label \(row.label)")
        }
        shot(app, "slash-12-phone-rows")
        #else
        throw XCTSkip("two-line rows are the iPhone layout")
        #endif
    }

    func test7TheMenuOpensAfterTextAndPickingKeepsTheRest() throws {
        let app = openChatWithTranscript()
        let field = any(app, "composerField")
        field.hit()
        field.typeText("fix this")
        XCTAssertFalse(any(app, "slashPicker").exists, "no menu without a slash")
        field.typeText("/")
        XCTAssertFalse(any(app, "slashPicker").exists, "a slash right after text is not a skill trigger")
        field.typeText(" /")
        waitFor(any(app, "slashPicker"), timeout: 10, "the menu opens on a slash after a space in a non-empty composer")
        let target = rows(app)[0].identifier.replacingOccurrences(of: "slashItem-/", with: "")
        rows(app)[0].hit()
        Thread.sleep(forTimeInterval: 0.4)
        XCTAssertEqual(draft(app), "fix this/ /skill:\(target) ", "the skill lands at the cursor and the text before stays")
        XCTAssertFalse(any(app, "slashPicker").exists, "picking closes the menu")
        #if os(macOS)
        field.typeText("tail")
        for _ in 0..<5 { app.typeKey(.leftArrow, modifierFlags: []) }
        field.typeText(" /")
        waitFor(any(app, "slashPicker"), timeout: 10, "the menu opens mid-text")
        app.typeKey(.escape, modifierFlags: [])
        Thread.sleep(forTimeInterval: 0.4)
        XCTAssertFalse(any(app, "slashPicker").exists, "Esc closes the menu")
        XCTAssertEqual(draft(app), "fix this/ /skill:\(target) / tail", "Esc leaves the text as typed")
        #endif
    }
}
