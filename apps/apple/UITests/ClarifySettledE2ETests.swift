import XCTest

@MainActor
final class ClarifySettledE2ETests: E2ETestCase {
    private func ask(_ app: XCUIApplication, _ text: String, card: String) {
        send(app, text + " " + UUID().uuidString.prefix(4))
        waitFor(app.descendants(matching: .any)[card], timeout: 60, card)
    }

    private func lastCard(_ app: XCUIApplication, _ identifier: String = "clarifyAnswered") -> XCUIElement {
        let cards = app.descendants(matching: .any).matching(identifier: identifier)
        return cards.element(boundBy: max(0, cards.count - 1))
    }

    private func assertLocked(_ app: XCUIApplication, choices: Int, picked: Set<Int>, file: StaticString = #filePath, line: UInt = #line) {
        let card = lastCard(app)
        for index in 0..<choices {
            let row = card.buttons["clarifyAnsweredChoice-\(index)"]
            XCTAssertTrue(row.exists, "option \(index) stays in place", file: file, line: line)
            XCTAssertFalse(row.isEnabled, "option \(index) is disabled", file: file, line: line)
            XCTAssertEqual(row.isSelected, picked.contains(index), "option \(index) selection", file: file, line: line)
        }
    }

    func test1ASingleSelectKeepsEveryOptionWithTheChosenOneSelectedAndLocked() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        ask(app, "CLARIFY settled", card: "clarifyCard")
        shot(app, "chat-clarify-unanswered")
        app.buttons["clarifyChoice-0"].hit()
        waitFor(app.descendants(matching: .any)["clarifyAnswered"], timeout: 10, "the answered card")
        waitFor(bubbles(app, "assistantBubble", containing: "Got it, vanilla").firstMatch, timeout: 60, "the turn completes")
        assertLocked(app, choices: 2, picked: [0])
        XCTAssertTrue(lastCard(app).descendants(matching: .any)["clarifyAnsweredOther"].exists, "the Something else row stays")
        lastCard(app).buttons["clarifyAnsweredChoice-1"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        assertLocked(app, choices: 2, picked: [0])
        XCTAssertEqual(bubbles(app, "assistantBubble", containing: "Got it, chocolate").count, 0, "tapping a locked option sends nothing")
        shot(app, "chat-clarify-answered-single")
    }

    func test2AMultiSelectKeepsEveryPickSelectedAndTheConfirmButtonLocked() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        ask(app, "CLARIFYMULTI settled", card: "clarifyCard")
        shot(app, "chat-clarify-unanswered-multi")
        app.buttons["clarifyChoice-0"].hit()
        app.buttons["clarifyChoice-1"].hit()
        app.buttons["clarifyConfirm"].hit()
        waitFor(app.descendants(matching: .any)["clarifyAnswered"], timeout: 10, "the answered card")
        waitFor(bubbles(app, "assistantBubble", containing: "Got it").firstMatch, timeout: 60, "the turn completes")
        assertLocked(app, choices: 2, picked: [0, 1])
        XCTAssertFalse(lastCard(app).buttons["clarifyAnsweredConfirm"].isEnabled, "the confirm button is locked")
        shot(app, "chat-clarify-answered-multi")
    }

    func test3ATypedAnswerStaysInTheLockedFreeTextRow() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        ask(app, "CLARIFY settled", card: "clarifyCard")
        let field = app.textFields["clarifyOtherField"]
        waitFor(field, timeout: 10, "the free text row")
        app.descendants(matching: .any)["clarifyOther"].hit()
        field.typeText("mint\n")
        waitFor(app.descendants(matching: .any)["clarifyAnswered"], timeout: 10, "the answered card")
        waitFor(bubbles(app, "assistantBubble", containing: "Got it, mint").firstMatch, timeout: 60, "the turn completes")
        assertLocked(app, choices: 2, picked: [])
        let locked = lastCard(app).textFields["clarifyAnsweredOtherField"]
        XCTAssertEqual(locked.value as? String, "mint", "the submitted text stays in the field")
        XCTAssertFalse(locked.isEnabled, "the field is locked")
        XCTAssertTrue(lastCard(app).descendants(matching: .any)["clarifyAnsweredOther"].isSelected, "the typed row reads as chosen")
        shot(app, "chat-clarify-answered-text")
    }

    func test4AnAnsweredFormKeepsEveryQuestionWithItsAnswerAndLocked() throws {
        let app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        ask(app, "CLARIFYFLOW settled", card: "clarifyForm")
        shot(app, "chat-clarify-unanswered-form")
        app.buttons["clarifyChoice-0"].hit()
        let smallChoice = app.buttons.matching(identifier: "clarifyChoice-0").matching(NSPredicate(format: "label CONTAINS %@", "small"))
        waitFor(smallChoice.firstMatch, timeout: 10, "second question")
        app.buttons["clarifyChoice-0"].hit()
        app.buttons["clarifyChoice-1"].hit()
        app.buttons["clarifyConfirm"].hit()
        let field = app.textFields["clarifyOpenField"]
        waitFor(field, timeout: 5, "text field")
        field.hit()
        app.typeText("mint\n")
        waitFor(app.descendants(matching: .any)["clarifyAnsweredForm"], timeout: 30, "one answered form")
        XCTAssertTrue(app.staticTexts["Which flavor do you want?"].exists, "first question stays")
        XCTAssertTrue(app.staticTexts["Which size?"].exists, "second question stays")
        XCTAssertTrue(app.staticTexts["Anything else to add?"].exists, "third question stays")
        XCTAssertFalse(app.buttons["clarifyDot-0"].exists, "no page dots")
        let locked = lastCard(app, "clarifyAnsweredForm").textFields["clarifyAnsweredOpenField"]
        XCTAssertEqual(locked.value as? String, "mint", "the typed answer stays in its field")
        XCTAssertFalse(locked.isEnabled, "the field is locked")
        shot(app, "chat-clarify-answered-form")
    }
}
