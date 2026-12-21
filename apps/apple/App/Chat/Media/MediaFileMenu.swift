import PalDesign
import SwiftUI

struct MediaFileMenu: ViewModifier {
    let open: () -> Void
    let save: () -> Void
    let reveal: () -> Void

    func body(content: Content) -> some View {
        content.contextMenu {
            Button(action: open) { Label("Open", palIcon: "arrow.up.left.and.arrow.down.right") }
            Button(action: save) {
                Label(
                    PlatformVariant.pick(mac: String(localized: "Save As…"), iOS: String(localized: "Save")),
                    palIcon: PlatformVariant.pick(mac: "square.and.arrow.down", iOS: "square.and.arrow.up")
                )
            }
            #if os(macOS)
            Button(action: reveal) { Label("Reveal in Finder", palIcon: "folder") }
            #endif
        }
    }
}
