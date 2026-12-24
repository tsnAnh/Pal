#if os(macOS)
import AppKit
import PalBlackBox
import PalChat
import SwiftUI
import Testing

@testable import Pal

@MainActor
private final class DraftBox {
    var text: String
    var selection: TextSelection?
    var focused = false
    init(_ text: String) { self.text = text }
}

@MainActor
private struct Harness {
    let box: DraftBox
    let window: NSWindow
    let view: ComposerNSTextView

    init(draft: String, bots: ComposerBots = ComposerBots()) throws {
        let box = DraftBox(draft)
        let root = ComposerTextField(
            text: Binding(get: { box.text }, set: { box.text = $0 }),
            selection: Binding(get: { box.selection }, set: { box.selection = $0 }),
            isFocused: Binding(get: { box.focused }, set: { box.focused = $0 }),
            bots: bots, placeholder: "Message", lineLimit: 1...6, onKey: { _ in false }, onSubmit: {}
        )
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 420, height: 120), styleMask: [.titled], backing: .buffered, defer: false)
        let host = NSHostingView(rootView: root)
        host.frame = NSRect(x: 0, y: 0, width: 420, height: 120)
        window.contentView = host
        window.layoutIfNeeded()
        host.layoutSubtreeIfNeeded()
        guard let view = Self.find(in: host) else { throw HarnessError.noField }
        window.makeFirstResponder(view)
        self.box = box
        self.window = window
        self.view = view
    }

    private static func find(in view: NSView) -> ComposerNSTextView? {
        if let field = view as? ComposerNSTextView { return field }
        return view.subviews.lazy.compactMap { find(in: $0) }.first
    }

    var attachmentCount: Int {
        var count = 0
        let storage = view.composerStorage
        storage.enumerateAttribute(.attachment, in: NSRange(location: 0, length: storage.length)) { value, _, _ in
            if value is MentionAttachment { count += 1 }
        }
        return count
    }

    var botMentions: [ComposerBotMention] {
        view.composerStorage.composerDocument().pieces.compactMap { if case .bot(let bot) = $0 { bot } else { nil } }
    }

    func placeCaret(afterRaw offset: Int) {
        let document = view.composerStorage.composerDocument()
        view.setSelectedRange(NSRange(location: document.displayOffset(forRaw: offset), length: 0))
    }

    enum HarnessError: Error { case noField }
}

@MainActor
struct ComposerFieldTests {
    private static let draft = "see @file:/work/a/b.swift now"

    @Test func storedValueRoundTripsThroughTheField() throws {
        let harness = try Harness(draft: Self.draft)
        #expect(harness.attachmentCount == 1)
        #expect(harness.view.composerStorage.composerDocument().draft == Self.draft)
        #expect(harness.view.string.contains("@file:") == false)
        #expect(harness.box.text == Self.draft)
    }

    @Test func backspaceRemovesTheWholeReference() throws {
        let harness = try Harness(draft: Self.draft)
        let end = ("see @file:/work/a/b.swift" as NSString).length
        harness.placeCaret(afterRaw: end)
        harness.view.deleteBackward(nil)
        #expect(harness.attachmentCount == 0)
        #expect(harness.box.text == "see  now")
    }

    @Test func caretStepsOverTheReferenceInOneMove() throws {
        let harness = try Harness(draft: Self.draft)
        let before = ("see " as NSString).length
        harness.placeCaret(afterRaw: before)
        harness.view.moveRight(nil)
        let document = harness.view.composerStorage.composerDocument()
        #expect(document.rawOffset(forDisplay: harness.view.selectedRange().location) == ("see @file:/work/a/b.swift" as NSString).length)
    }

    @Test func pastedReferenceBecomesAnAttachmentAndKeepsRawText() throws {
        let harness = try Harness(draft: "look at ")
        harness.view.setSelectedRange(NSRange(location: harness.view.composerStorage.length, length: 0))
        let board = NSPasteboard.withUniqueName()
        board.setString("@file:/work/a/b.swift ", forType: .string)
        #expect(harness.view.readSelection(from: board, type: .string))
        #expect(harness.attachmentCount == 1)
        #expect(harness.box.text == "look at @file:/work/a/b.swift ")
    }

    @Test func unfinishedReferenceStaysPlainTextUntilSeparated() throws {
        let harness = try Harness(draft: "")
        harness.view.insertText("@file:/work/a/b.swift", replacementRange: NSRange(location: 0, length: 0))
        #expect(harness.attachmentCount == 0)
        harness.view.insertText(" ", replacementRange: harness.view.selectedRange())
        #expect(harness.attachmentCount == 1)
        #expect(harness.box.text == "@file:/work/a/b.swift ")
    }

