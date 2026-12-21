#if os(iOS)
import SwiftUI

struct PhoneHTMLCover: ViewModifier {
    let model: ChatModel
    let scope: LinkedPresentationScope

    private var session: HTMLViewerSession? {
        guard model.presents(in: scope) else { return nil }
        return HTMLViewerCoordinator.shared.session.flatMap { $0.owner == ObjectIdentifier(model) ? $0 : nil }
    }

    func body(content: Content) -> some View {
        content.fullCover(isPresented: Binding(get: { session != nil }, set: { if !$0 { HTMLViewerCoordinator.shared.close() } })) {
            if let session {
                HTMLViewerCover(session: session) { HTMLViewerCoordinator.shared.close() }
                    .zoomDestination(session.zoom)
            }
        }
    }
}
#endif
