#if os(macOS)
import AppKit
import PalChat
import SwiftUI

@MainActor
final class AttachmentPasteMonitor {
    weak var window: NSWindow?
    var intake: IntakeHandler = { _ in }
    var pasteboard: NSPasteboard = .general
    private var monitor: Any?

    func start() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in // key-steal: ok
            let consumed = MainActor.assumeIsolated { self?.handle(event) ?? false }
            return consumed ? nil : event
        }
    }

    func stop() {
        guard let monitor else { return }
        NSEvent.removeMonitor(monitor)
        self.monitor = nil
    }

    func handle(_ event: NSEvent) -> Bool {
        guard let window, event.window === window, window.isKeyWindow, window.attachedSheet == nil, NSApp.modalWindow == nil,
              event.modifierFlags.intersection(.deviceIndependentFlagsMask).subtracting(.capsLock) == .command,
              event.charactersIgnoringModifiers?.lowercased() == "v",
              DropSource.pasteIsAttachment(items: AttachmentDropView.items(of: pasteboard))
        else { return false }
        return AttachmentIntake.receive(payloads: AttachmentDropView.payloads(from: pasteboard, receivingPromises: false), intake: intake)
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
