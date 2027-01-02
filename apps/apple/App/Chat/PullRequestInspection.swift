import Observation
import PalBotProfile

struct PullRequestSelection: Identifiable {
    let botName: String
    let model: PullRequestStatusModel
    let url: String

    var id: String { url }
}

@MainActor
@Observable
final class PullRequestInspection {
    private(set) var selection: PullRequestSelection?
    private(set) var openings = 0
    var isSideBySide: Bool

    init(isSideBySide: Bool) {
        self.isSideBySide = isSideBySide
    }

    func open(_ next: PullRequestSelection) {
        selection = next
        openings += 1
    }

    func close() {
        guard selection != nil else { return }
        selection = nil
    }

    func close(for model: PullRequestStatusModel) {
        if selection?.model === model { close() }
    }

    func highlightedURL(for model: PullRequestStatusModel) -> String? {
        guard isSideBySide, let selection, selection.model === model else { return nil }
        return selection.url
    }
}
