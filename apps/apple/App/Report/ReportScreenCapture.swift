import CoreGraphics
import Foundation
import ImageIO
import PalReport
import UniformTypeIdentifiers

struct ReportScreenCapture: @unchecked Sendable {
    let image: CGImage
    let scale: CGFloat
    let maskRects: [CGRect]
    let hasTranscript: Bool
    let onChatRoute: Bool

    var coversEverything: Bool { onChatRoute && !hasTranscript }

    func maskedPNG(includeChat: Bool) -> Data? {
        guard let png = Self.png(image) else { return nil }
        if includeChat { return ScreenshotMask.apply(to: png, scale: scale, covering: []) }
        if coversEverything { return ScreenshotMask.cover(entireImage: png) }
        return ScreenshotMask.apply(to: png, scale: scale, covering: maskRects)
    }

    private static func png(_ image: CGImage) -> Data? {
        let output = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(output, UTType.png.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(destination, image, nil)
        return CGImageDestinationFinalize(destination) ? output as Data : nil
    }
}
