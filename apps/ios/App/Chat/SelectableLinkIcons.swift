#if os(macOS)
import AppKit
import PalChat
import PalDesign

extension SelectableText {
    var linkURLs: Set<URL> {
        var urls: Set<URL> = []
        for paragraph in paragraphs {
            for (link, _) in paragraph.text.runs[\.link] {
                if let link { urls.insert(link) }
            }
        }
        return urls
    }
}

final class LinkIconAttachment: NSTextAttachment {
    let url: URL

    init(url: URL, placeholder: NSImage, bounds: CGRect) {
        self.url = url
        super.init(data: nil, ofType: nil)
        image = placeholder
        self.bounds = bounds
    }

    required init?(coder: NSCoder) {
        return nil
    }
}

extension SelectableAttributedBuilder {
    static let decorationKey = NSAttributedString.Key("dev.tsnanh.pal.decoration")

    static func appendLinkIcon(
        for link: URL,
        line: ChatLineBox,
        attributes: [NSAttributedString.Key: Any],
        secondaryInk: NSColor,
        to result: NSMutableAttributedString
    ) {
        let size = InlineIconMetrics.pointSize
        let offset = InlineIconMetrics.baselineOffset(iconHeight: size, capHeight: line.capHeight, textShift: 0)
        let attachment = LinkIconAttachment(
            url: link,
            placeholder: globe(size: size, ink: secondaryInk),
            bounds: CGRect(x: 0, y: offset, width: size, height: size)
        )
        var decorated = attributes
        decorated[decorationKey] = true
        var iconAttributes = decorated
        iconAttributes[.attachment] = attachment
        result.append(NSAttributedString(string: "\u{FFFC}", attributes: iconAttributes))
        result.append(NSAttributedString(string: " ", attributes: decorated))
    }

    static func globe(size: CGFloat, ink: NSColor) -> NSImage {
        NSImage(size: NSSize(width: size, height: size), flipped: false) { rect in
            let configuration = NSImage.SymbolConfiguration(pointSize: size * 0.9, weight: .regular)
                .applying(NSImage.SymbolConfiguration(paletteColors: [ink]))
            let base = NSImage(systemSymbolName: "globe", accessibilityDescription: nil)
            guard let symbol = base?.withSymbolConfiguration(configuration) else { return true }
            let drawn = symbol.size
            symbol.draw(in: NSRect(x: rect.midX - drawn.width / 2, y: rect.midY - drawn.height / 2, width: drawn.width, height: drawn.height))
            return true
        }
    }

    static func applyHighlight(_ query: String, fill: NSColor, ink: NSColor?, in textRanges: [NSRange], of result: NSMutableAttributedString) {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return }
        let whole = NSString(string: result.string)
        for range in textRanges {
            let visible = visibleLocations(in: range, of: result)
            let units = visible.map { whole.character(at: $0) }
            let text = NSString(characters: units, length: units.count)
            var cursor = 0
            while cursor < text.length {
                let remaining = NSRange(location: cursor, length: text.length - cursor)
                let found = text.range(of: needle, options: [.caseInsensitive, .diacriticInsensitive], range: remaining)
                guard found.location != NSNotFound, found.length > 0 else { break }
                for piece in contiguous(visible[found.location..<NSMaxRange(found)]) {
                    result.addAttribute(.backgroundColor, value: fill, range: piece)
                    if let ink { result.addAttribute(.foregroundColor, value: ink, range: piece) }
                }
                cursor = NSMaxRange(found)
            }
        }
    }

    private static func visibleLocations(in range: NSRange, of result: NSAttributedString) -> [Int] {
        var locations: [Int] = []
        result.enumerateAttribute(decorationKey, in: range) { value, run, _ in
            guard value == nil else { return }
            locations.append(contentsOf: run.location..<NSMaxRange(run))
        }
        return locations
    }

    private static func contiguous(_ locations: ArraySlice<Int>) -> [NSRange] {
        var pieces: [NSRange] = []
        for location in locations {
            if let last = pieces.last, NSMaxRange(last) == location {
                pieces[pieces.count - 1].length += 1
            } else {
                pieces.append(NSRange(location: location, length: 1))
            }
        }
        return pieces
    }
}
#endif
