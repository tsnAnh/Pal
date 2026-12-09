import PalDesign
import SwiftUI

enum ComposerGeometry {
    static var buttonDiameter: CGFloat {
        PlatformVariant.pick(mac: 27, iOS: ChatMetrics.composerButtonDiameter)
    }

    static var verticalInset: CGFloat {
        PlatformVariant.pick(mac: 7, iOS: ChatMetrics.composerInset)
    }

    static var singleLineHeight: CGFloat {
        max(ChatMetrics.composerHeight, buttonDiameter + verticalInset * 2)
    }
}

struct ComposerSurface: ViewModifier {
    let cornerRadius: CGFloat
    let clear: Bool

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        PalGlassContainer {
            if clear {
                content.palClearGlass(shape, interactive: false)
            } else {
                content.palGlass(shape, interactive: false)
            }
        }
    }
}
