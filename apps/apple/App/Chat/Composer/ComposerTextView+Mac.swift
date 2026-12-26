#if os(macOS)
import AppKit
import PalBlackBox
import PalChat
import PalDesign
import SwiftUI

final class ComposerNSTextView: NSTextView, ComposerNativeText, ComposerFocusTarget {
    var keyHandler: ComposerKeyHandler = { _ in false }
    var openReference: (String) -> Void = { _ in }
    var focusChanged: (Bool) -> Void = { _ in }
    var windowChanged: () -> Void = {}
    var appearanceChanged: () -> Void = {}
    var missingPaths: Set<String> = []
    var composerBotSpecs: [String: BotAvatarSpec] = [:]
    var placeholder = NSAttributedString()

    var composerStorage: NSTextStorage { textStorage ?? NSTextStorage() } // perf-lint: ok
    var composerHasMarkedText: Bool { hasMarkedText() }
    var isComposerInWindow: Bool { window != nil }
    var isComposerFocused: Bool { window?.firstResponder === self }
    var appearanceKey: String { effectiveAppearance.name.rawValue }

    func moveComposerFocus(_ focused: Bool) { window?.makeFirstResponder(focused ? self : nil) }
    func composerSelection() -> NSRange { selectedRange() }
    func setComposerSelection(_ range: NSRange) { setSelectedRange(range) }
    func composerRedraw() { needsDisplay = true }
    func composerResetTypingAttributes() { typingAttributes = composerRenderer(missing: missingPaths).baseAttributes }

    func composerRenderer(missing: Set<String>) -> ComposerRenderer {
        var ink = NSColor.labelColor
        effectiveAppearance.performAsCurrentDrawingAppearance {
            ink = NSColor(PalTokens.textPrimary).usingColorSpace(.sRGB) ?? ink
        }
        let font = NSFont.systemFont(ofSize: PalTextStyle.composerField.size)
        return ComposerRenderer(
            font: font, labelFont: .systemFont(ofSize: font.pointSize, weight: .semibold), ink: ink, inkColor: ink.cgColor,
            scale: window?.backingScaleFactor ?? NSScreen.main?.backingScaleFactor ?? 2,
            isDark: effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua, missing: missing, botSpecs: composerBotSpecs
        )
    }

    override var writablePasteboardTypes: [NSPasteboard.PasteboardType] { [.string] }
    override var readablePasteboardTypes: [NSPasteboard.PasteboardType] { [.string] }

    override func registerForDraggedTypes(_ newTypes: [NSPasteboard.PasteboardType]) {}

    override func scroll(_ point: NSPoint) {
        if window?.firstResponder === self { super.scroll(point) }
    }

    func rawText(in range: NSRange) -> String {
        guard let storage = textStorage, range.length > 0 else { return "" }
        var text = ""
        storage.enumerateAttribute(.attachment, in: range) { value, run, _ in
            if let attachment = value as? MentionAttachment {
                text += attachment.piece.raw
            } else {
                text += storage.attributedSubstring(from: run).string
            }
        }
        return text
    }

    override func writeSelection(to pboard: NSPasteboard, type: NSPasteboard.PasteboardType) -> Bool {
        guard type == .string else { return false }
        let range = selectedRange()
        guard range.length > 0 else { return false }
        return pboard.setString(rawText(in: range), forType: .string)
    }

    override func becomeFirstResponder() -> Bool {
        let accepted = super.becomeFirstResponder()
        if accepted {
            BlackBox.shared.focus(input: BlackBoxInput.composer)
            focusChanged(true)
        }
        return accepted
    }

    override func resignFirstResponder() -> Bool {
        let resigned = super.resignFirstResponder()
        if resigned {
            BlackBox.shared.focus(input: nil)
            focusChanged(false)
        }
        return resigned
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        windowChanged()
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        appearanceChanged()
    }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        guard string.isEmpty, !hasMarkedText() else { return }
        placeholder.draw(at: NSPoint(x: textContainerInset.width + (textContainer?.lineFragmentPadding ?? 0), y: textContainerInset.height))
    }

    override func keyDown(with event: NSEvent) {
        guard !hasMarkedText(), let key = Self.key(for: event) else { return super.keyDown(with: event) }
        if keyHandler(ComposerKeyPress(key: key, modifiers: Self.modifiers(of: event))) { return }
        if key == .tab {
            let backwards = event.modifierFlags.contains(.shift)
            if backwards { window?.selectPreviousKeyView(self) } else { window?.selectNextKeyView(self) }
            return
        }
        super.keyDown(with: event)
    }

    override func mouseDown(with event: NSEvent) {
        BlackBox.shared.tap(input: BlackBoxInput.composer)
        if let path = openablePath(at: convert(event.locationInWindow, from: nil)) {
            openReference(path)
            return
        }
        super.mouseDown(with: event)
    }

    private func openablePath(at point: NSPoint) -> String? {
        guard let layoutManager, let container = textContainer, let storage = textStorage, storage.length > 0 else { return nil }
        let origin = textContainerOrigin
        let local = NSPoint(x: point.x - origin.x, y: point.y - origin.y)
        let index = layoutManager.characterIndex(for: local, in: container, fractionOfDistanceBetweenInsertionPoints: nil)
        guard index < storage.length, let attachment = storage.attribute(.attachment, at: index, effectiveRange: nil) as? MentionAttachment,
              let reference = attachment.reference, !missingPaths.contains(reference.path)
        else { return nil }
        let glyph = layoutManager.glyphIndexForCharacter(at: index)
        let rect = layoutManager.boundingRect(forGlyphRange: NSRange(location: glyph, length: 1), in: container)
        return rect.contains(local) ? reference.path : nil
    }

    private static func key(for event: NSEvent) -> ComposerKey? {
        switch event.keyCode {
        case 53: .escape
        case 126: .up
        case 125: .down
        case 48: .tab
        case 36, 76: .return
        default: nil
        }
    }

    private static func modifiers(of event: NSEvent) -> EventModifiers {
        var result: EventModifiers = []
        let flags = event.modifierFlags
        if flags.contains(.shift) { result.insert(.shift) }
        if flags.contains(.option) { result.insert(.option) }
        if flags.contains(.command) { result.insert(.command) }
        if flags.contains(.control) { result.insert(.control) }
        return result
    }
}

