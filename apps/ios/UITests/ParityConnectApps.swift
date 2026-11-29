import PalDesign
import XCTest

@MainActor
final class ParityConnectApps: ConnectAppsTestCase {
    private static let settleDelay: TimeInterval = 3

    private func parityShot(_ referenceName: String) {
        Thread.sleep(forTimeInterval: Self.settleDelay)
        screenShot("parity-\(referenceName)")
    }

    private func readyCatalog(appearance: AppearanceMode = .dark) -> XCUIApplication {
        let app = launchConnectApps(appearance: appearance)
        waitForCatalog(app)
        return app
    }

    func test03All() throws {
        _ = readyCatalog()
        parityShot("03-connect-apps-all")
    }

    func test04Scroll1() throws {
        let app = readyCatalog()
        app.scrollViews.firstMatch.swipeUp(velocity: .slow)
        app.scrollViews.firstMatch.swipeUp(velocity: .slow)
        parityShot("04-connect-apps-scroll1")
    }

    func test05Scroll2() throws {
        let app = readyCatalog()
        for _ in 0..<5 { app.scrollViews.firstMatch.swipeUp(velocity: .slow) }
        parityShot("05-connect-apps-scroll2")
    }

    func test06Scroll1Light() throws {
        let app = readyCatalog(appearance: .light)
        app.scrollViews.firstMatch.swipeUp(velocity: .slow)
        app.scrollViews.firstMatch.swipeUp(velocity: .slow)
        parityShot("06-connect-apps-scroll1-light")
    }
}
