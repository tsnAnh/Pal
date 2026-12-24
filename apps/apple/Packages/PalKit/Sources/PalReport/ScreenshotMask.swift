import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

public enum ScreenshotMask {
    private static let maskGray = CGColor(red: 0.62, green: 0.63, blue: 0.65, alpha: 1)
    private static let maxPixels = 80_000_000
    private static let jpegQualities: [Double] = [0.8, 0.6, 0.4]
    private static let smallestEdge = 240.0

    public static func apply(to image: Data, scale: CGFloat, covering rects: [CGRect]) -> Data? {
        guard scale > 0, scale.isFinite else { return nil }
        return render(image) { size in
            rects.compactMap { rect in
                guard !rect.isNull, !rect.isInfinite, !rect.isEmpty else { return nil }
                let left = (rect.minX * scale).rounded(.down)
                let right = (rect.maxX * scale).rounded(.up)
                let top = (rect.minY * scale).rounded(.down)
                let bottom = (rect.maxY * scale).rounded(.up)
                return CGRect(x: left, y: size.height - bottom, width: right - left, height: bottom - top)
            }
        }
    }

    public static func cover(entireImage image: Data) -> Data? {
        render(image) { size in [CGRect(origin: .zero, size: size)] }
    }

    private static func render(_ data: Data, paint rects: (CGSize) -> [CGRect]) -> Data? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil), CGImageSourceGetCount(source) > 0,
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
              image.width > 0, image.height > 0, image.width * image.height <= maxPixels,
              let canvas = opaqueContext(width: image.width, height: image.height)
        else { return nil }
        let size = CGSize(width: image.width, height: image.height)
        canvas.draw(image, in: CGRect(origin: .zero, size: size))
        canvas.setFillColor(maskGray)
        canvas.fill(rects(size))
        guard let masked = canvas.makeImage() else { return nil }
        return encodeWithinCap(masked)
    }

    private static func encodeWithinCap(_ image: CGImage) -> Data? {
        var longEdge = min(Double(max(image.width, image.height)), Double(ReportLimits.screenshotLongEdge))
        repeat {
            guard let sized = resized(image, longEdge: longEdge) else { return nil }
            if let png = encode(sized, type: .png, quality: nil), png.count <= ReportLimits.screenshotBytes { return png }
            for quality in jpegQualities {
                if let jpeg = encode(sized, type: .jpeg, quality: quality), jpeg.count <= ReportLimits.screenshotBytes { return jpeg }
            }
            longEdge *= 0.75
        } while longEdge >= smallestEdge
        return nil
    }

    private static func resized(_ image: CGImage, longEdge: Double) -> CGImage? {
        let current = Double(max(image.width, image.height))
        guard current > longEdge else { return image }
        let ratio = longEdge / current
        let width = max(1, Int((Double(image.width) * ratio).rounded()))
        let height = max(1, Int((Double(image.height) * ratio).rounded()))
        guard let context = opaqueContext(width: width, height: height) else { return nil }
        context.interpolationQuality = .high
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        return context.makeImage()
    }

    private static func opaqueContext(width: Int, height: Int) -> CGContext? {
        CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        )
    }

    private static func encode(_ image: CGImage, type: UTType, quality: Double?) -> Data? {
        let output = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(output, type.identifier as CFString, 1, nil) else { return nil }
        var options: [CFString: Any] = [:]
        if let quality { options[kCGImageDestinationLossyCompressionQuality] = quality }
        CGImageDestinationAddImage(destination, image, options as CFDictionary)
        return CGImageDestinationFinalize(destination) ? output as Data : nil
    }
}
