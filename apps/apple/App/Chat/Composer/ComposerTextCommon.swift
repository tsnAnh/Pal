import CoreText
import PalChat
import PalDesign
import SwiftUI

#if os(macOS)
import AppKit

typealias ComposerFont = NSFont
typealias ComposerColor = NSColor
typealias ComposerImage = NSImage
#else
import UIKit

typealias ComposerFont = UIFont
typealias ComposerColor = UIColor
typealias ComposerImage = UIImage
#endif

enum ComposerKey: Equatable {
    case escape
    case up
    case down
    case tab
    case `return`
}

struct ComposerKeyPress {
    let key: ComposerKey
    let modifiers: EventModifiers
}

typealias ComposerKeyHandler = @MainActor (ComposerKeyPress) -> Bool

struct ComposerBots: Equatable {
    var mentions: [ComposerMention] = []
    var specs: [String: BotAvatarSpec] = [:]
}

final class MentionAttachment: NSTextAttachment {
    let piece: ComposerDocument.Piece

    var reference: ComposerReference? {
        if case .reference(let reference) = piece { reference } else { nil }
    }

    init(piece: ComposerDocument.Piece) {
        self.piece = piece
        super.init(data: nil, ofType: nil)
    }

    required init?(coder: NSCoder) {
        return nil
    }
}

@MainActor
struct ComposerRenderer {
    static let referenceKey = NSAttributedString.Key("dev.tsnanh.pal.composerReference")

    let font: ComposerFont
    let labelFont: ComposerFont
    let ink: ComposerColor
    let inkColor: CGColor
    let scale: CGFloat
    let isDark: Bool
    let missing: Set<String>
    let botSpecs: [String: BotAvatarSpec]

    var baseAttributes: [NSAttributedString.Key: Any] {
        [.font: font, .foregroundColor: ink]
    }

    func attributed(_ document: ComposerDocument) -> NSAttributedString {
        let result = NSMutableAttributedString()
        for piece in document.pieces {
            switch piece {
            case .text(let text):
                result.append(NSAttributedString(string: text, attributes: baseAttributes))
            case .reference(let reference):
                result.append(attachmentString(for: .reference(reference), chip: fileChip(for: reference), toolTip: reference.path))
            case .bot(let bot):
                result.append(attachmentString(for: .bot(bot), chip: botChip(for: bot), toolTip: bot.name))
            }
        }
        return result
    }

    private func attachmentString(for piece: ComposerDocument.Piece, chip: FileMentionChip?, toolTip: String) -> NSAttributedString {
        let attachment = MentionAttachment(piece: piece)
        if let chip {
            attachment.image = Self.image(from: chip)
            attachment.bounds = CGRect(x: 0, y: -chip.baselineFromBottom, width: chip.size.width, height: chip.size.height)
        }
        var attributes = baseAttributes
        attributes[Self.referenceKey] = piece.raw
        #if os(macOS)
        attributes[.toolTip] = toolTip
        #endif
        let string = NSMutableAttributedString(attachment: attachment)
        string.addAttributes(attributes, range: NSRange(location: 0, length: string.length))
        return string
    }

    private var chipStyle: FileMentionChipStyle {
        FileMentionChipStyle(
            regular: font as CTFont, label: labelFont as CTFont,
            iconSize: InlineFileMentionMetrics.iconSize * font.pointSize / PalTextStyle.chatBody.size, ink: inkColor, scale: scale
        )
    }

    private func fileChip(for reference: ComposerReference) -> FileMentionChip? {
        FileMentionChipRenderer.render(symbol: reference.kind.symbol, name: reference.name, isMissing: missing.contains(reference.path), style: chipStyle)
    }

    private func botChip(for bot: ComposerBotMention) -> FileMentionChip? {
        let style = chipStyle
        let avatar = botSpecs[bot.botID].flatMap { BotMentionAvatar.image(for: $0, diameter: style.iconSize, scale: scale, isDark: isDark) }
        return FileMentionChipRenderer.render(avatar: avatar, name: bot.name, style: style)
    }

    private static func image(from chip: FileMentionChip) -> ComposerImage {
        #if os(macOS)
        NSImage(cgImage: chip.image, size: NSSize(width: chip.size.width, height: chip.size.height))
        #else
        UIImage(cgImage: chip.image, scale: chip.scale, orientation: .up)
        #endif
    }
}

