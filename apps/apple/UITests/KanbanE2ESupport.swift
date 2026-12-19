import XCTest
#if os(iOS)
import UIKit
#endif

@MainActor
class KanbanE2ETestCase: E2ETestCase {
    let title = "release notes"

    var pushesKanban: Bool {
        #if os(iOS)
        UIDevice.current.userInterfaceIdiom == .phone
        #else
        false
        #endif
    }

    #if os(iOS)
    func systemBack(_ app: XCUIApplication) -> XCUIElement {
        app.navigationBars.buttons.element(boundBy: 0)
    }
    #endif

    func revealKanbanEntry(_ app: XCUIApplication) -> XCUIElement {
        #if os(iOS)
        let account = app.buttons["userAvatarButton"]
        waitFor(account, timeout: 20, "account button")
        account.hit()
        #endif
        let entry = app.buttons["kanbanButton"]
        waitFor(entry, timeout: 20, "Pal Kanban entry")
        return entry
    }

    func any(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier]
    }

    func card(_ app: XCUIApplication, in column: String) -> XCUIElement {
        any(app, "kanbanColumn-\(column)").buttons.matching(NSPredicate(format: "label CONTAINS %@", title)).firstMatch
    }

    func openSeededBoard(_ app: XCUIApplication) {
        waitFor(any(app, "kanbanBoard"), timeout: 20, "Kanban opens straight into a board")
        XCTAssertFalse(any(app, "kanbanBoards").exists, "no boards list in the flow")
        let picker = any(app, "kanbanBoardPicker")
        waitFor(picker, timeout: 20, "the board dropdown shows even before a second board loads")
        XCTAssertFalse((picker.value as? String ?? "").isEmpty, "the dropdown names the open board")
        picker.hit()
        let ops = app.buttons.matching(NSPredicate(format: "identifier == %@ OR label BEGINSWITH %@", "kanbanBoard-ops", "Ops")).firstMatch
        waitFor(ops, timeout: 10, "the seeded board in the board picker")
        ops.hit()
    }

    func show(_ app: XCUIApplication, column: String) {
        guard pushesKanban else { return }
        let section = any(app, "kanbanColumn-\(column)")
        let board = any(app, "kanbanBoard")
        let screen = app.windows.firstMatch.frame.insetBy(dx: 0, dy: 140)
        let onScreen = { section.exists && screen.contains(CGPoint(x: section.frame.midX, y: section.frame.minY + 8)) }
        for _ in 0..<4 where !onScreen() { board.swipeUp() }
        for _ in 0..<6 where !onScreen() { board.swipeDown() }
    }
}
