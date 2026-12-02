#if os(macOS)
import AppKit
import Testing

@testable import Pal

@MainActor
@Suite("Inline code background")
struct InlineCodeBackgroundTests {
    private final class Layout {
        let storage: NSTextStorage
        let manager = InlineCodeLayoutManager()
        let container: NSTextContainer

        init(_ text: NSAttributedString, width: CGFloat) {
            storage = NSTextStorage(attributedString: text)
            container = NSTextContainer(size: NSSize(width: width, height: CGFloat.greatestFiniteMagnitude))
            container.lineFragmentPadding = 0
            manager.addTextContainer(container)
            storage.addLayoutManager(manager)
            manager.ensureLayout(for: container)
        }

        var pieces: [InlineCodeLayoutManager.Piece] {
            manager.pieces(forGlyphRange: manager.glyphRange(for: container))
        }
    }

    private func text(code: String, marked: Bool) -> NSAttributedString {
        let result = NSMutableAttributedString(string: "before ", attributes: [.font: NSFont.systemFont(ofSize: 14)])
        var attributes: [NSAttributedString.Key: Any] = [.font: NSFont.monospacedSystemFont(ofSize: 13, weight: .regular)]
        if marked { attributes[InlineCodeLayoutManager.fillKey] = NSColor.gray }
        result.append(NSAttributedString(string: code, attributes: attributes))
        result.append(NSAttributedString(string: " after", attributes: [.font: NSFont.systemFont(ofSize: 14)]))
        return result
    }

    @Test func aSpanOnOneLineGetsOnePaddedPiece() throws {
        let layout = Layout(text(code: "git", marked: true), width: 400)
        let piece = try #require(layout.pieces.first)
        #expect(layout.pieces.count == 1)
        let box = layout.manager.boundingRect(forGlyphRange: NSRange(location: 7, length: 3), in: layout.container)
        #expect(abs(piece.rect.width - (box.width + 2 * InlineCodeLayoutManager.horizontalPadding)) < 0.5)
    }

    @Test func aSpanThatWrapsGetsOnePiecePerLine() {
        let layout = Layout(text(code: "alpha_beta_gamma_delta_epsilon", marked: true), width: 120)
        let pieces = layout.pieces
        #expect(pieces.count >= 2)
        #expect(Set(pieces.map { $0.rect.minY }).count == pieces.count)
    }

    @Test func textWithoutTheMarkDrawsNoPiece() {
        let layout = Layout(text(code: "git", marked: false), width: 400)
        #expect(layout.pieces.isEmpty)
    }
}
#endif
