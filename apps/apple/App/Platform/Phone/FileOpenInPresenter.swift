#if os(iOS)
import UIKit

@MainActor
enum FileOpenInPresenter {
    private static var active: Interaction?

    static func present(_ file: URL) {
        guard let top = SharePresenter.topViewController() else { return }
        let controller = UIDocumentInteractionController(url: file)
        let delegate = Delegate { Task { @MainActor in active = nil } }
        controller.delegate = delegate
        active = Interaction(controller: controller, delegate: delegate)
        let anchor = CGRect(x: top.view.bounds.maxX - 44, y: top.view.safeAreaInsets.top + 22, width: 1, height: 1)
        guard controller.presentOpenInMenu(from: anchor, in: top.view, animated: true) else {
            active = nil
            SharePresenter.present(items: [file])
            return
        }
    }

    private struct Interaction {
        let controller: UIDocumentInteractionController
        let delegate: Delegate
    }

    private final class Delegate: NSObject, UIDocumentInteractionControllerDelegate {
        private let finish: @Sendable () -> Void

        init(finish: @escaping @Sendable () -> Void) {
            self.finish = finish
        }

        func documentInteractionControllerDidDismissOpenInMenu(_ controller: UIDocumentInteractionController) {
            finish()
        }
    }
}
#endif
