import CoreGraphics
import PalChat
import SwiftUI

struct ViewerLoadedImage {
    let id: String
    let image: CGImage
}

extension ViewerAction {
    var label: LocalizedStringKey {
        switch self {
        case .edit: "Edit"
        case .share: "Share"
        case .copy: "Copy"
        case .download: PlatformVariant.pick(mac: "Download", iOS: "Save")
        case .openInBrowser: "Open in browser"
        case .close: "Close"
        }
    }
}
