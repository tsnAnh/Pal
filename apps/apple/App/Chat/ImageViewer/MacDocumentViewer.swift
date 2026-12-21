#if os(macOS)
import PalChat
import PalDesign
import SwiftUI

struct MacDocumentViewerHost: View {
    let model: ChatModel
    let attach: ComposerAttachActions
    let sent: () -> Void

    var body: some View {
        if let state = model.documentViewer {
            MacDocumentViewer(model: model, state: state, attach: attach, sent: sent)
                .environment(\.chatFileActions, model.fileActions)
        }
    }
}

private struct MacDocumentViewer: View {
    let model: ChatModel
    let state: DocumentViewerState
    let attach: ComposerAttachActions
    let sent: () -> Void

    @State private var composer = ViewerComposerState()
    @State private var dictation = DictationController()
    @State private var saved: ViewerSavedDocument?
    @FocusState private var composerFocused: Bool
    @FocusState private var viewerFocused: Bool

    private var downloadable: Data? { saved?.id == state.file.id ? saved?.data : nil }

    var body: some View {
        ViewerShell(
            title: state.title,
            actions: DocumentViewerState.actions,
            disabled: downloadable == nil ? [.download] : [],
            perform: perform
        ) {
            ViewerDocumentStage(state: state, saved: $saved) { model.openFile($0) }
                .id(state.file.id)
        } composer: {
            composerView
        }
        .focusable()
        .focused($viewerFocused)
        .focusEffectDisabled()
        .onAppear { viewerFocused = true }
        .slashMenuOverlay()
        .onKeyPress(.escape) {
            perform(.close)
            return .handled
        }
    }

    private var composerView: some View {
        ViewerComposerBar(
            model: model, attach: attach, title: state.title, composer: $composer, dictation: dictation,
            focused: $composerFocused, removeAttachment: { model.removeAttachment($0) }, submit: submit
        )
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
#endif
