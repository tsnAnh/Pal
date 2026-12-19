import PalDesign
import XCTest

private let largestText = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]

@MainActor
private func reportClippedText(_ app: XCUIApplication, _ name: String) {
    guard let root = try? app.snapshot() else { return }
    let window = app.windows.firstMatch.frame
    var clipped: [String] = []
    func walk(_ node: XCUIElementSnapshot) {
        if node.elementType == .staticText, !node.frame.isEmpty, node.frame.intersects(window),
           node.frame.minX < window.minX - 1 || node.frame.maxX > window.maxX + 1 {
            clipped.append("\(node.label) \(node.frame)")
        }
        node.children.forEach(walk)
    }
    walk(root)
    print("CLIP \(name): \(clipped.count) \(clipped.joined(separator: " | "))")
}

@MainActor
private struct ShotPass {
    let mode: AppearanceMode
    let extra: [String]
    let label: String

    static var all: [ShotPass] {
        var passes = [AppearanceMode.light, .dark].map { ShotPass(mode: $0, extra: [], label: $0.rawValue) }
        #if os(iOS)
        passes.append(ShotPass(mode: .light, extra: largestText, label: "light-ax5"))
        #endif
        return passes
    }

    var launchArguments: [String] { ["-\(AppearanceStore.defaultsKey)", mode.rawValue] + extra }
}

@MainActor
final class AreasRedesignShotsE2ETests: KanbanE2ETestCase {
    private func settle() { Thread.sleep(forTimeInterval: 1.5) }

    private func capture(_ app: XCUIApplication, _ name: String) {
        reportClippedText(app, name)
        shot(app, name)
    }

    private func open(_ pass: ShotPass) -> XCUIApplication {
        let app = launch(extraArguments: pass.launchArguments)
        signInIfNeeded(app)
        return app
    }

    private func kanbanEntry(_ app: XCUIApplication) -> XCUIElement {
        let entry = app.buttons["kanbanButton"]
        #if os(iOS)
        if !entry.waitForExistence(timeout: 10) { app.buttons["userAvatarButton"].hit() }
        #endif
        waitFor(entry, timeout: 20, "Pal Kanban entry")
        return entry
    }

    private func reveal(_ app: XCUIApplication, _ element: XCUIElement) {
        for _ in 0..<8 where !(element.exists && element.isHittable) { any(app, "kanbanBoard").swipeUp() }
    }

    func test0KanbanBoardAndCard() throws {
        try control("kanban-seed")
        for pass in ShotPass.all {
            let app = open(pass)
            kanbanEntry(app).hit()
            openSeededBoard(app)
            show(app, column: "done")
            waitFor(any(app, "kanbanColumn-done"), timeout: 20, "Done column")
            settle()
            capture(app, "kanban-\(pass.label)-board")
            let merged = any(app, "kanbanColumn-done").buttons.matching(NSPredicate(format: "label CONTAINS %@", "Publish the docs")).firstMatch
            waitFor(merged, timeout: 20, "the merged card")
            reveal(app, merged)
            #if os(iOS)
            any(app, "kanbanBoard").swipeUp()
            settle()
            #endif
            merged.hit()
            waitFor(any(app, "kanbanLifecycle"), timeout: 20, "card detail")
            settle()
            capture(app, "kanban-\(pass.label)-card")
            #if os(iOS)
            let grabber = app.buttons["SheetGrabber"]
            waitFor(grabber, timeout: 10, "sheet grabber")
            grabber.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
                .press(forDuration: 0.1, thenDragTo: app.windows.firstMatch.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.05)))
            settle()
            capture(app, "kanban-\(pass.label)-card-large")
            #endif
            app.terminate()
        }
    }

    func test1GroupChats() throws {
        for (index, pass) in ShotPass.all.enumerated() {
            let app = open(pass)
            let create = app.buttons["createRoomButton"]
            waitFor(create, timeout: 90, "New Group Chat")
            create.hit()
            waitFor(any(app, "createRoomSheet"), timeout: 15, "create sheet")
            let field = app.textFields["roomNameField"]
            waitFor(field, timeout: 10, "name field")
            field.hit()
            field.typeText(["Cold brew launch", "Coffee cart rebrand", "Menu translation"][index % 3] + "\n")
            app.buttons["roomPick-bot-alpha"].hit()
            app.buttons["roomPick-bot-beta"].hit()
            settle()
            capture(app, "rooms-\(pass.label)-create")
            app.buttons["roomCreateButton"].hit()
            waitFor(any(app, "roomScreen"), timeout: 60, "the new group chat opens")
            settle()
            capture(app, "rooms-\(pass.label)-room")
            #if os(iOS)
            app.navigationBars.buttons.element(boundBy: 0).hit()
            waitFor(app.buttons["createRoomButton"], timeout: 20, "back on Home")
            #endif
            settle()
            capture(app, "rooms-\(pass.label)-list")
            app.terminate()
        }
    }
}

@MainActor
final class SetupRedesignShotsE2ETests: ConnectAppsTestCase {
    private func settle() { Thread.sleep(forTimeInterval: 1.5) }

    private func capture(_ app: XCUIApplication, _ name: String) {
        reportClippedText(app, name)
        shot(app, name)
    }

    func test0ClientGuide() throws {
        let apps = [
            ("Figma", "figma", "Open Figma developer settings"), ("Dropbox", "dropbox", "Open Dropbox App Console"),
            ("Canva", "canva", "Open Canva developer portal"),
        ]
        for (pass, (name, slug, openTitle)) in zip(ShotPass.all, apps) {
            let app = launchConnectApps(appearance: pass.mode, extraArguments: ["-hermes-test-oauth-client"] + pass.extra)
            let setup = OwnerSetupDriver(test: self, app: app)
            _ = setup.open(name, slug: slug)
            setup.expectIntro("Set up \(name)")
            settle()
            capture(app, "setup-\(pass.label)-intro")
            setup.primary("Start")
            setup.expectStep("app", openTitle, number: 1)
            settle()
            capture(app, "setup-\(pass.label)-open")
            setup.primary(openTitle)
            setup.expectStep("app-copy", "Create the app and paste the redirect address", number: 2)
            settle()
            capture(app, "setup-\(pass.label)-redirect")
            setup.primary("Next")
            setup.expectStep("client", "Paste the two values \(name) shows", number: 3)
            setup.enter("client_id", "fake-client-id")
            #if os(iOS)
            setup.el("stepFlowField-client_id").typeText("\n")
            #endif
            setup.enter("client_secret", "fake-token-do-not-use")
            #if os(iOS)
            setup.el("stepFlowField-client_secret").typeText("\n")
            #endif
            settle()
            capture(app, "setup-\(pass.label)-client")
            setup.primary("Check and save")
            setup.expectStep("signin", "Sign in to \(name)", number: 4)
            settle()
            capture(app, "setup-\(pass.label)-signin")
            setup.primary("Sign in with \(name)")
            setup.returnFromBrowser()
            setup.expectConnected("\(name) is connected")
            settle()
            capture(app, "setup-\(pass.label)-connected")
            app.terminate()
        }
    }

    #if os(macOS)
    func test1OwnerIntro() throws {
        for pass in ShotPass.all {
            let app = launch(extraArguments: pass.launchArguments + ["-hermes-test-owner-intro"])
            signInIfNeeded(app)
            waitFor(app.descendants(matching: .any)["ownerIntro"], timeout: 30, "owner intro")
            settle()
            capture(app, "setup-\(pass.label)-owner")
            app.terminate()
        }
    }
    #endif
}
