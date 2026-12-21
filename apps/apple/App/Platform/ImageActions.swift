import CoreGraphics
import Foundation

#if os(iOS)
import Photos
import UIKit

enum ImageActions {
    @MainActor
    static func copy(_ image: CGImage) {
        UIPasteboard.general.image = UIImage(cgImage: image)
    }

    @MainActor
    static func share(_ image: CGImage) {
        SharePresenter.present(items: [UIImage(cgImage: image)])
    }

    @MainActor
    static func saveToPhotos(_ image: CGImage) async -> Bool {
        guard await PHPhotoLibrary.requestAuthorization(for: .addOnly) == .authorized,
              let data = UIImage(cgImage: image).pngData() else { return false }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
            }
            return true
        } catch {
            return false
        }
    }
}
#elseif os(macOS)
import AppKit
import UniformTypeIdentifiers

enum ImageActions {
    @MainActor
    static func copy(_ image: CGImage) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.writeObjects([NSImage(cgImage: image)])
    }

    @MainActor
    static func share(_ image: CGImage) {
        SharePresenter.present(items: [NSImage(cgImage: image)])
    }

    @MainActor
    static func save(_ image: CGImage, suggestedName: String) {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.png]
        panel.canCreateDirectories = true
        panel.nameFieldStringValue = ((suggestedName as NSString).deletingPathExtension as String) + ".png"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        guard let data = NSImage(cgImage: image).pngData() else {
            PalAlert.notice(String(localized: "The image couldn't be saved."))
            return
        }
        do {
            try data.write(to: url, options: .atomic)
        } catch {
            PalAlert.notice(String(localized: "The image couldn't be saved."))
        }
    }
}
#endif
