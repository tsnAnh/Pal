#if os(macOS)
import AppKit
import PalDevice
import Synchronization
import Testing

@testable import Pal

@MainActor
@Suite("Mac input control indicator", .serialized)
struct MacInputSafetyTests {
    private static let warning = " Pal is controlling this Mac"

    private final class Source: InputEventSource {
        var isAccessibilityTrusted: Bool { true }
        var isScreenLocked: Bool { false }
        var isSecureInputActive: Bool { false }
        var isOwnAppFrontmost: Bool { false }
        func displays() -> [InputDisplayRecord] { [] }
        func pointer() -> (x: Double, y: Double) { (0, 0) }
        func isOwnWindow(atX x: Double, y: Double) -> Bool { false }
        func post(_ event: InputEvent) -> Bool { true }
    }

    private final class Gate: Sendable {
        private let opened = Mutex(false)

        func open() { opened.withLock { $0 = true } }

        func wait() async throws {
            while !opened.withLock({ $0 }) { try await Task.sleep(for: .milliseconds(5)) }
        }
    }

    @MainActor
    private struct Stage {
        let controller: InputController
        let defaults: UserDefaults
        let safety: InputSafety
        let gate = Gate()

        init(linger: Duration = .seconds(60), artwork: URL? = Bundle.main.url(forResource: "pal", withExtension: "png")) throws {
            let held = gate
            controller = InputController(source: Source(), pause: { _ in try await held.wait() })
            defaults = try #require(UserDefaults(suiteName: "input-safety-\(UUID().uuidString)"))
            safety = InputSafety(controller: controller, defaults: defaults, linger: linger, artwork: artwork)
        }

        var button: NSStatusBarButton? { safety.statusItem?.button }
        var menu: [NSMenuItem] { safety.statusItem?.menu?.items.filter { !$0.isSeparatorItem } ?? [] }

        func choose(_ title: String) throws {
            let menu = try #require(safety.statusItem?.menu)
            menu.performActionForItem(at: menu.indexOfItem(withTitle: title))
        }

        func expect(_ status: String, warning: Bool, stopped: Bool, sourceLocation: SourceLocation = #_sourceLocation) {
            #expect(button?.title == (warning ? MacInputSafetyTests.warning : ""), sourceLocation: sourceLocation)
            #expect(button?.imagePosition == (warning ? .imageLeading : .imageOnly), sourceLocation: sourceLocation)
            #expect(button?.image != nil, sourceLocation: sourceLocation)
            #expect(button?.accessibilityLabel() == status, sourceLocation: sourceLocation)
            #expect(button?.accessibilityIdentifier() == "inputControlIndicator", sourceLocation: sourceLocation)
            #expect(menu.map(\.title) == [status, "Stop", "Resume"], sourceLocation: sourceLocation)
            #expect(menu.map(\.isEnabled) == [false, !stopped, stopped], sourceLocation: sourceLocation)
        }

        func close() {
            gate.open()
            if let item = safety.statusItem { NSStatusBar.system.removeStatusItem(item) }
        }
    }

    private func settle(_ condition: () -> Bool) async throws {
        for _ in 0..<600 where !condition() { try await Task.sleep(for: .milliseconds(5)) }
        #expect(condition())
    }

    @Test("the bundled artwork is the 18 pt icon in every state")
    func artworkIsBundled() throws {
        let stage = try Stage()
        defer { stage.close() }
        #expect(Bundle.main.url(forResource: "pal", withExtension: "png") != nil)
        stage.safety.show(.began)
        #expect(stage.button?.image?.size == NSSize(width: 18, height: 18))
        #expect(stage.button?.image?.isTemplate == false)
    }

    @Test("the warning shows only while a send is in flight")
    func warningFollowsControl() throws {
        let stage = try Stage()
        defer { stage.close() }
        stage.safety.show(.began)
        stage.expect("Pal is controlling this Mac", warning: true, stopped: false)
        stage.safety.show(.ended)
        stage.expect("Pal is not controlling this Mac", warning: false, stopped: false)
    }

    @Test("a restart or an overlapping send keeps the warning")
    func rapidRestart() async throws {
        let stage = try Stage(linger: .milliseconds(50))
        defer { stage.close() }
        stage.safety.show(.began)
        stage.safety.show(.ended)
        stage.safety.show(.began)
        stage.safety.show(.began)
        stage.safety.show(.ended)
        try await Task.sleep(for: .milliseconds(300))
        stage.expect("Pal is controlling this Mac", warning: true, stopped: false)
        stage.safety.show(.ended)
        try await settle { stage.safety.statusItem == nil }
        stage.safety.show(.began)
        stage.expect("Pal is controlling this Mac", warning: true, stopped: false)
    }

    @Test("Stop and Resume in the menu drive control, the saved state and the linger")
    func stopAndResume() async throws {
        let stage = try Stage(linger: .seconds(1))
        defer { stage.close() }
        stage.safety.start()
        let typing = Task { [controller = stage.controller] in try await controller.type("ab") }
        try await settle { stage.button?.title == Self.warning }

        try stage.choose("Stop")
        try await settle { stage.menu.first?.title == "Pal control stopped" }
        stage.expect("Pal control stopped", warning: false, stopped: true)
        #expect(stage.controller.isStopped)
        #expect(stage.defaults.bool(forKey: InputSafety.pausedKey))
        stage.gate.open()
        await #expect(throws: DeviceProviderError.self) { try await typing.value }
        try await Task.sleep(for: .milliseconds(1_500))
        stage.expect("Pal control stopped", warning: false, stopped: true)

        try stage.choose("Resume")
        try await settle { stage.menu.first?.title == "Pal control resumed" }
        stage.expect("Pal control resumed", warning: false, stopped: false)
        #expect(!stage.defaults.bool(forKey: InputSafety.pausedKey))
        try await settle { stage.safety.statusItem == nil }
    }

    @Test("a stop from an earlier launch comes back as the icon with Resume")
    func stoppedAcrossLaunches() async throws {
        let stage = try Stage(linger: .milliseconds(50))
        defer { stage.close() }
        stage.defaults.set(true, forKey: InputSafety.pausedKey)
        stage.safety.start()
        try await settle { stage.safety.statusItem != nil }
        try await Task.sleep(for: .milliseconds(300))
        stage.expect("Pal control stopped", warning: false, stopped: true)
        #expect(stage.controller.isStopped)
    }

    @Test("missing artwork keeps the warning, status and controls", arguments: [nil, URL(filePath: "/nonexistent/pal.png")])
    func missingArtwork(artwork: URL?) throws {
        let stage = try Stage(artwork: artwork)
        defer { stage.close() }
        stage.safety.show(.began)
        stage.expect("Pal is controlling this Mac", warning: true, stopped: false)
    }
}
#endif
