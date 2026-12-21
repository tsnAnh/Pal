#if os(iOS)
import PalChat
import PalDesign
import SwiftUI

struct HTMLViewerCover: View {
    let session: HTMLViewerSession
    let close: () -> Void

    @Environment(\.hermesTheme) private var theme

    private static let actions: [ViewerAction] = [.openInBrowser, .download, .close]

    var body: some View {
        NavigationStack {
            HTMLViewerBody(session: session)
                .background(Color(theme.palette.canvas))
                .phoneViewerToolbar(
                    title: session.file.name,
                    actions: Self.actions,
                    disabled: session.pageURL == nil ? [.openInBrowser, .download] : [],
                    identifierPrefix: "htmlViewer",
                    perform: perform
                )
        }
    }

    private func perform(_ action: ViewerAction) {
        switch action {
        case .openInBrowser: session.askToOpenPageInBrowser()
        case .download: session.save()
        case .close: close()
        case .edit, .share, .copy: break
        }
    }
}
#endif
