#if os(macOS)
import AppKit
import PalChat
import SwiftUI

@MainActor
final class AttachmentPasteMonitor {
    weak var window: NSWindow?
    var intake: IntakeHandler = { _ in }
    var pasteboard: NSPasteboard = .general
    var menu: AttachmentPasteMenu = .shared
    private var monitor: Any?

    var offersAttachment: Bool {
        guard let window, window.isKeyWindow, window.attachedSheet == nil, NSApp.modalWindow == nil else { return false }
        return DropSource.pasteIsAttachment(items: AttachmentDropView.items(of: pasteboard))
    }

    func start() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in // key-steal: ok
            let consumed = MainActor.assumeIsolated { self?.handle(event) ?? false }
            return consumed ? nil : event
        }
        menu.register(self)
    }

    func stop() {
        guard let monitor else { return }
        NSEvent.removeMonitor(monitor)
        self.monitor = nil
        menu.unregister(self)
    }

    func handle(_ event: NSEvent) -> Bool {
        guard event.window === window,
              event.modifierFlags.intersection(.deviceIndependentFlagsMask).subtracting(.capsLock) == .command,
              event.charactersIgnoringModifiers?.lowercased() == "v"
        else { return false }
        return pasteAttachment()
    }

    func pasteAttachment() -> Bool {
        guard offersAttachment else { return false }
        return AttachmentIntake.receive(payloads: AttachmentDropView.payloads(from: pasteboard, receivingPromises: false), intake: intake)
    }
}

@MainActor
final class AttachmentPasteMenu: NSObject, NSMenuItemValidation {
    static let shared = AttachmentPasteMenu()

    var mainMenu: () -> NSMenu? = { NSApp.mainMenu }
    private let monitors = NSHashTable<AttachmentPasteMonitor>.weakObjects()
    private let adopted = NSHashTable<NSMenuItem>.weakObjects()
    private var trackingObserver: NSObjectProtocol?

    func register(_ monitor: AttachmentPasteMonitor) {
        monitors.add(monitor)
        adopt()
        guard trackingObserver == nil else { return }
        trackingObserver = NotificationCenter.default.addObserver(forName: NSMenu.didBeginTrackingNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.adopt() }
        }
    }

    func unregister(_ monitor: AttachmentPasteMonitor) {
        monitors.remove(monitor)
        guard monitors.count == 0 else { return }
        for item in adopted.allObjects where item.target === self { item.target = nil }
        adopted.removeAllObjects()
        if let trackingObserver { NotificationCenter.default.removeObserver(trackingObserver) }
        trackingObserver = nil
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if activeMonitor != nil { return true }
        let target = item.action.flatMap { NSApp.target(forAction: $0, to: nil, from: item) }
        return (target as? NSUserInterfaceValidations)?.validateUserInterfaceItem(item) ?? (target != nil)
    }

    @objc func paste(_ sender: Any?) {
        if activeMonitor?.pasteAttachment() == true { return }
        NSApp.sendAction(#selector(NSText.paste(_:)), to: nil, from: sender)
    }

    private var activeMonitor: AttachmentPasteMonitor? {
        monitors.allObjects.first { $0.offersAttachment }
    }

    private func adopt() {
        guard let menu = mainMenu() else { return }
        for item in Self.pasteItems(in: menu) where item.target == nil {
            item.target = self
            adopted.add(item)
        }
    }

    private static func pasteItems(in menu: NSMenu) -> [NSMenuItem] {
        menu.items.flatMap { item -> [NSMenuItem] in
            let nested = item.submenu.map(pasteItems(in:)) ?? []
            return item.action == #selector(NSText.paste(_:)) ? nested + [item] : nested
        }
    }
}

struct AttachmentPasteKey: ViewModifier {
    let intake: IntakeHandler
    @State private var monitor = AttachmentPasteMonitor()

    func body(content: Content) -> some View {
        content
            .background(MacWindowAnchor { monitor.window = $0 })
            .onAppear {
                monitor.intake = intake
                monitor.start()
            }
            .onDisappear { monitor.stop() }
    }
}
#endif
