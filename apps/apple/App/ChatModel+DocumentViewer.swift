import Foundation
import PalChat

struct FilePreviewRequest {
    let file: FileReference
    let zoom: ZoomSource?
}

extension ChatModel {
    func openFile(_ file: FileReference, zoom: ZoomSource? = nil) {
        let route = FileOpenRoute(fileName: file.name, viewerShowsDocuments: Self.viewerShowsDocuments)
        if route == .html {
            HTMLViewerCoordinator.shared.open(file, source: mediaResolver.source, owner: ObjectIdentifier(self), zoom: zoom)
            return
        }
        HTMLViewerCoordinator.shared.close()
        guard case .viewer = route, let state = DocumentViewerState(file: file, chatFiles: rows.flatMap(\.files)) else {
            filePreview = FilePreviewRequest(file: file, zoom: zoom)
            return
        }
        documentViewer = state
    }

    func closeDocumentViewer() {
        documentViewer = nil
    }

    func sendFromDocumentViewer(_ text: String) {
        documentViewer = nil
        send(text)
    }

    #if os(macOS)
    private static let viewerShowsDocuments = true
    #else
    private static let viewerShowsDocuments = false
    #endif
}
