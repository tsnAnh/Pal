#if os(macOS)
import PalDesign
import XCTest

@MainActor
final class MacShellE2ETests: BotProfileTestCase {
    private func collapsedSidebar(_ app: XCUIApplication) -> XCUIElement { element(app, "sidebarCollapsed") }
    private func expandedSidebar(_ app: XCUIApplication) -> XCUIElement { element(app, "sidebarExpanded") }

    private func botRows(_ app: XCUIApplication) -> [XCUIElement] {
        let rows = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "botRow-")).allElementsBoundByIndex
        return rows.sorted { $0.frame.minY < $1.frame.minY }
    }

    private func ensureExpandedSidebar(_ app: XCUIApplication) {
        if collapsedSidebar(app).exists {
            app.typeKey("b", modifierFlags: .command)
            waitFor(expandedSidebar(app), timeout: 10, "expanded sidebar")
        }
    }

    func test1SidebarHidesWithCommandBAndPersistsAfterRelaunch() throws {
        var app = signedInApp()
        ensureExpandedSidebar(app)
        app.typeKey("b", modifierFlags: .command)
        waitFor(collapsedSidebar(app), timeout: 10, "window controls after Command-B")
        waitGone(expandedSidebar(app), timeout: 10, "sidebar hidden")
        XCTAssertTrue(element(app, "sidebarToggle").exists, "the toolbar offers the sidebar toggle")

        app.terminate()
        app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", AppearanceMode.dark.rawValue])
        waitFor(collapsedSidebar(app), timeout: 30, "sidebar still hidden after relaunch")
        XCTAssertFalse(expandedSidebar(app).exists)

        element(app, "sidebarToggle").hit()
        waitFor(expandedSidebar(app), timeout: 10, "sidebar restored by the toolbar toggle")
        waitGone(collapsedSidebar(app), timeout: 10, "window controls gone once the sidebar docks")
    }

    func test2DetailsShortcutOpensInspectorWithNameAndRoutines() throws {
        let app = signedInApp()
        ensureExpandedSidebar(app)
        openBot(app, "bot-alpha")
        hideDetailsIfShown(app)
        app.typeKey("i", modifierFlags: [.command, .shift])
        waitFor(element(app, "botProfileScreen"), timeout: 15, "inspector")
        let name = element(app, "profileName")
        waitFor(name, timeout: 15, "inspector name")
        XCTAssertTrue(name.label.contains("Bot Alpha"), name.label)
        waitFor(element(app, "inspectorRoutines"), timeout: 15, "routines section")
        waitFor(inspectorLibraryTab(app), timeout: 5, "library tab")
        app.typeKey("i", modifierFlags: [.command, .shift])
        waitGone(element(app, "botProfileScreen"), timeout: 10, "inspector closes with the same shortcut")
        let toggle = element(app, "detailsToggle")
        toggle.hit()
        waitFor(element(app, "botProfileScreen"), timeout: 10, "the toolbar toggle opens the details pane")
        XCTAssertEqual(element(app, "botProfileScreen").frame.width, MacLayoutMetrics.inspectorWidth, accuracy: 1, "toggle opens a 320 pane")
        toggle.hit()
        waitGone(element(app, "botProfileScreen"), timeout: 10, "the toolbar toggle closes the details pane")
        element(app, "chatTitle").hit()
        waitFor(element(app, "botProfileScreen"), timeout: 10, "the chat title opens the details pane")
        XCTAssertEqual(element(app, "botProfileScreen").frame.width, MacLayoutMetrics.inspectorWidth, accuracy: 1, "title opens the same 320 pane")
        app.typeKey("i", modifierFlags: [.command, .shift])
        waitGone(element(app, "botProfileScreen"), timeout: 10, "the shortcut closes the profile")
    }

    func test3CommandNumberSelectsThatBot() throws {
        let app = signedInApp()
        ensureExpandedSidebar(app)
        let rows = botRows(app)
        XCTAssertGreaterThanOrEqual(rows.count, 2, "the sandbox roster has at least two bots")
        let second = rows[1].label.components(separatedBy: ",").first ?? ""
        app.typeKey("2", modifierFlags: .command)
        let title = element(app, "chatTitle")
        waitFor(title, timeout: 20, "chat title after Command-2")
        XCTAssertEqual(title.label, second)
        let first = rows[0].label.components(separatedBy: ",").first ?? ""
        app.typeKey("1", modifierFlags: .command)
        waitUntil(10, "Command-1 selects the first bot") { title.exists && title.label == first }
        app.typeKey(.downArrow, modifierFlags: .option)
        waitUntil(10, "Option-Down selects the next bot") { title.exists && title.label == second }
    }

    func test4ShortcutsSheetOpensWithSlashAndCloses() throws {
        let app = signedInApp()
        app.typeKey("/", modifierFlags: .command)
        waitFor(element(app, "shortcutsSheet"), timeout: 10, "shortcuts sheet")
        waitFor(app.staticTexts["Keyboard shortcuts"], timeout: 5, "sheet title")
        waitFor(element(app, "shortcut-compactSidebar"), timeout: 5, "sidebar row")
        app.buttons["shortcutsClose"].hit()
        waitGone(element(app, "shortcutsSheet"), timeout: 10, "sheet closes")
    }

    func test5ReturnSendsAndShiftReturnInsertsNewline() throws {
        let app = signedInApp()
        openBot(app, "bot-beta")
        let field = element(app, "composerField")
        field.hit()
        field.typeText("line one")
        app.typeKey(.return, modifierFlags: .shift)
        field.typeText("line two")
        XCTAssertTrue((field.value as? String ?? "").contains("\n"), "shift-return inserts a newline")
        app.typeKey(.return, modifierFlags: [])
        waitFor(bubbles(app, "userBubble", containing: "line one").firstMatch, timeout: 15, "return sends")
    }

    func test5aFirstReturnInFreshChatSendsTypedTextOnce() throws {
        let app = signedInApp()
        openBot(app, "bot-beta")
        let field = element(app, "composerField")
        let first = "first-return " + UUID().uuidString.prefix(6)
        let second = "second-return " + UUID().uuidString.prefix(6)

        field.hit()
        field.typeText(first)
        app.typeKey(.return, modifierFlags: [])
        waitFor(bubbles(app, "userBubble", containing: first).firstMatch, timeout: 10, "the first Return in a fresh chat sends the typed text")
        XCTAssertEqual(field.value as? String ?? "", "", "the composer clears after the send")
        waitForReply(app, below: first)

        field.typeText(second)
        app.typeKey(.return, modifierFlags: [])
        waitFor(bubbles(app, "userBubble", containing: second).firstMatch, timeout: 10, "the second Return sends the next text")
        XCTAssertEqual(field.value as? String ?? "", "", "the composer clears after the second send")
        waitForReply(app, below: second)

        XCTAssertEqual(bubbles(app, "userBubble", containing: first).count, 1, "the first text is sent once")
        XCTAssertEqual(bubbles(app, "userBubble", containing: second).count, 1, "the second text is sent once")
    }

    func test6WindowShotsInBothAppearances() throws {
        for mode in [AppearanceMode.dark, .light] {
            let suffix = mode.rawValue
            let app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue])
            signInIfNeeded(app)
            ensureExpandedSidebar(app)
            openBot(app, "bot-beta")
            hideDetailsIfShown(app)
            send(app, "hello beta")
            waitFor(bubbles(app, "assistantBubble", containing: "stub-").firstMatch, timeout: 60, "reply")
            Thread.sleep(forTimeInterval: 1)
            shot(app, "mac-main-\(suffix)")

            app.typeKey("i", modifierFlags: [.command, .shift])
            waitFor(element(app, "botProfileScreen"), timeout: 15, "inspector")
            waitFor(element(app, "inspectorRoutines"), timeout: 15, "routines")
            Thread.sleep(forTimeInterval: 1.5)
            shot(app, "mac-inspector-\(suffix)")
            inspectorLibraryTab(app).hit()
            waitFor(element(app, "libraryScreen"), timeout: 15, "library tab")
            Thread.sleep(forTimeInterval: 1.5)
            shot(app, "mac-inspector-library-\(suffix)")
            app.typeKey("i", modifierFlags: [.command, .shift])
            waitGone(element(app, "botProfileScreen"), timeout: 10, "inspector closed")

            app.typeKey("b", modifierFlags: .command)
            waitFor(collapsedSidebar(app), timeout: 10, "sidebar hidden")
            Thread.sleep(forTimeInterval: 0.6)
            shot(app, "mac-sidebar-hidden-\(suffix)")
            app.typeKey("b", modifierFlags: .command)
            waitFor(expandedSidebar(app), timeout: 10, "sidebar restored")

            app.typeKey("/", modifierFlags: .command)
            waitFor(element(app, "shortcutsSheet"), timeout: 10, "shortcuts")
            Thread.sleep(forTimeInterval: 0.6)
            shot(app, "mac-shortcuts-\(suffix)")
            app.buttons["shortcutsClose"].hit()
            waitGone(element(app, "shortcutsSheet"), timeout: 10, "sheet closed")
            app.terminate()
        }
    }

    func test7InspectorLibraryOffersFiltersAndGroupedEntries() throws {
        for mode in [AppearanceMode.dark, .light] {
            let suffix = mode.rawValue
            let app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue])
            signInIfNeeded(app)
            ensureExpandedSidebar(app)
            openBot(app, "bot-beta")
            let linkMessage = "links https://example.com/guide and https://www.apple.com/swift \(suffix)"
            send(app, linkMessage)
            waitForReply(app, below: "links https://example.com/guide", timeout: 90)
            if !element(app, "botProfileScreen").exists { app.typeKey("i", modifierFlags: [.command, .shift]) }
            waitFor(element(app, "botProfileScreen"), timeout: 15, "inspector")
            inspectorLibraryTab(app).hit()
            waitFor(element(app, "libraryFilter-all"), timeout: 15, "All chip")
            waitFor(element(app, "libraryFilter-media"), timeout: 5, "Media chip")
            waitFor(element(app, "libraryFilter-files"), timeout: 5, "Files chip")
            XCTAssertFalse(element(app, "libraryFilter-links").exists, "the Mac inspector offers All, Media and Files")
            let today = element(app, "libraryCard-today")
            let older = element(app, "libraryCard-older")
            let empty = element(app, "libraryEmpty")
            waitUntil(60, "library settles into groups or the empty state") { today.exists || older.exists || empty.exists }
            Thread.sleep(forTimeInterval: 1.5)
            shot(app, "mac-inspector-library-groups-\(suffix)")
            app.terminate()
        }
    }

    private func hideDetailsIfShown(_ app: XCUIApplication) {
        if element(app, "botProfileScreen").waitForExistence(timeout: 2) { app.typeKey("i", modifierFlags: [.command, .shift]) }
        waitGone(element(app, "botProfileScreen"), timeout: 10, "details pane starts hidden")
    }

    private func assertInsideWindow(_ app: XCUIApplication, _ identifiers: [String], _ moment: String) {
        let window = app.windows.firstMatch.frame
        for identifier in identifiers {
            let item = element(app, identifier)
            XCTAssertTrue(item.exists, "\(moment): \(identifier) is on screen")
            XCTAssertGreaterThanOrEqual(item.frame.minY, window.minY - 1, "\(moment): \(identifier) is clipped at the top")
            XCTAssertGreaterThanOrEqual(item.frame.minX, window.minX - 1, "\(moment): \(identifier) is clipped on the left")
            XCTAssertLessThanOrEqual(item.frame.maxX, window.maxX + 1, "\(moment): \(identifier) is clipped on the right")
            XCTAssertLessThanOrEqual(item.frame.maxY, window.maxY + 1, "\(moment): \(identifier) is clipped at the bottom")
        }
    }

    func test8WindowLayoutAtTheDefaultSize() throws {
        for mode in [AppearanceMode.light, .dark] {
            let suffix = mode.rawValue
            let app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", mode.rawValue])
            signInIfNeeded(app)
            ensureExpandedSidebar(app)
            openBot(app, "bot-beta")
            hideDetailsIfShown(app)
            send(app, "layout \(suffix)")
            _ = waitForReply(app, below: "layout \(suffix)", timeout: 90)

            let window = app.windows.firstMatch.frame
            XCTAssertEqual(window.width, MacLayoutMetrics.defaultWindowWidth, accuracy: 1, "the window opens 1100 wide")
            XCTAssertEqual(window.height, MacLayoutMetrics.defaultWindowHeight, accuracy: 1, "the window opens 760 tall")
            waitFor(element(app, "pinnedHero"), timeout: 10, "the roster hero")
            assertInsideWindow(
                app, ["chatTitle", "detailsToggle", "composerField", "sidebarExpanded", "pinnedHero", "kanbanButton", "connectAppsButton"],
                "1100 \(suffix)"
            )
            XCTAssertEqual(expandedSidebar(app).frame.width, MacLayoutMetrics.sidebarWidth, accuracy: 1, "the sidebar is 260 wide")
            XCTAssertLessThanOrEqual(element(app, "chatTitle").frame.maxY, window.minY + MacLayoutMetrics.toolbarHeight, "the title sits in the toolbar")
            Thread.sleep(forTimeInterval: 0.6)
            shot(app, "mac-shell-1100-details-hidden-\(suffix)")

            app.typeKey("i", modifierFlags: [.command, .shift])
            waitFor(element(app, "botProfileScreen"), timeout: 15, "the details pane at the default width")
            XCTAssertFalse(element(app, "detailsOverlay").exists, "the details pane docks beside the chat at 1100")
            assertInsideWindow(app, ["chatTitle", "detailsToggle", "composerField", "botProfileScreen"], "1100 details \(suffix)")
            Thread.sleep(forTimeInterval: 1.5)
            shot(app, "mac-shell-1100-details-shown-\(suffix)")
            app.typeKey("i", modifierFlags: [.command, .shift])
            waitGone(element(app, "botProfileScreen"), timeout: 10, "the details pane closes")
            assertKanbanHeaderSitsInTheToolbar(app, suffix)
            app.terminate()
        }
    }

    private func assertKanbanHeaderSitsInTheToolbar(_ app: XCUIApplication, _ suffix: String) {
        element(app, "kanbanButton").click()
        let backIdentifiers = ["kanbanBoard-back", "kanbanBoards-back", "kanbanBoardUnavailable-back"]
        let back = app.buttons.matching(NSPredicate(format: "identifier IN %@", backIdentifiers)).firstMatch
        waitFor(back, timeout: 15, "the Kanban back button")
        let window = app.windows.firstMatch.frame
        XCTAssertGreaterThanOrEqual(back.frame.minY, window.minY, "Kanban \(suffix): the back button is clipped at the top")
        XCTAssertEqual(back.frame.midY, window.minY + MacLayoutMetrics.toolbarHeight / 2, accuracy: 2, "Kanban \(suffix): the header is centred in the toolbar")
        Thread.sleep(forTimeInterval: 0.6)
        shot(app, "mac-shell-1100-kanban-\(suffix)")
        back.click()
        waitGone(back, timeout: 10, "Kanban closes")
    }
}
extension E2ETestCase {
    func inspectorLibraryTab(_ app: XCUIApplication) -> XCUIElement {
        let segment = NSPredicate(
            format: "identifier == %@ OR (elementType == %d AND label == %@)",
            "inspectorTab-library", XCUIElement.ElementType.radioButton.rawValue, "Library"
        )
        return app.descendants(matching: .any).matching(segment).firstMatch
    }
}
#endif