extension NSTextStorage {
    func composerDocument() -> ComposerDocument {
        var pieces: [ComposerDocument.Piece] = []
        enumerateAttribute(.attachment, in: NSRange(location: 0, length: length)) { value, range, _ in
            if let attachment = value as? MentionAttachment {
                pieces.append(attachment.piece)
            } else {
                pieces.append(.text(attributedSubstring(from: range).string))
            }
        }
        return ComposerDocument(pieces: pieces)
    }
}

enum FileMentionAvailability {
    static func unavailable(among paths: [String], check: @escaping @Sendable (FileReference) async throws -> FileAvailability) async -> Set<String> {
        await withTaskGroup(of: String?.self) { group in
            for path in Set(paths) {
                group.addTask {
                    let availability = try? await check(FileReference(path: path, directive: ""))
                    return availability == .unavailable ? path : nil
                }
            }
            var gone: Set<String> = []
            for await path in group { if let path { gone.insert(path) } }
            return gone
        }
    }
}

struct ComposerTextField: View {
    @Binding var text: String
    @Binding var selection: TextSelection?
    @Binding var isFocused: Bool
    let bots: ComposerBots
    let placeholder: String
    let lineLimit: ClosedRange<Int>
    let onKey: ComposerKeyHandler
    let onSubmit: () -> Void

    @Environment(\.chatFileActions) private var actions
    @Environment(\.chatFileOpener) private var opener
    @State private var missing: Set<String> = []

    private var paths: [String] { ComposerDocument(draft: text).references.filter { $0.kind != .folder }.map(\.path) }

    var body: some View {
        ComposerTextRepresentable(
            text: $text, selection: $selection, isFocused: $isFocused, bots: bots, missing: missing, placeholder: placeholder, lineLimit: lineLimit,
            onKey: onKey, onSubmit: onSubmit, open: { opener?(FileReference(path: $0, directive: "")) }
        )
        .task(id: paths) {
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled, let check = actions?.check else { return }
            missing = await FileMentionAvailability.unavailable(among: paths, check: check)
        }
    }
}

@MainActor
protocol ComposerNativeText: AnyObject {
    var composerStorage: NSTextStorage { get }
    var composerHasMarkedText: Bool { get }
    var appearanceKey: String { get }
    func composerSelection() -> NSRange
    func setComposerSelection(_ range: NSRange)
    var composerBotSpecs: [String: BotAvatarSpec] { get set }
    func composerRenderer(missing: Set<String>) -> ComposerRenderer
    func composerRedraw()
    func composerResetTypingAttributes()
}

@MainActor
final class EchoGuardedBinding<Value: Equatable> {
    var source: Binding<Value>
    private var baseline: Value?
    private var pending: [Value] = []

    init(_ source: Binding<Value>) {
        self.source = source
    }

    var binding: Binding<Value> {
        Binding(get: { [unowned self] in current }, set: { [unowned self] in write($0) })
    }

    private var current: Value {
        let bound = source.wrappedValue
        guard !pending.isEmpty else { return bound }
        if let landed = pending.firstIndex(of: bound) {
            pending.removeFirst(landed + 1)
        } else if bound != baseline {
            pending = []
            return bound
        }
        return pending.last ?? bound
    }

    private func write(_ value: Value) {
        if pending.isEmpty { baseline = source.wrappedValue }
        pending.append(value)
        source.wrappedValue = value
    }
}

@MainActor
final class ComposerTextCore {
    private let textGuard: EchoGuardedBinding<String>
    private let selectionGuard: EchoGuardedBinding<TextSelection?>
    var text: Binding<String> {
        get { textGuard.binding }
        set { textGuard.source = newValue }
    }
    var selection: Binding<TextSelection?> {
        get { selectionGuard.binding }
        set { selectionGuard.source = newValue }
    }
    var missing: Set<String> = []
    var bots = ComposerBots()
    private weak var native: ComposerNativeText?
    private var isApplying = false
    private var appliedMissing: Set<String> = []
    private var appliedBots = ComposerBots()
    private var appliedAppearance: String?
    private var publishedSelection: NSRange?

    init(text: Binding<String>, selection: Binding<TextSelection?>) {
        self.textGuard = EchoGuardedBinding(text)
        self.selectionGuard = EchoGuardedBinding(selection)
    }

    func attach(_ native: ComposerNativeText) {
        self.native = native
    }

