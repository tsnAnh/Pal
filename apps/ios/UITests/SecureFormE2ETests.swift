import PalDesign
import XCTest

@MainActor
final class SecureFormE2ETests: E2ETestCase {
    private func ask(_ app: XCUIApplication, _ spec: String) {
        while app.buttons["secureFormCancel"].firstMatch.waitForExistence(timeout: 2) {
            app.buttons["secureFormCancel"].firstMatch.hit()
            waitFor(app.descendants(matching: .any)["secureFormRecord"], timeout: 30, "earlier form closed")
        }
        send(app, "CALL-TOOL secure_form " + spec)
        waitFor(app.descendants(matching: .any)["secureForm"], timeout: 60, "secure form card")
    }

    private func field(_ app: XCUIApplication, _ id: String) -> XCUIElement {
        let secure = app.secureTextFields["secureFormField-\(id)"]
        return secure.exists ? secure : app.textFields["secureFormField-\(id)"]
    }

    private func fill(_ app: XCUIApplication, _ id: String, _ text: String) {
        let element = field(app, id)
        waitFor(element, timeout: 10, "field \(id)")
        element.hit()
        element.typeText(text)
    }

    private func openSecureBot(mode: AppearanceMode? = nil) -> XCUIApplication {
        let app = launch(extraArguments: mode.map { ["-\(AppearanceStore.defaultsKey)", $0.rawValue] } ?? [])
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        return app
    }

    private func assertNotOnScreen(_ app: XCUIApplication, _ value: String) {
        XCTAssertFalse(app.debugDescription.contains(value), "the value is not in the hierarchy")
    }

    func test1SecretMasksRevealsAndLeavesOnlyARecord() throws {
        let app = openSecureBot()
        let value = "sk-e2e-" + UUID().uuidString.prefix(8)
        ask(app, [
            #"{"kind":"secret","title":"Shop API key","purpose":"Needed to read your orders.","fields":[{"id":"api_key","#,
            #""label":"API key"},{"id":"label","label":"Account label","secret":false,"optional":true,"placeholder":"Main shop"}]}"#,
        ].joined())
        XCTAssertFalse(app.buttons["secureFormSubmit"].isEnabled, "submit waits for the required field")
        shot(app, "secret-empty")
        fill(app, "api_key", value)
        assertNotOnScreen(app, value)
        shot(app, "secret-masked")
        app.buttons["secureFormReveal-api_key"].hit()
        waitFor(app.textFields["secureFormField-api_key"], timeout: 5, "revealed field")
        shot(app, "secret-revealed")
        app.buttons["secureFormReveal-api_key"].hit()
        waitFor(app.secureTextFields["secureFormField-api_key"], timeout: 5, "field masked again")
        XCTAssertTrue(app.buttons["secureFormSubmit"].isEnabled)
        app.buttons["secureFormSubmit"].hit()
        waitFor(app.descendants(matching: .any)["secureFormRecord"], timeout: 30, "submitted record")
        assertNotOnScreen(app, value)
        shot(app, "secret-submitted")
    }

    func test2CredentialShowsTheSiteAndSubmits() throws {
        let app = openSecureBot()
        let password = "pw-e2e-" + UUID().uuidString.prefix(8)
        ask(app, [
            #"{"kind":"credential","title":"Sign in to Example Shop","site":"https://shop.example.com","fields":[{"id":"email","#,
            #""label":"Email","secret":false,"role":"email"},{"id":"password","label":"Password","role":"password"}]}"#,
        ].joined())
        shot(app, "credential-empty")
        fill(app, "email", "buyer@example.com")
        fill(app, "password", password)
        shot(app, "credential-filled")
        app.buttons["secureFormSubmit"].hit()
        waitFor(app.descendants(matching: .any)["secureFormRecord"], timeout: 30, "submitted record")
        assertNotOnScreen(app, password)
        shot(app, "credential-submitted")
    }

    func test3TakeoverListsStepsAndCancelLeavesACancelledRecord() throws {
        let app = openSecureBot()
        ask(app, [
            #"{"kind":"takeover","title":"Finish the sign-in","purpose":"The shop asks for a code only you can see.","#,
            #""steps":["Open the shop sign-in page","Enter the code from your phone","Hand control back"]}"#,
        ].joined())
        shot(app, "takeover-steps")
        app.buttons["secureFormCancel"].hit()
        waitFor(app.descendants(matching: .any)["secureFormRecord"], timeout: 30, "cancelled record")
        shot(app, "takeover-cancelled")
    }

    func test4ConnectorAsksForItsKeyAndCancels() throws {
        let app = openSecureBot()
        ask(app, #"{"kind":"connector","title":"Connect GitHub","service":"github"}"#)
        shot(app, "connector-offer")
        app.buttons["secureFormCancel"].hit()
        waitFor(app.descendants(matching: .any)["secureFormRecord"], timeout: 30, "cancelled record")
        shot(app, "connector-cancelled")
    }

    func test5LongLabelsWrapInsteadOfClipping() throws {
        let app = openSecureBot()
        ask(app, [
            #"{"kind":"secret","title":"A very long request title that must wrap onto several lines without being clipped anywhere","#,
            #""purpose":"This purpose line is deliberately long so the card has to wrap it across more than one line on a narrow phone screen.","#,
            #""fields":[{"id":"token","label":"Personal access token for the production workspace of the Example Corporation","#,
            #""help":"Create it under Settings, Developer, Tokens, and keep the default scopes."}]}"#,
        ].joined())
        shot(app, "long-labels")
    }

    func test6DarkModeShowsTheFormAndItsRecord() throws {
        let app = openSecureBot(mode: .dark)
        ask(app, [
            #"{"kind":"credential","title":"Sign in to Example Shop","site":"https://shop.example.com","fields":[{"id":"email","#,
            #""label":"Email","secret":false,"role":"email"},{"id":"password","label":"Password","role":"password"}]}"#,
        ].joined())
        shot(app, "dark-credential-empty")
        fill(app, "email", "buyer@example.com")
        fill(app, "password", "pw-e2e-" + UUID().uuidString.prefix(8))
        shot(app, "dark-credential-filled")
        app.buttons["secureFormSubmit"].hit()
        waitFor(app.descendants(matching: .any)["secureFormRecord"], timeout: 30, "submitted record")
        shot(app, "dark-credential-submitted")
    }
}
