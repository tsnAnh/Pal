import CoreGraphics
import Foundation
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

@MainActor
enum ReportWindowCapture {
    static func take(registry: ReportMaskRegistry = .shared, onChatRoute: Bool) -> ReportScreenCapture? {
        guard let window = keyWindow(), let (image, scale) = drawn(window) else { return nil }
        let regions = registry.regions(in: window)
        return ReportScreenCapture(
            image: image, scale: scale, maskRects: regions.rects, hasTranscript: regions.hasTranscript, onChatRoute: onChatRoute
        )
    }

    #if os(iOS)
    private static func keyWindow() -> UIWindow? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let active = scenes.filter { $0.activationState == .foregroundActive }
        return (active.isEmpty ? scenes : active).lazy.flatMap(\.windows).first(where: \.isKeyWindow)
    }

    private static func drawn(_ window: UIWindow) -> (CGImage, CGFloat)? {
        let bounds = window.bounds
        guard bounds.width > 0, bounds.height > 0 else { return nil }
        let format = UIGraphicsImageRendererFormat.preferred()
        format.opaque = true
        let rendered = UIGraphicsImageRenderer(size: bounds.size, format: format).image { _ in
            window.drawHierarchy(in: bounds, afterScreenUpdates: false)
        }
        guard let image = rendered.cgImage else { return nil }
        return (image, CGFloat(image.width) / bounds.width)
    }
    #elseif os(macOS)
    private static func keyWindow() -> NSWindow? {
        NSApp.keyWindow ?? NSApp.mainWindow
    }

    private static func drawn(_ window: NSWindow) -> (CGImage, CGFloat)? {
        guard let view = window.contentView else { return nil }
        let bounds = view.bounds
        guard bounds.width > 0, bounds.height > 0, let bitmap = view.bitmapImageRepForCachingDisplay(in: bounds) else { return nil }
        view.cacheDisplay(in: bounds, to: bitmap)
        guard let image = bitmap.cgImage else { return nil }
        return (image, CGFloat(image.width) / bounds.width)
    }
    #endif
}
