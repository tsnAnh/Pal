#if os(iOS)
import PalChat
import PalDesign
import SwiftUI

struct ChatImageViewer: View {
    let model: ChatModel
    let attach: ComposerAttachActions
    let sent: () -> Void

    @Environment(\.hermesTheme) private var theme
    @State private var composer = ViewerComposerState()
    @State private var dictation = DictationController()
    @State private var zoom: CGFloat = 1
    @State private var loaded: ViewerLoadedImage?
    @State private var isSaving = false
    @State private var saveFailed = false
    @GestureState private var pinch: CGFloat = 1
    @FocusState private var focused: Bool
    @FocusState private var composerFocused: Bool

    private static let swipeDistance: CGFloat = 60

    private var loadedImage: CGImage? {
        guard let loaded, loaded.id == model.imageViewer?.current.id else { return nil }
        return loaded.image
    }

    var body: some View {
        NavigationStack {
            Group {
                if let state = model.imageViewer { stage(state) }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity) // chat-row-alignment: ok full-screen viewer, not a chat row
            .background(Color(theme.palette.canvas))
            .palSafeAreaBar(edge: .bottom) { composerBar }
            .phoneViewerToolbar(
                title: title,
                actions: model.imageViewer?.content.actions ?? [.close],
                disabled: loadedImage == nil ? [.share, .copy, .download] : [],
                identifierPrefix: "imageViewer",
                saveSymbol: "arrow.down.to.line",
                perform: perform
            )
        }
        .focusable()
        .focused($focused)
        .focusEffectDisabled()
        .onAppear { focused = true }
        .slashMenuOverlay()
        .onKeyPress(.leftArrow) { go(-1) }
        .onKeyPress(.rightArrow) { go(1) }
        .onKeyPress(.escape) {
            perform(.close)
            return .handled
        }
        .macAlert(isPresented: $saveFailed) {
            MacDialogContent(String(localized: "The image couldn't be saved."), actions: [MacDialogAction("OK", role: .cancel)])
        }
        .accessibilityIdentifier("imageViewer")
    }

    private var title: String {
        guard let state = model.imageViewer else { return "" }
        return String(localized: "\(state.index + 1) of \(state.images.count)")
    }

    @ViewBuilder
    private var composerBar: some View {
        if let state = model.imageViewer {
            ViewerComposerBar(
                model: model, attach: attach, title: state.title, composer: $composer, dictation: dictation,
                focused: $composerFocused, removeAttachment: { model.removeViewerAttachment($0) }, submit: submit
            )
        }
    }

    private func perform(_ action: ViewerAction) {
        switch action {
        case .edit:
            guard let current = model.imageViewer?.current else { return }
            composer.edit(current)
            _ = model.stageViewerImage(current)
            composerFocused = true
        case .share:
            if let loadedImage { ImageActions.share(loadedImage) }
        case .copy:
            if let loadedImage { ImageActions.copy(loadedImage) }
        case .download:
            save()
        case .close:
            dictation.stop()
            model.closeImageViewer()
        case .openInBrowser:
            break
        }
    }

    private func submit() {
        dictation.stop()
        model.dismissError()
        model.sendFromViewer(composer)
        sent()
    }

    private func save() {
        guard let loadedImage, !isSaving else { return }
        isSaving = true
        Task {
            let saved = await ImageActions.saveToPhotos(loadedImage)
            isSaving = false
            if saved { Haptics.light() } else { saveFailed = true }
        }
    }

    private func stage(_ state: ImageViewerState) -> some View {
        let reference = state.current.reference
        let imageID = state.current.id
        return ChatImageSource(reference: reference, thumbnail: false, maxPixel: 4096) { phase, retry in
            AnyView(content(phase, reference: reference, imageID: imageID, retry: retry))
        }
        .id(imageID)
        .scaleEffect(min(max(zoom * pinch, 1), 6))
        .gesture(
            MagnifyGesture()
                .updating($pinch) { value, gesture, _ in gesture = value.magnification }
                .onEnded { zoom = min(max(zoom * $0.magnification, 1), 6) }
        )
        .simultaneousGesture( // scroll-gesture: ok full-screen image viewer, no scroll view under it
            DragGesture(minimumDistance: Self.swipeDistance).onEnded { drag in // scroll-gesture: ok full-screen image viewer
                guard zoom <= 1 else { return }
                _ = go(drag.translation.width < 0 ? 1 : -1)
            }
        )
        .onChange(of: imageID) { zoom = 1 }
        .overlay { stepButtons(state) }
    }

    private func stepButtons(_ state: ImageViewerState) -> some View {
        HStack {
            Button { _ = go(-1) } label: {
                PalIcon("chevron.left.circle.fill", ink: .secondary).font(.largeTitle)
            }
            .disabled(!state.canGoPrevious)
            .accessibilityLabel(Text("Previous image"))
            .accessibilityIdentifier("imageViewerPrevious")
            Spacer()
            Button { _ = go(1) } label: {
                PalIcon("chevron.right.circle.fill", ink: .secondary).font(.largeTitle)
            }
            .disabled(!state.canGoNext)
            .accessibilityLabel(Text("Next image"))
            .accessibilityIdentifier("imageViewerNext")
        }
        .buttonStyle(.plain)
        .foregroundStyle(Color(theme.palette.textSecondary))
        .padding(.horizontal, 12)
    }

    private func go(_ step: Int) -> KeyPress.Result {
        if step < 0 { model.imageViewer?.goPrevious() } else { model.imageViewer?.goNext() }
        return .handled
    }

    @ViewBuilder
    private func content(_ phase: ChatImagePhase, reference: ImageReference, imageID: String, retry: @escaping () -> Void) -> some View {
        switch phase {
        case .loading:
            DelayedProgressView()
        case .loaded(let image):
            Image(platformImage: PlatformImage(cgImage: image))
                .resizable()
                .scaledToFit()
                .padding()
                .accessibilityLabel(Text("Image \(reference.name)"))
                .accessibilityIdentifier("imageViewerImage")
                .task(id: ObjectIdentifier(image)) { loaded = ViewerLoadedImage(id: imageID, image: image) }
        case .failed(let message):
            Button(action: retry) {
                VStack(spacing: 8) {
                    PalIcon("photo.badge.exclamationmark", ink: .secondary).font(.largeTitle)
                    Text(message).multilineTextAlignment(.center)
                }
                .foregroundStyle(Color(theme.palette.textSecondary))
                .padding()
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("imageViewerFailed")
        }
    }
}
#endif
