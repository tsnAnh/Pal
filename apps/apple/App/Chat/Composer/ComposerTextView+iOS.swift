#if !os(macOS)
import PalBlackBox
import PalChat
import PalDesign
import SwiftUI
import UIKit

final class ComposerUITextView: UITextView, ComposerNativeText, ComposerFocusTarget, UIContextMenuInteractionDelegate, UIGestureRecognizerDelegate {
    var keyHandler: ComposerKeyHandler = { _ in false }
    var openReference: (String) -> Void = { _ in }
    var focusChanged: (Bool) -> Void = { _ in }
    var windowChanged: () -> Void = {}
    var appearanceChanged: () -> Void = {}
    var submit: () -> Void = {}
    var missingPaths: Set<String> = []
    var composerBotSpecs: [String: BotAvatarSpec] = [:]
    let placeholderLabel = UILabel()

    var composerStorage: NSTextStorage { textStorage }
    var composerHasMarkedText: Bool { markedTextRange != nil }
    var isComposerInWindow: Bool { window != nil }
    var isComposerFocused: Bool { isFirstResponder }
    var appearanceKey: String { "\(traitCollection.userInterfaceStyle.rawValue)-\(traitCollection.preferredContentSizeCategory.rawValue)" }

    func moveComposerFocus(_ focused: Bool) { _ = focused ? becomeFirstResponder() : resignFirstResponder() }
    func composerSelection() -> NSRange { selectedRange }
    func setComposerSelection(_ range: NSRange) { selectedRange = range }
    func composerRedraw() { placeholderLabel.isHidden = !textStorage.string.isEmpty }
    func composerResetTypingAttributes() { typingAttributes = composerRenderer(missing: missingPaths).baseAttributes }

    var composerFont: UIFont {
        UIFontMetrics(forTextStyle: .body).scaledFont(for: .systemFont(ofSize: PalTextStyle.composerField.size))
    }

    func composerRenderer(missing: Set<String>) -> ComposerRenderer {
        let ink = UIColor(PalTokens.textPrimary).resolvedColor(with: traitCollection)
        let font = composerFont
        return ComposerRenderer(
            font: font, labelFont: UIFont.systemFont(ofSize: font.pointSize, weight: .semibold), ink: ink, inkColor: ink.cgColor,
            scale: traitCollection.displayScale, isDark: traitCollection.userInterfaceStyle == .dark, missing: missing,
            botSpecs: composerBotSpecs
        )
    }

    func rawText(in range: NSRange) -> String {
        guard range.length > 0 else { return "" }
        var text = ""
        textStorage.enumerateAttribute(.attachment, in: range) { value, run, _ in
            if let attachment = value as? MentionAttachment {
                text += attachment.piece.raw
            } else {
                text += textStorage.attributedSubstring(from: run).string
            }
        }
        return text
    }

    override func copy(_ sender: Any?) {
        let range = selectedRange
        guard range.length > 0 else { return }
        UIPasteboard.general.string = rawText(in: range)
    }

    override func cut(_ sender: Any?) {
        copy(sender)
        replace(selectedTextRange ?? UITextRange(), withText: "")
    }

    override var accessibilityValue: String? {
        get { textStorage.composerDocument().draft }
        set {}
    }

    override func traitCollectionDidChange(_ previous: UITraitCollection?) {
        super.traitCollectionDidChange(previous)
        guard let previous, previous.userInterfaceStyle != traitCollection.userInterfaceStyle
            || previous.preferredContentSizeCategory != traitCollection.preferredContentSizeCategory
            || previous.displayScale != traitCollection.displayScale
        else { return }
        appearanceChanged()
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

    override func didMoveToWindow() {
        super.didMoveToWindow()
        windowChanged()
    }

    override func pressesBegan(_ presses: Set<UIPress>, with event: UIPressesEvent?) {
        guard markedTextRange == nil, presses.count == 1, let key = presses.first?.key, let mapped = Self.key(for: key) else {
            return super.pressesBegan(presses, with: event)
        }
        if keyHandler(ComposerKeyPress(key: mapped, modifiers: Self.modifiers(of: key))) { return }
        super.pressesBegan(presses, with: event)
    }

    func reference(at point: CGPoint) -> ComposerReference? {
        guard textStorage.length > 0 else { return nil }
        let local = CGPoint(x: point.x - textContainerInset.left, y: point.y - textContainerInset.top)
        let index = layoutManager.characterIndex(for: local, in: textContainer, fractionOfDistanceBetweenInsertionPoints: nil)
        guard index < textStorage.length, let attachment = textStorage.attribute(.attachment, at: index, effectiveRange: nil) as? MentionAttachment
        else { return nil }
        let rect = layoutManager.boundingRect(forGlyphRange: NSRange(location: layoutManager.glyphIndexForCharacter(at: index), length: 1), in: textContainer)
        return rect.contains(local) ? attachment.reference : nil
    }

    @objc func handleTap(_ recognizer: UITapGestureRecognizer) {
        BlackBox.shared.tap(input: BlackBoxInput.composer)
        guard let reference = reference(at: recognizer.location(in: self)), !missingPaths.contains(reference.path) else { return }
        openReference(reference.path)
    }

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
        true
    }

