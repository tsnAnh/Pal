import XCTest

@MainActor
final class ReportStatesE2ETests: E2ETestCase {
    private static let sentence = "The reply vanished after I sent it"
    private static let moreText = ". After I answer a question the card disappears completely and pulling the list up and down shows nothing. "
        + "Leaving and coming back sometimes brings it back and sometimes not. It happened twice yesterday and again this morning, "
        + "and this time even the text above the card was lost."
    private static let workaround = "quit the chat and reopen it, the reply is still there."

    func test1ReportLifecycleStates() throws {
        var app = launch()
        try control("mark-reports")
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        openFeedback(app)
        waitFor(element(app, "reportEmpty"), timeout: 30, "no reports yet")
        let back = app.buttons["feedbackScreen-back"]
        XCTAssertEqual(back.label, "Settings", "the Send Feedback back button reads Settings")
        let begin = element(app, "reportBegin")
        XCTAssertTrue(begin.isHittable, "Report a problem is tappable on the empty page")
        XCTAssertGreaterThan(begin.frame.width, element(app, "feedbackScreen").frame.width * 0.7, "the empty-state button is the full-width Send pill")
        shot(app, "state-empty")
        try writeAndSendReport(app)
        try control("count-reports")
        try reopenTrackWithWorkaround(app)
        try control("set-report-state new_build")
        app.terminate()
        try control("rewind-report-build")
        app = launch()
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        try openFixedReport(app)
    }

    private func writeAndSendReport(_ app: XCUIApplication) throws {
        element(app, "reportBegin").hit()
        waitFor(element(app, "reportForm"), timeout: 15, "the report form")
        let field = element(app, "reportSentence")
        waitFor(field, timeout: 10, "the sentence field")
        field.hit()
        field.typeText(Self.sentence)
        screenShot("state-form")
        let previewLink = element(app, "reportPreviewLink")
        _ = app.keyboards.firstMatch.waitForExistence(timeout: 4)
        previewLink.waitUntilStill()
        previewLink.hit()
        waitFor(element(app, "reportPreview"), timeout: 5, "one tap on the preview row opens the preview")
        shot(app, "state-preview")
        let deviceText = app.staticTexts.matching(NSPredicate(format: "label MATCHES %@", ".*(iPhone|iPad)[0-9]+,[0-9]+.*")).count
        XCTAssertEqual(deviceText, 0, "the device card shows a marketing name, not a hardware identifier")
        let sheet = element(app, "reportPreview")
        sheet.coordinate(withNormalizedOffset: CGVector(dx: 0.015, dy: 0.5))
            .press(forDuration: 0.05, thenDragTo: sheet.coordinate(withNormalizedOffset: CGVector(dx: 0.7, dy: 0.5)))
        waitFor(element(app, "reportForm"), timeout: 10, "an edge swipe goes back from the preview")
        previewLink.waitUntilStill()
        previewLink.hit()
        waitFor(element(app, "reportPreview"), timeout: 5, "the preview opens again")
        leavePreview(app)
        waitFor(element(app, "reportForm"), timeout: 10, "back on the form")
        focusSentence(app)
        field.typeText(Self.moreText)
        screenShot("state-form-long")
        assertAboveKeyboard(app, element(app, "reportSend"), "Send")
        assertAboveKeyboard(app, element(app, "reportCancel"), "Cancel")
        element(app, "reportSend").hit()
        shot(app, "state-sending")
        waitFor(element(app, "reportTrack"), timeout: 30, "the track screen")
        waitFor(reportTitle(app), timeout: 10, "the report number")
        shot(app, "state-track-received")
        element(app, "reportTrackClose").hit()
        waitGone(element(app, "reportTrack"), timeout: 10, "the track screen closes")
    }

    private func reopenTrackWithWorkaround(_ app: XCUIApplication) throws {
        try control("set-report-state fixing \(Self.workaround)")
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Report #")).firstMatch
        waitFor(row, timeout: 10, "the report is listed")
        row.hit()
        waitFor(element(app, "reportWorkaround"), timeout: 30, "the workaround shows after the track sheet refreshes")
        shot(app, "state-track-workaround")
        element(app, "reportTrackClose").hit()
        waitGone(element(app, "reportTrack"), timeout: 10, "the track screen closes")
    }

