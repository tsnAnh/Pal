#if os(iOS)
import PalChat
import PalDesign
import SwiftUI

struct PhoneDocumentViewer: View {
    let model: ChatModel
    let state: DocumentViewerState
    let attach: ComposerAttachActions
    let sent: () -> Void

    @Environment(\.hermesTheme) private var theme
    @State private var composer = ViewerComposerState()
    @State private var dictation = DictationController()
    @State private var saved: ViewerSavedDocument?
    @FocusState private var composerFocused: Bool

    private var downloadable: Data? { saved?.id == state.file.id ? saved?.data : nil }

    var body: some View {
        NavigationStack {
            ViewerDocumentStage(state: state, saved: $saved) { model.openFile($0) }
                .id(state.file.id)
                .background(Color(theme.palette.canvas))
                .palSafeAreaBar(edge: .bottom) {
                    ViewerComposerBar(
                        model: model, attach: attach, title: state.title, composer: $composer, dictation: dictation,
                        focused: $composerFocused, removeAttachment: { model.removeAttachment($0) }, submit: submit
                    )
                }
                .phoneViewerToolbar(
                    title: state.title,
                    actions: DocumentViewerState.actions,
                    disabled: downloadable == nil ? [.download] : [],
                    identifierPrefix: "documentViewer",
                    perform: perform
                )
        }
        .slashMenuOverlay()
        .environment(\.chatFileActions, model.fileActions)
        .modifier(PhoneLinkedFilePresentations(model: model))
        .onKeyPress(.escape) {
            perform(.close)
            return .handled
        }
        .accessibilityIdentifier("documentViewer")
    }

    private func perform(_ action: ViewerAction) {
        switch action {
        case .download:
            if let downloadable { DocumentActions.save(downloadable, suggestedName: state.file.name) }
        case .close:
            dictation.stop()
            model.closeDocumentViewer()
        case .edit, .share, .copy, .openInBrowser:
            break
        }
    }

    private func submit() {
        dictation.stop()
        model.dismissError()
        model.sendFromDocumentViewer(DocumentViewerSend.body(file: state.file, draft: composer.draft) ?? "")
        sent()
    }
}

private struct PhoneLinkedFilePresentations: ViewModifier {
    let model: ChatModel

    func body(content: Content) -> some View {
        content
            .modifier(PhoneHTMLCover(model: model, scope: .documentViewer))
            .macSheet(item: model.filePreview(in: .documentViewer), size: .full) { request in
                FilePreviewSheet(file: request.file).environment(\.chatFileActions, model.fileActions).zoomDestination(request.zoom)
            }
    }
}
#endif
