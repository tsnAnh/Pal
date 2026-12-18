import CoreGraphics
import CoreText
import Foundation

public struct FileMentionChip {
    public let image: CGImage
    public let size: CGSize
    public let baselineFromBottom: CGFloat
    public let scale: CGFloat
}

public struct FileMentionChipStyle {
    public let regular: CTFont
    public let label: CTFont
    public let iconSize: CGFloat
    public let ink: CGColor
    public let scale: CGFloat

    public init(regular: CTFont, label: CTFont, iconSize: CGFloat, ink: CGColor, scale: CGFloat) {
        self.regular = regular
        self.label = label
        self.iconSize = iconSize
        self.ink = ink
        self.scale = scale
    }
}

public enum FileMentionChipRenderer {
    private static let missingAlpha: CGFloat = 0.4
    private static let neutralAvatarAlpha: CGFloat = 0.22

    public static func render(symbol: String, name: String, isMissing: Bool, style: FileMentionChipStyle) -> FileMentionChip? {
        guard let glyph = InlineFileMentionIcon.inkGlyph(symbol: symbol, size: style.iconSize) else { return nil }
        let place = InlineFileMentionIcon.placement(of: glyph, in: style.iconSize)
        return draw(name: name, glyphSize: place.size, isMissing: isMissing, style: style) { context, rect, color in
            context.clip(to: rect, mask: glyph)
            context.setFillColor(color)
            context.fill(rect)
        }
    }

    public static func render(avatar: CGImage?, name: String, style: FileMentionChipStyle) -> FileMentionChip? {
        draw(name: name, glyphSize: CGSize(width: style.iconSize, height: style.iconSize), isMissing: false, style: style) { context, rect, color in
            if let avatar {
                context.draw(avatar, in: rect)
            } else {
                context.setFillColor(color.copy(alpha: color.alpha * neutralAvatarAlpha) ?? color)
                context.fillEllipse(in: rect)
            }
        }
    }

    private static func draw(
        name: String, glyphSize: CGSize, isMissing: Bool, style: FileMentionChipStyle,
        glyph: (CGContext, CGRect, CGColor) -> Void
    ) -> FileMentionChip? {
        let (regular, label, ink, scale) = (style.regular, style.label, style.ink, style.scale)
        let color = isMissing ? (ink.copy(alpha: ink.alpha * missingAlpha) ?? ink) : ink
        let line = CTLineCreateWithAttributedString(NSAttributedString(string: name, attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): label,
            NSAttributedString.Key(kCTForegroundColorAttributeName as String): color,
        ]))
        let labelWidth = CGFloat(CTLineGetTypographicBounds(line, nil, nil, nil))
        let ascent = CTFontGetAscent(regular)
        let descent = CTFontGetDescent(regular)
        let height = ceil(ascent + descent)
        let baseline = height - ascent
        let labelX = glyphSize.width + InlineFileMentionMetrics.iconGap
        let width = ceil(labelX + labelWidth)
        guard let context = CGContext(
            data: nil, width: Int(ceil(width * scale)), height: Int(ceil(height * scale)), bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else { return nil }
        context.scaleBy(x: scale, y: scale)
        let glyphRect = CGRect(
            x: 0, y: baseline + CTFontGetCapHeight(regular) / 2 - glyphSize.height / 2, width: glyphSize.width, height: glyphSize.height
        )
        context.saveGState()
        glyph(context, glyphRect, color)
        context.restoreGState()
        context.textPosition = CGPoint(x: labelX, y: baseline)
        CTLineDraw(line, context)
        if isMissing {
            let strikeY = baseline + CTFontGetXHeight(label) / 2
            context.setStrokeColor(color)
            context.setLineWidth(max(1, CTFontGetSize(label) / 15))
            context.move(to: CGPoint(x: labelX, y: strikeY))
            context.addLine(to: CGPoint(x: labelX + labelWidth, y: strikeY))
            context.strokePath()
        }
        guard let image = context.makeImage() else { return nil }
        return FileMentionChip(image: image, size: CGSize(width: width, height: height), baselineFromBottom: baseline, scale: scale)
    }
}
