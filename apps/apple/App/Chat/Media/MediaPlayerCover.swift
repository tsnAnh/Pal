#if os(iOS)
import AVFoundation
import AVKit
import PalChat
import PalDesign
import SwiftUI

struct MediaPlayerCover: View {
    @Binding var state: MediaViewerState
    let source: any MediaAssetSource
    let close: () -> Void

    @Environment(\.hermesTheme) private var theme

    private static let actions: [ViewerAction] = [.download, .close]

    private var file: URL? { state.file(for: state.current.id) }

    var body: some View {
        NavigationStack {
            MediaPlaybackStage(state: $state, source: source) { url in
                SystemVideoPlayer(url: url)
                    .ignoresSafeArea(edges: .bottom)
            }
            .background(Color(theme.palette.canvas))
            .phoneViewerToolbar(
                title: state.title,
                actions: Self.actions,
                disabled: file == nil ? [.download] : [],
                identifierPrefix: "mediaViewer",
                perform: perform
            )
        }
        .accessibilityIdentifier("mediaViewer")
    }

    private func perform(_ action: ViewerAction) {
        switch action {
        case .download:
            if let file { MediaFileActions.save(file, suggestedName: state.current.reference.name) }
        case .close:
            close()
        case .edit, .share, .copy, .openInBrowser:
            break
        }
    }
}

private struct SystemVideoPlayer: UIViewControllerRepresentable {
    let url: URL

    func makeUIViewController(context: Context) -> AVPlayerViewController {
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        let controller = AVPlayerViewController()
        controller.player = AVPlayer(url: url)
        controller.allowsPictureInPicturePlayback = true
        return controller
    }

    func updateUIViewController(_ controller: AVPlayerViewController, context: Context) {
        let current = (controller.player?.currentItem?.asset as? AVURLAsset)?.url
        if current != url { controller.player = AVPlayer(url: url) }
    }

    static func dismantleUIViewController(_ controller: AVPlayerViewController, coordinator: ()) {
        controller.player?.pause()
        controller.player = nil
    }
}
#endif
