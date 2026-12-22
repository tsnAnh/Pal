import Observation
import PalBotProfile
import PalDesign
import PalRoster
import QuickLook
import SwiftUI

@MainActor
@Observable
final class SearchFileOpener {
    private let services: BotsServices
    private(set) var library: LibraryModel?

    init(services: BotsServices) {
        self.services = services
    }

    var preparingItemID: String? { library?.preparingEntryID }

    func open(_ hit: FileHit) {
        let model = LibraryModel(botName: hit.botName, services: services)
        library = model
        model.open(LibraryEntry(hit))
    }
}

extension View {
    func searchFilePresentation(_ opener: SearchFileOpener) -> some View {
        background {
            if let library = opener.library { SearchFilePresenter(model: library) }
        }
    }
}

private struct SearchFilePresenter: View {
    @Bindable var model: LibraryModel

    var body: some View {
        Color.clear
            .allowsHitTesting(false)
            .accessibilityHidden(true)
            .inAppBrowser(url: $model.safariURL)
            .quickLookPreview($model.previewURL)
            .onChange(of: model.previewURL) { model.cleanUpPreview() }
            .macAlert(isPresented: Binding(get: { model.previewFailed }, set: { if !$0 { model.dismissPreviewFailure() } })) {
                MacDialogContent(
                    String(localized: "This item can't be opened right now"),
                    actions: [MacDialogAction(String(localized: "OK"), role: .cancel)]
                )
            }
    }
}
