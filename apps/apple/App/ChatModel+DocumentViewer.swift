import Foundation
import PalChat
import SwiftUI

struct FilePreviewRequest {
    let file: FileReference
    let zoom: ZoomSource?
}

enum LinkedPresentationScope {
    case chat
    case documentViewer
}

extension ChatModel {
    func openFile(_ file: FileReference, zoom: ZoomSource? = nil) {
        let route = FileOpenRoute(fileName: file.name)
        if route == .html {
            HTMLViewerCoordinator.shared.open(file, source: mediaResolver.source, owner: ObjectIdentifier(self), zoom: zoom)
            return
        }
        HTMLViewerCoordinator.shared.close()
        let origin: String? = if case .document(let id) = zoom { id } else { nil }
        guard case .viewer = route, let state = DocumentViewerState(file: file, chatFiles: rows.flatMap(\.files), originID: origin) else {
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

    func presents(in scope: LinkedPresentationScope) -> Bool {
        #if os(iOS)
        (documentViewer != nil) == (scope == .documentViewer)
        #else
        scope == .chat
        #endif
    }

    func filePreview(in scope: LinkedPresentationScope) -> Binding<FilePreviewRequest?> {
        Binding(get: { self.presents(in: scope) ? self.filePreview : nil }, set: { self.filePreview = $0 })
    }
}
