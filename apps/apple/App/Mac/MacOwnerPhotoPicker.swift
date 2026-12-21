#if os(macOS)
import AppKit
import CoreGraphics
import PalSettings
import SwiftUI
import UniformTypeIdentifiers

@MainActor
enum MacOwnerPhotoPicker {
    static func chooseImage() -> URL? {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.image]
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.message = String(localized: "Choose a photo of you")
        return panel.runModal() == .OK ? panel.url : nil
    }

    static func loadImage(_ url: URL) async -> CGImage? {
        await Task.detached(priority: .userInitiated) { try? OwnerPhotoImage.decode(contentsOf: url) }.value
    }
}

private struct MacOwnerPhotoPickerPresentation: ViewModifier {
    @Binding var isPresented: Bool
    let picked: @MainActor (CGImage?) -> Void

    func body(content: Content) -> some View {
        content.onChange(of: isPresented) { _, presenting in
            guard presenting else { return }
            isPresented = false
            guard let url = MacOwnerPhotoPicker.chooseImage() else { return }
            Task { picked(await MacOwnerPhotoPicker.loadImage(url)) }
        }
    }
}

extension View {
    func ownerPhotoPicker(isPresented: Binding<Bool>, picked: @escaping @MainActor (CGImage?) -> Void) -> some View {
        modifier(MacOwnerPhotoPickerPresentation(isPresented: isPresented, picked: picked))
    }
}
#endif
