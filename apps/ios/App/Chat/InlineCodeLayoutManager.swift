#if os(macOS)
import AppKit
import PalDesign

final class InlineCodeLayoutManager: NSLayoutManager {
    static let fillKey = NSAttributedString.Key("dev.tsnanh.pal.inlineCodeFill")
    static let horizontalPadding: CGFloat = 2.5
    static let verticalPadding: CGFloat = 1

    struct Piece: Equatable {
        let rect: CGRect
        let fill: NSColor
    }

    override func drawBackground(forGlyphRange glyphsToShow: NSRange, at origin: NSPoint) {
        for piece in pieces(forGlyphRange: glyphsToShow) {
            let rect = piece.rect.offsetBy(dx: origin.x, dy: origin.y)
            piece.fill.setFill()
            NSBezierPath(roundedRect: rect, xRadius: PalMetrics.smallRadius, yRadius: PalMetrics.smallRadius).fill()
        }
        super.drawBackground(forGlyphRange: glyphsToShow, at: origin)
    }

    func pieces(forGlyphRange glyphs: NSRange) -> [Piece] {
        guard let storage = textStorage else { return [] }
        let characters = characterRange(forGlyphRange: glyphs, actualGlyphRange: nil)
        var pieces: [Piece] = []
        storage.enumerateAttribute(Self.fillKey, in: characters) { value, run, _ in
            guard let fill = value as? NSColor else { return }
            let font = storage.attribute(.font, at: run.location, effectiveRange: nil) as? NSFont
            let spanGlyphs = glyphRange(forCharacterRange: run, actualCharacterRange: nil)
            enumerateLineFragments(forGlyphRange: spanGlyphs) { fragment, _, container, fragmentGlyphs, _ in
                let covered = NSIntersectionRange(fragmentGlyphs, spanGlyphs)
                guard covered.length > 0 else { return }
                let glyphBox = self.boundingRect(forGlyphRange: covered, in: container)
                let ascent = font?.ascender ?? glyphBox.height
                let height = font.map { $0.ascender - $0.descender } ?? glyphBox.height
                let baseline = fragment.minY + self.location(forGlyphAt: covered.location).y
                pieces.append(Piece(
                    rect: CGRect(
                        x: glyphBox.minX - Self.horizontalPadding,
                        y: baseline - ascent - Self.verticalPadding,
                        width: glyphBox.width + 2 * Self.horizontalPadding,
                        height: height + 2 * Self.verticalPadding
                    ),
                    fill: fill
                ))
            }
        }
        return pieces
    }
}

extension PassiveTextView {
    static func withInlineCodeBackgrounds() -> PassiveTextView {
        let view = PassiveTextView(usingTextLayoutManager: false)
        view.textContainer?.replaceLayoutManager(InlineCodeLayoutManager())
        return view
    }
}
#endif
