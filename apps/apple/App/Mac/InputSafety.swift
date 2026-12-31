#if os(macOS)
import AppKit
import PalDevice

enum InputIndicatorStatus: Equatable {
    case controlling, stopped, resumed, idle

    var text: String {
        switch self {
        case .controlling: "Pal is controlling this Mac"
        case .stopped: "Pal control stopped"
        case .resumed: "Pal control resumed"
        case .idle: "Pal is not controlling this Mac"
        }
    }
}

@MainActor
final class InputSafety: NSObject {
    static let pausedKey = "dev.tsnanh.hermes.input-paused"

    private let controller: InputController
    private let defaults: UserDefaults
    private let linger: Duration
    private let artwork: URL?
    private var sendsInFlight = 0
    private(set) var statusItem: NSStatusItem?
    private let statusLine = NSMenuItem()
    private let stopItem = NSMenuItem(title: "Stop", action: #selector(InputSafety.stopTapped), keyEquivalent: "")
    private let resumeItem = NSMenuItem(title: "Resume", action: #selector(InputSafety.resumeTapped), keyEquivalent: "")
    private var monitors: [Any] = []
    private var detector = EscapeBurstDetector()
    private var hideTask: Task<Void, Never>?

    init(
        controller: InputController = .shared,
        defaults: UserDefaults = .standard,
        linger: Duration = .seconds(5),
        artwork: URL? = Bundle.main.url(forResource: "pal", withExtension: "png")
    ) {
        self.controller = controller
        self.defaults = defaults
        self.linger = linger
        self.artwork = artwork
    }

    func start() {
        guard monitors.isEmpty else { return }
        controller.observe { [weak self] activity in
            Task { @MainActor in self?.show(activity) }
        }
        let tag = CGEventInputSource.eventTag
        let escape: @Sendable (NSEvent) -> Void = { [weak self] event in
            guard event.keyCode == 53, event.cgEvent?.getIntegerValueField(.eventSourceUserData) != tag else { return }
            let time = event.timestamp
            Task { @MainActor in self?.pressedEscape(at: time) }
        }
        if let global = NSEvent.addGlobalMonitorForEvents(matching: .keyDown, handler: escape) { monitors.append(global) }
        if let local = NSEvent.addLocalMonitorForEvents(matching: .keyDown, handler: { event in // perf-lint: ok app-lifetime monitor installed once
            escape(event)
            return event
        }) { monitors.append(local) }
        if defaults.bool(forKey: Self.pausedKey) { controller.stop() }
    }

    private func pressedEscape(at time: TimeInterval) {
        guard detector.record(at: time) else { return }
        stopEverything()
    }

    @objc private func stopTapped() {
        stopEverything()
    }

    @objc private func resumeTapped() {
        defaults.set(false, forKey: Self.pausedKey)
        controller.rearm()
    }

    private func stopEverything() {
        defaults.set(true, forKey: Self.pausedKey)
        controller.stop()
    }

    func show(_ activity: InputActivity) {
        hideTask?.cancel()
        hideTask = nil
        switch activity {
        case .began: sendsInFlight += 1
        case .ended: sendsInFlight -= 1
        case .stopped, .resumed: break
        }
        let status: InputIndicatorStatus = if controller.isStopped {
            .stopped
        } else if sendsInFlight > 0 {
            .controlling
        } else if activity == .resumed {
            .resumed
        } else {
            .idle
        }
        render(status, on: statusItem ?? makeItem())
        guard status == .resumed || status == .idle else { return }
        hideTask = Task { [weak self, linger] in
            try? await Task.sleep(for: linger)
            guard !Task.isCancelled else { return }
            self?.hide()
        }
    }

    private func render(_ status: InputIndicatorStatus, on item: NSStatusItem) {
        item.button?.title = status == .controlling ? " \(status.text)" : ""
        item.button?.imagePosition = status == .controlling ? .imageLeading : .imageOnly
        item.button?.setAccessibilityLabel(status.text)
        statusLine.title = status.text
        stopItem.isEnabled = !controller.isStopped
        resumeItem.isEnabled = controller.isStopped
    }

    private func makeItem() -> NSStatusItem {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.image = Self.icon(from: artwork)
        item.button?.setAccessibilityIdentifier("inputControlIndicator")
        let menu = NSMenu()
        menu.autoenablesItems = false
        statusLine.isEnabled = false
        stopItem.target = self
        resumeItem.target = self
        menu.addItem(statusLine)
        menu.addItem(.separator())
        menu.addItem(stopItem)
        menu.addItem(resumeItem)
        item.menu = menu
        statusItem = item
        return item
    }

    nonisolated private static func icon(from artwork: URL?) -> NSImage? {
        guard let artwork, let art = NSImage(contentsOf: artwork) else {
            return NSImage(systemSymbolName: "cursorarrow.click.2", accessibilityDescription: nil)
        }
        return NSImage(size: NSSize(width: 18, height: 18), flipped: false) { rect in
            NSBezierPath(roundedRect: rect, xRadius: 4, yRadius: 4).addClip()
            art.draw(in: rect)
            return true
        }
    }

    private func hide() {
        guard let item = statusItem else { return }
        item.menu?.removeAllItems()
        NSStatusBar.system.removeStatusItem(item)
        statusItem = nil
    }
}
#endif