    private func openFixedReport(_ app: XCUIApplication) throws {
        let banner = element(app, "reportFixedBanner")
        waitFor(banner, timeout: 60, "the fixed banner")
        shot(app, "state-fixed")
        let title = banner.staticTexts["Your problem is fixed"]
        XCTAssertTrue(title.exists, "the fixed card title")
        XCTAssertLessThan(title.frame.height, 26, "the fixed card title fits one line")
        element(app, "reportFixedAction").hit()
        waitFor(element(app, "reportTrack"), timeout: 15, "Update opens the report")
        shot(app, "state-fixed-track")
        element(app, "reportTrackClose").hit()
        waitGone(element(app, "reportTrack"), timeout: 10, "the track screen closes")
        waitGone(banner, timeout: 10, "the banner goes away once the report is opened")
    }

    func test2ServerRefusalShowsSendAgainAndRecovers() throws {
        let app = launch()
        try control("mark-reports")
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        openFeedback(app)
        let begin = element(app, "reportBegin")
        waitFor(begin, timeout: 30, "the owner sees Report a problem")
        begin.hit()
        waitFor(element(app, "reportForm"), timeout: 15, "the report form")
        let field = element(app, "reportSentence")
        field.hit()
        field.typeText(Self.sentence)
        try control("block-report-store")
        element(app, "reportSend").hit()
        waitFor(element(app, "reportErrorNote"), timeout: 45, "the server refusal note")
        waitFor(element(app, "reportRetry"), timeout: 10, "Send again")
        shot(app, "state-error")
        try control("restore-report-store")
        element(app, "reportRetry").hit()
        waitFor(element(app, "reportTrack"), timeout: 30, "the track screen after Send again")
        waitFor(reportTitle(app), timeout: 10, "the report number")
        shot(app, "state-error-recovered")
        try control("count-reports")
    }

    func test3OfflineNoteThenDeliveryWithoutATap() throws {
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
        let field = element(app, "reportSentence")
        field.hit()
        field.typeText(Self.sentence)
        element(app, "reportSend").hit()
        waitFor(element(app, "reportOfflineNote"), timeout: 45, "the offline note")
        shot(app, "state-offline")
        element(app, "reportOfflineClose").hit()
        waitGone(element(app, "reportForm"), timeout: 10, "the form closes")
        try control("start-gateway")
        let deadline = Date().addingTimeInterval(150)
        var delivered = false
        while !delivered, Date() < deadline {
            delivered = (try? controlStatus("count-reports")) == "ok"
            if !delivered { Thread.sleep(forTimeInterval: 3) }
        }
        XCTAssertTrue(delivered, "the saved report reaches the gateway without any tap")
    }

    private func reportTitle(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "Report #")).firstMatch
    }

    private func element(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier]
    }

    private func openFeedback(_ app: XCUIApplication) {
        if !app.buttons["userAvatarButton"].exists { app.navigationBars.buttons.element(boundBy: 0).tap() }
        openSettingsFromAccount(app)
        let entry = element(app, "settingsFeedbackRow")
        for _ in 0..<8 where !(entry.exists && entry.isHittable) { app.swipeUp() }
        entry.tap()
        waitFor(element(app, "feedbackScreen"), timeout: 10, "feedback screen")
        Thread.sleep(forTimeInterval: 0.8)
    }

    private func leavePreview(_ app: XCUIApplication) {
        let done = element(app, "reportPreviewDone")
        waitFor(done, timeout: 10, "preview Done button")
        done.tap()
    }

    private func focusSentence(_ app: XCUIApplication) {
        if app.keyboards.count == 0 { element(app, "reportSentence").tap() }
        let up = NSPredicate { _, _ in app.keyboards.count > 0 }
        _ = XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: up, object: nil)], timeout: 5)
        XCTAssertGreaterThan(app.keyboards.count, 0, "the keyboard is up")
        let tip = app.buttons["Continue"]
        if tip.waitForExistence(timeout: 2) { tip.tap() }
    }

    private func assertAboveKeyboard(_ app: XCUIApplication, _ button: XCUIElement, _ name: String) {
        XCTAssertTrue(button.isHittable, "\(name) is tappable with the keyboard up")
        XCTAssertLessThanOrEqual(button.frame.maxY, app.keyboards.firstMatch.frame.minY, "\(name) sits above the keyboard")
    }
}
