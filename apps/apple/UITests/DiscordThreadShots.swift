import PalDesign
import XCTest

@MainActor
final class DiscordThreadShots: BotProfileTestCase {
    private static let connected = ["-hermes-test-discord-wizard", "-hermes-test-discord-connected", "-hermes-test-chat-install"]
    private static let seeded = connected + ["-hermes-test-discord-threads"]
    private static let release = "500000000000000001"

    private func tag(_ appearance: AppearanceMode) -> String { appearance == .dark ? "dark" : "light" }

    private func settle() { Thread.sleep(forTimeInterval: 1.2) }

    private func openConnected(_ app: XCUIApplication) {
        openProfile(app, Self.primarySlug)
        element(app, "profileDiscordRow").hit()
        waitFor(element(app, "discordConnectedTitle"), timeout: 60, "the connected page")
    }

    @discardableResult
    private func reveal(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
        let target = element(app, identifier)
        for _ in 0..<12 where !(target.exists && target.isHittable) {
            #if os(macOS)
            app.scrollViews.firstMatch.scroll(byDeltaX: 0, deltaY: -300)
            #else
            app.swipeUp()
            #endif
        }
        waitFor(target, timeout: 10, identifier)
        return target
    }

    func testThreadsSectionDetailAndRemoveConfirmation() throws {
        for appearance in [AppearanceMode.light, .dark] {
            let name = tag(appearance)
            let app = signedInApp(appearance: appearance, extraArguments: Self.seeded)
            openConnected(app)
            reveal(app, "discordThreads")
            settle()
            shot(app, "discord-threads-section-\(name)")
            reveal(app, "discordThreadsRow-\(Self.release)").hit()
            waitFor(element(app, "discordThreadsReplies"), timeout: 20, "the thread settings")
            settle()
            shot(app, "discord-thread-detail-\(name)")
            element(app, "discordThreadsReplies").flip()
            waitFor(element(app, "discordThreadsTalkingFooter"), timeout: 20, "the ignored note")
            settle()
            shot(app, "discord-thread-detail-replies-off-\(name)")
            reveal(app, "discordThreadsRemove").hit()
            waitFor(app.buttons.matching(identifier: "discordThreadsRemoveConfirm").firstMatch, timeout: 10, "the remove question")
            settle()
            shot(app, "discord-thread-remove-confirm-\(name)")
            app.terminate()
        }
    }

    func testEmptyThreadsSection() throws {
        for appearance in [AppearanceMode.light, .dark] {
            let name = tag(appearance)
            let app = signedInApp(appearance: appearance, extraArguments: Self.connected)
            openConnected(app)
            reveal(app, "discordThreadsEmpty")
            settle()
            shot(app, "discord-threads-empty-\(name)")
            app.terminate()
        }
    }
}
