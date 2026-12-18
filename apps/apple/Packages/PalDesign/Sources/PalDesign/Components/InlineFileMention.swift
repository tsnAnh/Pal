import SwiftUI

public struct InlineFileMention: Hashable, Sendable {
    public let name: String
    public let path: String
    public let symbol: String
    public let isMissing: Bool

    public init(name: String, path: String, symbol: String, isMissing: Bool = false) {
        self.name = name
        self.path = path
        self.symbol = symbol
        self.isMissing = isMissing
    }
}

public enum InlineFileMentionKey: AttributedStringKey {
    public typealias Value = InlineFileMention
    public static let name = "dev.tsnanh.pal.fileMention"
}

public extension AttributeScopes {
    struct PalInlineAttributes: AttributeScope {
        public let fileMention: InlineFileMentionKey
    }

    var palInline: PalInlineAttributes.Type { PalInlineAttributes.self }
}

public extension AttributeDynamicLookup {
    subscript<T: AttributedStringKey>(dynamicMember keyPath: KeyPath<AttributeScopes.PalInlineAttributes, T>) -> T {
        self[T.self]
    }
}

public enum InlineFileMentionMetrics {
    public static let iconSize: CGFloat = 15
    public static let iconGap: CGFloat = 4
    public static let weight: Font.Weight = .semibold
}

public enum InlineFileMentionIcon {
    nonisolated(unsafe) private static let cache = NSCache<NSString, PlatformMentionImage>()
    static let rasterScale: CGFloat = 4

    public static func text(symbol: String, size: CGFloat, line: ChatLineBox) -> Text {
        let offset = InlineIconMetrics.baselineOffset(iconHeight: size, line: line)
        return Text(Image(platformMentionImage: image(symbol: symbol, size: size)).renderingMode(.template)).baselineOffset(offset)
    }

    static func image(symbol: String, size: CGFloat) -> PlatformMentionImage {
        let key = "\(symbol)#\(size)" as NSString
        if let hit = cache.object(forKey: key) { return hit }
        let drawn = draw(symbol: symbol, size: size)
        cache.setObject(drawn, forKey: key)
        return drawn
    }

    fileprivate static func inkOnly(_ glyph: CGImage) -> CGImage? {
        let width = glyph.width
        let height = glyph.height
        var alpha = [UInt8](repeating: 0, count: width * height)
        let drawn = alpha.withUnsafeMutableBytes { buffer -> Bool in
            guard let context = CGContext(
                data: buffer.baseAddress, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width,
                space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.alphaOnly.rawValue
            ) else { return false }
            context.draw(glyph, in: CGRect(x: 0, y: 0, width: width, height: height))
            return true
        }
        guard drawn else { return nil }
        var minX = width, maxX = -1, minY = height, maxY = -1
        for y in 0..<height {
            for x in 0..<width where alpha[y * width + x] > 8 {
                minX = min(minX, x)
                maxX = max(maxX, x)
                minY = min(minY, y)
                maxY = max(maxY, y)
            }
        }
        guard maxX >= minX, maxY >= minY else { return nil }
        return glyph.cropping(to: CGRect(x: minX, y: minY, width: maxX - minX + 1, height: maxY - minY + 1))
    }

    static func placement(of ink: CGImage, in size: CGFloat) -> CGRect {
        let natural = CGSize(width: CGFloat(ink.width) / rasterScale, height: CGFloat(ink.height) / rasterScale)
        let scale = min(1, size / max(natural.width, natural.height))
        let fitted = CGSize(width: natural.width * scale, height: natural.height * scale)
        return CGRect(x: 0, y: (size - fitted.height) / 2, width: fitted.width, height: fitted.height)
    }
}

#if os(macOS)
import AppKit

typealias PlatformMentionImage = NSImage

extension Image {
    init(platformMentionImage: NSImage) { self.init(nsImage: platformMentionImage) }
}

extension InlineFileMentionIcon {
    static func inkGlyph(symbol: String, size: CGFloat) -> CGImage? {
        let configuration = NSImage.SymbolConfiguration(pointSize: size * 0.9, weight: .regular)
        guard let glyph = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(configuration) else {
            return nil
        }
        var rect = NSRect(origin: .zero, size: NSSize(width: glyph.size.width * rasterScale, height: glyph.size.height * rasterScale))
        return glyph.cgImage(forProposedRect: &rect, context: nil, hints: nil).flatMap(inkOnly)
    }

    fileprivate static func draw(symbol: String, size: CGFloat) -> NSImage {
        guard let ink = inkGlyph(symbol: symbol, size: size) else { return NSImage(size: NSSize(width: size, height: size)) }
        let place = placement(of: ink, in: size)
        let image = NSImage(size: NSSize(width: place.width + InlineFileMentionMetrics.iconGap, height: size), flipped: false) { _ in
            NSImage(cgImage: ink, size: NSSize(width: place.width, height: place.height)).draw(in: place)
            return true
        }
        image.isTemplate = true
        return image
    }
}
#else
import UIKit

typealias PlatformMentionImage = UIImage

extension Image {
    init(platformMentionImage: UIImage) { self.init(uiImage: platformMentionImage) }
}

extension InlineFileMentionIcon {
    static func inkGlyph(symbol: String, size: CGFloat) -> CGImage? {
        let configuration = UIImage.SymbolConfiguration(pointSize: size * 0.9, weight: .regular)
        guard let glyph = UIImage(systemName: symbol, withConfiguration: configuration)?.withTintColor(.black, renderingMode: .alwaysOriginal) else {
            return nil
        }
        let format = UIGraphicsImageRendererFormat()
        format.scale = rasterScale
        let raster = UIGraphicsImageRenderer(size: glyph.size, format: format).image { _ in glyph.draw(at: .zero) }
        return raster.cgImage.flatMap(inkOnly)
    }

    fileprivate static func draw(symbol: String, size: CGFloat) -> UIImage {
        guard let ink = inkGlyph(symbol: symbol, size: size) else { return UIImage() }
        let place = placement(of: ink, in: size)
        let image = UIGraphicsImageRenderer(size: CGSize(width: place.width + InlineFileMentionMetrics.iconGap, height: size)).image { _ in
            UIImage(cgImage: ink, scale: rasterScale, orientation: .up).draw(in: place)
        }
        return image.withRenderingMode(.alwaysTemplate)
    }
}
#endif