    func update(missing: Set<String>, bots: ComposerBots) {
        self.missing = missing
        self.bots = bots
        guard let native else { return }
        native.composerBotSpecs = bots.specs
        let stored = native.composerStorage.composerDocument()
        let draft = text.wrappedValue
        if stored.draft != draft || appliedMissing != missing || appliedAppearance != native.appearanceKey
            || appliedBots.specs != bots.specs
            || (appliedBots.mentions != bots.mentions && stored != ComposerDocument(draft: draft, mentions: bots.mentions)) {
            render(draft: draft)
        } else {
            appliedBots = bots
        }
        syncSelection()
    }

    func rerender() {
        guard let native else { return }
        render(draft: text.wrappedValue, mentions: native.composerStorage.composerDocument().mentions)
    }

    func render(draft: String, selectedRaw: NSRange? = nil, mentions: [ComposerMention]? = nil) {
        guard let native else { return }
        let storage = native.composerStorage
        let before = storage.composerDocument()
        let current = native.composerSelection()
        let raw = selectedRaw ?? Self.rawRange(of: current, in: before)
        appliedMissing = missing
        appliedBots = bots
        appliedAppearance = native.appearanceKey
        let document = ComposerDocument(draft: draft, mentions: mentions ?? bots.mentions)
        let rendering = native.composerRenderer(missing: missing)
        isApplying = true
        storage.setAttributedString(rendering.attributed(document))
        let length = draft.utf16.count
        let start = document.displayOffset(forRaw: min(raw.location, length))
        let end = document.displayOffset(forRaw: min(NSMaxRange(raw), length))
        native.setComposerSelection(NSRange(location: start, length: max(0, end - start)))
        isApplying = false
        native.composerResetTypingAttributes()
        native.composerRedraw()
    }

    func textChanged() {
        guard !isApplying, let native else { return }
        let storage = native.composerStorage
        let document = storage.composerDocument()
        let raw = document.draft
        if !native.composerHasMarkedText {
            let normalized = ComposerDocument(draft: raw, mentions: document.mentions)
            if normalized != document {
                render(draft: raw, selectedRaw: Self.rawRange(of: native.composerSelection(), in: document), mentions: document.mentions)
            } else {
                scrubReferenceAttributes(in: storage)
                native.composerResetTypingAttributes()
            }
        }
        if raw != text.wrappedValue { text.wrappedValue = raw }
        publishSelection()
    }

    func selectionChanged() {
        guard !isApplying else { return }
        publishSelection()
    }

    private static func rawRange(of display: NSRange, in document: ComposerDocument) -> NSRange {
        let start = document.rawOffset(forDisplay: display.location)
        let end = document.rawOffset(forDisplay: NSMaxRange(display))
        return NSRange(location: start, length: end - start)
    }

    private func scrubReferenceAttributes(in storage: NSTextStorage) {
        let whole = NSRange(location: 0, length: storage.length)
        storage.enumerateAttribute(ComposerRenderer.referenceKey, in: whole) { value, range, _ in
            guard value != nil else { return }
            storage.enumerateAttribute(.attachment, in: range) { attachment, run, _ in
                guard !(attachment is MentionAttachment) else { return }
                storage.removeAttribute(ComposerRenderer.referenceKey, range: run)
                #if os(macOS)
                storage.removeAttribute(.toolTip, range: run)
                #endif
            }
        }
    }

    private func publishSelection() {
        guard let native else { return }
        let document = native.composerStorage.composerDocument()
        let raw = Self.rawRange(of: native.composerSelection(), in: document)
        guard raw != publishedSelection else { return }
        publishedSelection = raw
        let draft = document.draft
        let lower = String.Index(utf16Offset: raw.location, in: draft)
        let upper = String.Index(utf16Offset: NSMaxRange(raw), in: draft)
        selection.wrappedValue = TextSelection(range: lower..<upper)
    }

    private func syncSelection() {
        guard let native, let wanted = selection.wrappedValue, case .selection(let range) = wanted.indices else { return }
        let document = native.composerStorage.composerDocument()
        let draft = document.draft
        guard range.upperBound <= draft.endIndex else { return }
        let location = range.lowerBound.utf16Offset(in: draft)
        let raw = NSRange(location: location, length: range.upperBound.utf16Offset(in: draft) - location)
        guard raw != publishedSelection else { return }
        publishedSelection = raw
        let start = document.displayOffset(forRaw: raw.location)
        let end = document.displayOffset(forRaw: NSMaxRange(raw))
        isApplying = true
        native.setComposerSelection(NSRange(location: start, length: max(0, end - start)))
        isApplying = false
    }
}