struct ComposerTextRepresentable: NSViewRepresentable {
    @Binding var text: String
    @Binding var selection: TextSelection?
    @Binding var isFocused: Bool
    let bots: ComposerBots
    let missing: Set<String>
    let placeholder: String
    let lineLimit: ClosedRange<Int>
    let onKey: ComposerKeyHandler
    let onSubmit: () -> Void
    let open: (String) -> Void

    func makeCoordinator() -> ComposerTextCoordinator { ComposerTextCoordinator() }

    func makeNSView(context: Context) -> NSScrollView {
        let storage = NSTextStorage() // perf-lint: ok
        let layout = NSLayoutManager() // perf-lint: ok
        let container = NSTextContainer(size: NSSize(width: 0, height: CGFloat.greatestFiniteMagnitude)) // perf-lint: ok
        container.lineFragmentPadding = 0
        container.widthTracksTextView = true
        storage.addLayoutManager(layout)
        layout.addTextContainer(container)
        let view = ComposerNSTextView(frame: .zero, textContainer: container)
        view.isRichText = false
        view.importsGraphics = false
        view.allowsUndo = true
        view.drawsBackground = false
        view.isAutomaticLinkDetectionEnabled = false
        view.isAutomaticDataDetectionEnabled = false
        view.isAutomaticQuoteSubstitutionEnabled = false
        view.isAutomaticDashSubstitutionEnabled = false
        view.textContainerInset = .zero
        view.isHorizontallyResizable = false
        view.isVerticallyResizable = true
        view.autoresizingMask = [.width]
        view.focusRingType = .none
        view.setAccessibilityIdentifier("composerField")
        view.setAccessibilityLabel(placeholder)
        view.delegate = context.coordinator
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = false
        scroll.hasHorizontalScroller = false
        scroll.borderType = .noBorder
        scroll.automaticallyAdjustsContentInsets = false
        scroll.documentView = view
        context.coordinator.attach(view: view, scroll: scroll, parent: self)
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        context.coordinator.update(self)
    }

    func sizeThatFits(_ proposal: ProposedViewSize, nsView: NSScrollView, context: Context) -> CGSize? {
        context.coordinator.size(forWidth: proposal.width ?? 300, lineLimit: lineLimit)
    }
}

@MainActor
final class ComposerTextCoordinator: NSObject, NSTextViewDelegate {
    private var core: ComposerTextCore?
    private var focus: ComposerFocus?
    private var parent: ComposerTextRepresentable?
    private weak var view: ComposerNSTextView?
    private weak var scroll: NSScrollView?

    func attach(view: ComposerNSTextView, scroll: NSScrollView, parent: ComposerTextRepresentable) {
        self.view = view
        self.scroll = scroll
        self.parent = parent
        let core = ComposerTextCore(text: parent.$text, selection: parent.$selection)
        core.attach(view)
        self.core = core
        view.keyHandler = { [weak self] press in self?.parent?.onKey(press) ?? false }
        view.openReference = { [weak self] path in self?.parent?.open(path) }
        let focus = ComposerFocus(target: view, binding: parent.$isFocused)
        self.focus = focus
        view.focusChanged = { [weak focus] _ in focus?.responderChanged() }
        view.windowChanged = { [weak focus] in focus?.windowChanged() }
        view.appearanceChanged = { [weak self] in self?.core?.rerender() }
    }

    func update(_ new: ComposerTextRepresentable) {
        parent = new
        guard let view, let core else { return }
        core.text = new.$text
        core.selection = new.$selection
        view.missingPaths = new.missing
        let placeholder = NSAttributedString(string: new.placeholder, attributes: [
            .font: NSFont.systemFont(ofSize: PalTextStyle.composerField.size), .foregroundColor: NSColor(PalTokens.textTertiary),
        ])
        if view.placeholder != placeholder {
            view.placeholder = placeholder
            view.setAccessibilityLabel(new.placeholder)
            view.needsDisplay = true
        }
        core.update(missing: new.missing, bots: new.bots)
        focus?.update(new.$isFocused)
    }

    func size(forWidth width: CGFloat, lineLimit: ClosedRange<Int>) -> CGSize {
        guard let view, let layout = view.layoutManager, let container = view.textContainer, let scroll else { return .zero }
        let measured = width.isFinite ? width : max(scroll.frame.width, 1)
        view.setFrameSize(NSSize(width: measured, height: view.frame.height))
        container.containerSize = NSSize(width: measured, height: CGFloat.greatestFiniteMagnitude)
        layout.ensureLayout(for: container) // perf-lint: ok
        let line = ceil(layout.defaultLineHeight(for: NSFont.systemFont(ofSize: PalTextStyle.composerField.size)))
        let used = ceil(layout.usedRect(for: container).height) // perf-lint: ok
        let height = min(max(used, line * CGFloat(lineLimit.lowerBound)), line * CGFloat(lineLimit.upperBound))
        scroll.hasVerticalScroller = used > height
        return CGSize(width: width, height: height)
    }

    func textDidChange(_ notification: Notification) {
        core?.textChanged()
    }

    func textViewDidChangeSelection(_ notification: Notification) {
        core?.selectionChanged()
    }
}
#endif
