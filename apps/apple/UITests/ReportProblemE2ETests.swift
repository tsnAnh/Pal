import XCTest

@MainActor
final class ReportProblemE2ETests: E2ETestCase {
    private static let plantedToken = "sk-test-0000000000000000FAKE"
    private static let sentence = "The reply vanished after I sent it"

    func testSendingAReportShowsItsTrackScreenWithoutTheChatText() throws {
        let app = launch()
        try control("mark-reports")
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        send(app, "please keep \(Self.plantedToken) safe")
        waitFor(bubbles(app, "userBubble", containing: "please keep").firstMatch, timeout: 15, "the message is shown")
        openFeedback(app)
        let begin = element(app, "reportBegin")
        waitFor(begin, timeout: 30, "the owner sees Report a problem")
        begin.hit()
        waitFor(element(app, "reportForm"), timeout: 15, "the report form")
        let sentence = element(app, "reportSentence")
        waitFor(sentence, timeout: 10, "the sentence field")
        sentence.hit()
        sentence.typeText(Self.sentence)
        XCTAssertEqual(String(describing: element(app, "reportChatToggle").value ?? ""), "0", "chat content starts off")
        let previewLink = element(app, "reportPreviewLink")
        #if !os(macOS)
        _ = app.keyboards.firstMatch.waitForExistence(timeout: 4)
        #endif
        previewLink.waitUntilStill()
        previewLink.hit()
        waitFor(element(app, "reportPreview"), timeout: 10, "the preview")
        leavePreview(app)
        waitFor(element(app, "reportForm"), timeout: 10, "back on the form")
        #if !os(macOS)
        focusSentence(app)
        #endif
        shot(app, "report-form")
        let send = element(app, "reportSend")
        XCTAssertTrue(send.isEnabled, "a sentence enables Send")
        #if !os(macOS)
        assertAboveKeyboard(app, send, "Send")
        assertAboveKeyboard(app, element(app, "reportCancel"), "Cancel")
        #endif
        send.hit()
        waitFor(element(app, "reportTrack"), timeout: 30, "the track screen")
        let title = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "Report #")).firstMatch
        waitFor(title, timeout: 10, "the report number")
        shot(app, "report-track")
        element(app, "reportTrackClose").hit()
        waitGone(element(app, "reportTrack"), timeout: 10, "the track screen closes")
        try control("count-reports")
    }

    func testAReportWrittenOfflineIsSentByItselfWhenTheGatewayReturns() throws {
        let app = launch()
        try control("mark-reports")
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        openFeedback(app)
        let begin = element(app, "reportBegin")
        waitFor(begin, timeout: 30, "the owner sees Report a problem")
        try control("kill-gateway")
        begin.hit()
        waitFor(element(app, "reportForm"), timeout: 15, "the report form")
        let sentence = element(app, "reportSentence")
        sentence.hit()
        sentence.typeText(Self.sentence)
        element(app, "reportSend").hit()
        waitFor(element(app, "reportOfflineNote"), timeout: 45, "the offline note")
        shot(app, "report-offline-saved")
        element(app, "reportOfflineClose").hit()
        waitGone(element(app, "reportForm"), timeout: 10, "the form closes")
        try control("start-gateway")
        let deadline = Date().addingTimeInterval(120)
        var delivered = false
        while !delivered, Date() < deadline {
            delivered = (try? controlStatus("count-reports")) == "ok"
            if !delivered { Thread.sleep(forTimeInterval: 3) }
        }
        XCTAssertTrue(delivered, "the saved report reaches the gateway without any tap")
    }

    #if !os(macOS)
    private func focusSentence(_ app: XCUIApplication) {
        if app.keyboards.count == 0 { element(app, "reportSentence").tap() }
        let up = NSPredicate { _, _ in app.keyboards.count > 0 }
        _ = XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: up, object: nil)], timeout: 5)
        XCTAssertGreaterThan(app.keyboards.count, 0, "the keyboard is up while Send is checked")
        let tip = app.buttons["Continue"]
        if tip.waitForExistence(timeout: 2) { tip.tap() }
    }

    private func assertAboveKeyboard(_ app: XCUIApplication, _ button: XCUIElement, _ name: String) {
        XCTAssertTrue(button.isHittable, "\(name) is tappable with the keyboard up")
        XCTAssertLessThanOrEqual(button.frame.maxY, app.keyboards.firstMatch.frame.minY, "\(name) sits above the keyboard")
    }
    #endif

    private func element(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier]
    }

    private func openFeedback(_ app: XCUIApplication) {
        #if os(macOS)
        app.typeKey(",", modifierFlags: .command)
        waitFor(element(app, "settingsSheet"), timeout: 15, "settings")
        app.buttons["macSettingsSection-feedback"].hit()
        waitFor(element(app, "macSettingsPage-feedback"), timeout: 10, "feedback page")
        #else
        if !app.buttons["userAvatarButton"].exists { app.navigationBars.buttons.element(boundBy: 0).tap() }
        openSettingsFromAccount(app)
        let entry = element(app, "settingsFeedbackRow")
        for _ in 0..<8 where !(entry.exists && entry.isHittable) { app.swipeUp() }
        entry.tap()
        waitFor(element(app, "feedbackScreen"), timeout: 10, "feedback screen")
        #endif
    }

    private func leavePreview(_ app: XCUIApplication) {
        #if os(macOS)
        element(app, "reportPreview-back").hit()
        #else
        let done = element(app, "reportPreviewDone")
        waitFor(done, timeout: 10, "preview Done button")
        done.tap()
        #endif
    }
}
