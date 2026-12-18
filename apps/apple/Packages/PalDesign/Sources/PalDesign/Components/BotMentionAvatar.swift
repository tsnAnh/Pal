import CoreGraphics
import SwiftUI

@MainActor
public enum BotMentionAvatar {
    private struct Entry {
        let spec: BotAvatarSpec
        let diameter: CGFloat
        let scale: CGFloat
        let isDark: Bool
        let image: CGImage
    }

    private static let limit = 48
    private static let bodyFill: CGFloat = 1.25
    private static var entries: [Entry] = []

    public static func image(for spec: BotAvatarSpec, diameter: CGFloat, scale: CGFloat, isDark: Bool) -> CGImage? {
        if let hit = entries.first(where: { $0.spec == spec && $0.diameter == diameter && $0.scale == scale && $0.isDark == isDark }) {
            return hit.image
        }
        let content = BotAvatarView(spec: spec, size: diameter * bodyFill, animated: false)
            .frame(width: diameter, height: diameter)
            .environment(\.colorScheme, isDark ? .dark : .light)
        let renderer = ImageRenderer(content: content)
        renderer.scale = scale
        renderer.isOpaque = false
        guard let image = renderer.cgImage else { return nil }
        entries.append(Entry(spec: spec, diameter: diameter, scale: scale, isDark: isDark, image: image))
        if entries.count > limit { entries.removeFirst(entries.count - limit) }
        return image
    }
}
