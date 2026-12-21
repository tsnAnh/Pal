import PalChat
import PhotosUI
import SwiftUI

struct ComposerAttachActions {
    let photos: ([PhotosPickerItem]) -> Void
    let capture: (PlatformImage) -> Void
    let intake: IntakeHandler
}

extension View {
    func imageViewerPresentation(model: ChatModel, attach: ComposerAttachActions, sent: @escaping () -> Void) -> some View {
        modifier(ViewerPresentation(model: model, attach: attach, sent: sent))
    }
}

private struct ViewerPresentation: ViewModifier {
    let model: ChatModel
    let attach: ComposerAttachActions
    let sent: () -> Void

    @State private var media: MediaViewerState?
    @State private var shownImageID: String?

    func body(content: Content) -> some View {
        let resolver = model.mediaResolver
        let wired = content
            .environment(\.mediaPreviewResolver, resolver)
            .environment(\.mediaOpener) { reference, rowID in open(reference, inRow: rowID) }
            .task { await Task.detached(priority: .utility) { MediaDownloads.sweepStale() }.value }
        #if os(iOS)
        wired
            .fullCover(isPresented: Binding(get: { media != nil }, set: { if !$0 { closeMedia() } })) {
                if let current = media {
                    MediaPlayerCover(state: Binding(retaining: $media, fallback: current), source: resolver.source, close: closeMedia)
                        .zoomDestination(.video(attachmentID: current.current.id))
                }
            }
            .fullCover(isPresented: Binding(get: { htmlSession != nil }, set: { if !$0 { HTMLViewerCoordinator.shared.close() } })) {
                if let htmlSession {
                    HTMLViewerCover(session: htmlSession) { HTMLViewerCoordinator.shared.close() }
                        .zoomDestination(htmlSession.zoom)
                }
            }
            .fullCover(isPresented: Binding(get: { model.imageViewer != nil }, set: { if !$0 { model.closeImageViewer() } })) {
                ChatImageViewer(model: model, attach: attach, sent: sent).environment(\.chatImageLoader, model.imageLoader)
                    .zoomDestination((model.imageViewer?.current.id ?? shownImageID).map { .image(attachmentID: $0) })
            }
            .onChange(of: model.imageViewer?.current.id, initial: true) { _, id in
                if let id { shownImageID = id }
            }
        #else
        wired.overlay {
            MacImageViewerHost(model: model, attach: attach, sent: sent)
            MacDocumentViewerHost(model: model, attach: attach, sent: sent)
            MacMediaViewerHost(viewer: $media, source: resolver.source)
            MacHTMLViewerHost(model: model)
        }
        #endif
    }

    private var htmlSession: HTMLViewerSession? {
        HTMLViewerCoordinator.shared.session.flatMap { $0.owner == ObjectIdentifier(model) ? $0 : nil }
    }

    private func open(_ reference: MediaReference, inRow rowID: String) {
        let rows = model.rows.map { ConversationMediaRow(rowID: $0.id, media: MediaReference.split($0.files).media) }
        media = ConversationMediaList.viewer(opening: reference, inRow: rowID, rows: rows)
    }

    private func closeMedia() {
        for file in MediaViewerState.close(&media) { MediaDownloads.remove(file) }
    }
}