    func contextMenuInteraction(_ interaction: UIContextMenuInteraction, configurationForMenuAtLocation location: CGPoint) -> UIContextMenuConfiguration? {
        guard let reference = reference(at: location) else { return nil }
        let missing = missingPaths.contains(reference.path)
        return UIContextMenuConfiguration(identifier: nil, previewProvider: nil) { _ in
            var actions = [UIAction(title: reference.path, attributes: .disabled) { _ in }]
            if !missing {
                let open = UIAction(title: String(localized: "Open"), image: UIImage(systemName: "arrow.up.right.square")) { [weak self] _ in
                    self?.openReference(reference.path)
                }
                actions.append(open)
            }
            return UIMenu(children: actions)
        }
    }

    private static func key(for key: UIKey) -> ComposerKey? {
        switch key.keyCode {
        case .keyboardEscape: .escape
        case .keyboardUpArrow: .up
        case .keyboardDownArrow: .down
        case .keyboardTab: .tab
        case .keyboardReturnOrEnter, .keypadEnter: .return
        default: nil
        }
    }

    private static func modifiers(of key: UIKey) -> EventModifiers {
        var result: EventModifiers = []
        let flags = key.modifierFlags
        if flags.contains(.shift) { result.insert(.shift) }
        if flags.contains(.alternate) { result.insert(.option) }
        if flags.contains(.command) { result.insert(.command) }
        if flags.contains(.control) { result.insert(.control) }
        return result
    }
}

struct ComposerTextRepresentable: UIViewRepresentable {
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

    func makeUIView(context: Context) -> ComposerUITextView {
        let storage = NSTextStorage() // perf-lint: ok
        let layout = NSLayoutManager() // perf-lint: ok
        let container = NSTextContainer(size: CGSize(width: 0, height: CGFloat.greatestFiniteMagnitude)) // perf-lint: ok
        container.widthTracksTextView = true
        container.lineFragmentPadding = 0
        storage.addLayoutManager(layout)
        layout.addTextContainer(container)
        let view = ComposerUITextView(frame: .zero, textContainer: container)
        view.backgroundColor = .clear
        view.textContainerInset = .zero
        view.isScrollEnabled = false
        view.allowsEditingTextAttributes = false
        view.returnKeyType = .send
        view.autocorrectionType = .default
        view.delegate = context.coordinator
        view.accessibilityIdentifier = "composerField"
        view.placeholderLabel.numberOfLines = 0
        view.placeholderLabel.lineBreakMode = .byWordWrapping
        view.placeholderLabel.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(view.placeholderLabel)
        NSLayoutConstraint.activate([
            view.placeholderLabel.leadingAnchor.constraint(equalTo: view.contentLayoutGuide.leadingAnchor),
            view.placeholderLabel.topAnchor.constraint(equalTo: view.contentLayoutGuide.topAnchor),
            view.placeholderLabel.widthAnchor.constraint(equalTo: view.frameLayoutGuide.widthAnchor),
        ])
        view.addInteraction(UIContextMenuInteraction(delegate: view))
        let tap = UITapGestureRecognizer(target: view, action: #selector(ComposerUITextView.handleTap(_:)))
        tap.cancelsTouchesInView = false
        tap.delegate = view
        view.addGestureRecognizer(tap)
        context.coordinator.attach(view: view, parent: self)
        return view
    }

    func updateUIView(_ view: ComposerUITextView, context: Context) {
        context.coordinator.update(self)
    }

    func sizeThatFits(_ proposal: ProposedViewSize, uiView: ComposerUITextView, context: Context) -> CGSize? {
        context.coordinator.size(forWidth: proposal.width ?? 300, lineLimit: lineLimit)
    }
}

@MainActor
final class ComposerTextCoordinator: NSObject, UITextViewDelegate {
    private var core: ComposerTextCore?
    private var focus: ComposerFocus?
    private var parent: ComposerTextRepresentable?
    private weak var view: ComposerUITextView?

    func attach(view: ComposerUITextView, parent: ComposerTextRepresentable) {
        self.view = view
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
        view.placeholderLabel.attributedText = NSAttributedString(string: new.placeholder, attributes: [
            .font: view.composerFont, .foregroundColor: UIColor(PalTokens.textTertiary),
        ])
        view.placeholderLabel.accessibilityElementsHidden = true
        view.accessibilityLabel = new.placeholder
        core.update(missing: new.missing, bots: new.bots)
        focus?.update(new.$isFocused)
    }

    func size(forWidth width: CGFloat, lineLimit: ClosedRange<Int>) -> CGSize {
        guard let view else { return .zero }
        let line = ceil(view.composerFont.lineHeight)
        let fitting = CGSize(width: width, height: CGFloat.greatestFiniteMagnitude)
        let typed = ceil(view.sizeThatFits(fitting).height)
        let used = view.textStorage.length == 0 ? max(typed, ceil(view.placeholderLabel.sizeThatFits(fitting).height)) : typed
        let height = min(max(used, line * CGFloat(lineLimit.lowerBound)), line * CGFloat(lineLimit.upperBound))
        view.isScrollEnabled = used > height
        return CGSize(width: width, height: height)
    }

    func textViewDidChange(_ textView: UITextView) {
        core?.textChanged()
        view?.composerRedraw()
    }

    func textViewDidChangeSelection(_ textView: UITextView) {
        core?.selectionChanged()
    }

    func textView(_ textView: UITextView, shouldChangeTextIn range: NSRange, replacementText replacement: String) -> Bool {
        guard replacement == "\n", textView.markedTextRange == nil, ComposerInput.platform == .touch else { return true }
        parent?.onSubmit()
        return false
    }
}
#endif
