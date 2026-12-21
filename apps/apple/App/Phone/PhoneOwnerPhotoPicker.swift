#if os(iOS)
import CoreGraphics
import PalSettings
import PhotosUI
import SwiftUI

private struct PhoneOwnerPhotoPickerPresentation: ViewModifier {
    @Binding var isPresented: Bool
    let picked: @MainActor (CGImage?) -> Void

    @State private var item: PhotosPickerItem?

    func body(content: Content) -> some View {
        content
            .photosPicker(isPresented: $isPresented, selection: $item, matching: .images)
            .onChange(of: item) { _, item in
                guard let item else { return }
                self.item = nil
                Task {
                    let source = try? await item.loadTransferable(type: Data.self)
                    let image = await Task.detached(priority: .userInitiated) { source.flatMap { try? OwnerPhotoImage.decode($0) } }.value
                    picked(image)
                }
            }
    }
}

extension View {
    func ownerPhotoPicker(isPresented: Binding<Bool>, picked: @escaping @MainActor (CGImage?) -> Void) -> some View {
        modifier(PhoneOwnerPhotoPickerPresentation(isPresented: isPresented, picked: picked))
    }
}
#endif