    @Test func typedSlashCommandPublishesDraftAndCaretForTheMenus() throws {
        let harness = try Harness(draft: "")
        harness.view.insertText("/he", replacementRange: NSRange(location: 0, length: 0))
        #expect(harness.box.text == "/he")
        guard let selection = harness.box.selection, case .selection(let range) = selection.indices else {
            Issue.record("caret was not published")
            return
        }
        #expect(range.lowerBound.utf16Offset(in: harness.box.text) == 3)
    }

    @Test func caretAfterAReferencePublishesItsRawOffset() throws {
        let harness = try Harness(draft: Self.draft)
        let end = ("see @file:/work/a/b.swift" as NSString).length
        harness.placeCaret(afterRaw: end)
        guard let selection = harness.box.selection, case .selection(let range) = selection.indices else {
            Issue.record("caret was not published")
            return
        }
        #expect(range.lowerBound.utf16Offset(in: harness.box.text) == end)
    }

    @Test func copyWritesTheRawReference() throws {
        let harness = try Harness(draft: Self.draft)
        harness.view.selectAll(nil)
        let board = NSPasteboard.withUniqueName()
        #expect(harness.view.writeSelection(to: board, type: .string))
        #expect(board.string(forType: .string) == Self.draft)
    }

    private static let atlas = ComposerBots(mentions: [ComposerMention(botID: "atlas-bot", name: "Atlas", offset: 0)])

    @Test func taggedBotRendersAsOneAttachmentCarryingTheBotID() throws {
        let harness = try Harness(draft: "Atlas can you look", bots: Self.atlas)
        #expect(harness.botMentions == [ComposerBotMention(botID: "atlas-bot", name: "Atlas")])
        #expect(harness.view.composerStorage.length == "Atlas can you look".utf16.count - "Atlas".utf16.count + 1)
        #expect(harness.view.composerStorage.composerDocument().draft == "Atlas can you look")
        #expect(harness.view.composerStorage.composerDocument().mentions == Self.atlas.mentions)
        #expect(harness.box.text == "Atlas can you look")
    }

    @Test func backspaceRemovesTheWholeBotMention() throws {
        let harness = try Harness(draft: "Atlas can you look", bots: Self.atlas)
        harness.placeCaret(afterRaw: "Atlas".utf16.count)
        harness.view.deleteBackward(nil)
        #expect(harness.botMentions.isEmpty)
        #expect(harness.box.text == " can you look")
    }

    @Test func botWithoutARosterEntryStillRendersItsNameWithANeutralAvatar() throws {
        let harness = try Harness(draft: "Atlas hi", bots: Self.atlas)
        let attachment = harness.view.composerStorage.attribute(.attachment, at: 0, effectiveRange: nil) as? MentionAttachment
        #expect(attachment?.image != nil)
        #expect((attachment?.bounds.width ?? 0) > 0)
    }

    @Test func fileAndBotMentionsShareOneLine() throws {
        let draft = "Atlas read @file:/work/a/b.swift now"
        let harness = try Harness(draft: draft, bots: Self.atlas)
        #expect(harness.attachmentCount == 2)
        #expect(harness.botMentions.count == 1)
        #expect(harness.box.text == draft)
    }

    @Test func typingBeforeABotMentionKeepsItAttached() throws {
        let harness = try Harness(draft: "Atlas hi", bots: Self.atlas)
        harness.view.setSelectedRange(NSRange(location: 0, length: 0))
        harness.view.insertText("so ", replacementRange: NSRange(location: 0, length: 0))
        #expect(harness.botMentions.count == 1)
        #expect(harness.box.text == "so Atlas hi")
    }

    @Test func aClickAndTheKeyboardFocusReachTheBlackBox() throws {
        let harness = try Harness(draft: "")
        harness.window.makeFirstResponder(nil)
        let click = try #require(NSEvent.mouseEvent(
            with: .leftMouseDown, location: NSPoint(x: 10, y: 10), modifierFlags: [], timestamp: 0,
            windowNumber: harness.window.windowNumber, context: nil, eventNumber: 0, clickCount: 1, pressure: 1
        ))
        let release = try #require(NSEvent.mouseEvent(
            with: .leftMouseUp, location: NSPoint(x: 10, y: 10), modifierFlags: [], timestamp: 0,
            windowNumber: harness.window.windowNumber, context: nil, eventNumber: 0, clickCount: 1, pressure: 0
        ))
        harness.window.postEvent(release, atStart: false)
        harness.view.mouseDown(with: click)
        harness.window.makeFirstResponder(harness.view)
        let events = BlackBox.shared.snapshot().entries.map(\.event)
        #expect(events.contains(.tap(input: BlackBoxInput.composer)))
        #expect(events.contains(.focus(input: BlackBoxInput.composer)))
        #expect(events.contains(.focus(input: nil)))
    }
}
#endif
