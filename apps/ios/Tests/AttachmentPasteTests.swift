#if os(macOS)
import AppKit
import PalChat
import Testing
import UniformTypeIdentifiers

@testable import Pal

@MainActor
@Suite("Attachment paste", .serialized)
struct AttachmentPasteTests {
    private final class KeyWindow: NSWindow {
        override var canBecomeKey: Bool { true }
        override var isKeyWindow: Bool { true }
    }

    private final class Batches {
        var received: [DropBatch] = []
    }

    @MainActor
    private struct Stage {
        let window: KeyWindow
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 200, height: 24))
        let monitor = AttachmentPasteMonitor()
        let pasteboard = NSPasteboard(name: NSPasteboard.Name("dev.tsnanh.pal.paste-tests-\(UUID().uuidString)"))
        let batches = Batches()

        init() {
            window = KeyWindow(contentRect: NSRect(x: 0, y: 0, width: 300, height: 100), styleMask: [.titled], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.contentView?.addSubview(field)
            window.makeFirstResponder(field)
            monitor.window = window
            monitor.pasteboard = pasteboard
            let batches = batches
            monitor.intake = { batches.received.append($0) }
        }

        func close() {
            pasteboard.releaseGlobally()
            window.close()
        }

        func key(_ characters: String, modifiers: NSEvent.ModifierFlags = [.command]) -> NSEvent {
            NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: modifiers, timestamp: 0, windowNumber: window.windowNumber,
                context: nil, characters: characters, charactersIgnoringModifiers: characters, isARepeat: false, keyCode: 9
            ) ?? NSEvent()
        }

        func write(_ build: (NSPasteboardItem) -> Void) {
            pasteboard.clearContents()
            let item = NSPasteboardItem()
            build(item)
            pasteboard.writeObjects([item])
        }

        func settled() async -> [DropBatch] {
            try? await Task.sleep(for: .milliseconds(200))
            return batches.received
        }
    }

    private func pngData() throws -> Data {
        let image = NSImage(size: NSSize(width: 4, height: 4), flipped: false) { rect in
            NSColor.red.setFill()
            rect.fill()
            return true
        }
        let tiff = try #require(image.tiffRepresentation)
        return try #require(NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]))
    }

    @Test("Cmd+V in the focused composer attaches a pasted screenshot")
    func screenshotAttaches() async throws {
        let stage = Stage()
        let png = try pngData()
        stage.write { $0.setData(png, forType: .png) }
        #expect(stage.window.firstResponder is NSText)
        #expect(stage.monitor.handle(stage.key("v")))
        let batches = await stage.settled()
        #expect(batches.count == 1)
        #expect(batches.first?.images == [png])
        stage.close()
    }

    @Test("Cmd+V in the focused composer attaches a copied Finder file")
    func fileAttaches() async throws {
        let stage = Stage()
        let directory = FileManager.default.temporaryDirectory.appending(path: "paste-tests-\(UUID().uuidString)", directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let file = directory.appending(path: "note.txt")
        try Data("hello".utf8).write(to: file)
        stage.write {
            $0.setString(file.absoluteString, forType: .fileURL)
            $0.setString(file.lastPathComponent, forType: .string)
        }
        #expect(stage.monitor.handle(stage.key("v")))
        let batches = await stage.settled()
        #expect(batches.first?.files.map(\.lastPathComponent) == ["note.txt"])
        stage.close()
        try? FileManager.default.removeItem(at: directory)
    }

    @Test("pasted text is left to the field")
    func textPastes() async throws {
        let stage = Stage()
        let png = try pngData()
        stage.write { $0.setString("hello", forType: .string) }
        #expect(!stage.monitor.handle(stage.key("v")))
        stage.write {
            $0.setString("<b>hello</b>", forType: .html)
            $0.setString("hello", forType: .string)
            $0.setData(png, forType: .png)
        }
        #expect(!stage.monitor.handle(stage.key("v")))
        #expect(await stage.settled().isEmpty)
        stage.close()
    }

    @Test("only Cmd+V in the chat's own key window pastes an attachment")
    func otherKeysPass() async throws {
        let stage = Stage()
        let png = try pngData()
        stage.write { $0.setData(png, forType: .png) }
        #expect(!stage.monitor.handle(stage.key("c")))
        #expect(!stage.monitor.handle(stage.key("v", modifiers: [])))
        #expect(!stage.monitor.handle(stage.key("v", modifiers: [.command, .shift])))
        stage.monitor.window = nil
        #expect(!stage.monitor.handle(stage.key("v")))
        #expect(await stage.settled().isEmpty)
        stage.close()
    }
}
#endif
